"""Speech-to-text engine for the voice-typing keyboard (Windows app).

Backend: faster-whisper (CTranslate2) — chosen over transformers after a
measured CPU benchmark on this VM (see ENGINE.md): ~5-9x faster
transcription, ~4x smaller model on disk, no torch dependency.

The model path is NEVER hardcoded here: the caller passes it in, and the
app reads it from its own config file. Swapping in a better model later
(e.g. the passing V6 model) means changing the config path only — no code
change. The model directory must be a CTranslate2 directory produced by
``ct2-transformers-converter`` (see ENGINE.md), containing ``model.bin``,
``config.json`` and ``tokenizer.json``.

Inference parameters mirror the acceptance eval
(``final_eval_phase3.py``): language Bengali, task transcribe. The eval
used batched ``generate`` with ``max_new_tokens=444`` (raised 2026-12-01
from 225: the 225-token budget truncated the 29 s test file mid-sentence
— the full reference needs 487 tokens and the Whisper-small ceiling is
448) and float32; the faster-whisper path uses its default beam search
(beam_size=5) instead, which is the equivalent decoding for this
backend — the benchmark in ENGINE.md shows the two paths produce
near-identical text on the test audio.

Long audio is split into ~10 s windows at silence pauses
(``engine/chunking.py``, SileroVAD with an RMS fallback) before
decoding, so no window can hit the token ceiling: chunking at real
pauses completes all 5 sentences of the 29 s test file (diagnosed
2026-12-01, WER 81.58% -> 57.89% on the transformers path).

Decoding uses ``without_timestamps=True``: with timestamps on, the V5
model ends the first timestamped segment early and the rest of the
chunk is never decoded (diagnosed 2026-12-01: chunk 3 decoded to a
single 0–5 s segment, sentence 5 lost; without timestamps the same
chunk decodes fully). The app only needs plain text, so timestamps
are never used.

``language`` is a constructor parameter (default ``"bn"``): the factory
uses it to run the Distil-Whisper English model (``"en"``) as the
English engine. The default stays Bengali so existing callers
(V5 placeholder) behave exactly as before.

Usage:
    from engine import Engine

    eng = Engine(model_path=config["model_path"])  # from app config
    text = eng.transcribe_file("clip.wav")
    text = eng.transcribe_bytes(pcm16_bytes, sample_rate=16000)
"""

from __future__ import annotations

import logging
import os
import time

import numpy as np

log = logging.getLogger(__name__)

try:  # package import (app root on sys.path): `from engine import Engine`
    from engine.chunking import split_audio_at_pauses
except ImportError:  # running as a script inside engine/
    try:
        from chunking import split_audio_at_pauses
    except ImportError:
        # Chunking unavailable: long audio falls back to a single
        # transcribe call (the old truncating behaviour). Never crash
        # engine load over it — _transcribe_audio logs a warning.
        split_audio_at_pauses = None

__all__ = ["Engine"]

# v1 is Bengali-first: the fine-tuned model is Bengali, and the acceptance
# eval forces language=bengali. The default is pinned (not auto-detect) so
# behaviour is deterministic and matches the measured benchmark. The
# factory passes "en" when it builds the Distil-Whisper English engine.
_LANGUAGE = "bn"
_SAMPLE_RATE = 16000
# Whisper window for the early-stop fix (2026-12-01): audio longer than
# this is split at silence pauses (engine/chunking.py) before decoding.
_CHUNK_WINDOW_S = 10.0


class Engine:
    """Thin wrapper around a faster-whisper WhisperModel.

    One instance = one loaded model. Create it once at app start and reuse
    it for every dictation chunk; model load takes ~1 s, transcription of
    a 29 s clip takes ~16-18 s on a 4-core CPU (RTF ~0.6).
    """

    def __init__(self, model_path: str, device: str = "cpu",
                 compute_type: str = "int8", language: str = _LANGUAGE,
                 hotwords: str | None = None):
        """Load the model.

        Args:
            model_path: Path to a CTranslate2 model directory (from config).
                Must contain ``model.bin``. No default — the app config
                owns this value.
            device: faster-whisper device, ``"cpu"`` (default) or ``"cuda"``.
            compute_type: CTranslate2 compute type, ``"int8"`` (default).
                ``int8`` is ~4x smaller than float32 with no measurable
                text change on the benchmark audio.
            language: Whisper language code for decoding (``"bn"`` default,
                ``"en"`` for the Distil-Whisper English engine). Pinned, never
                auto-detected, so behaviour is deterministic.
            hotwords: comma-separated words the decoder should prefer
                (Wave 4 dictionary, e.g. "ShopMartify, TIMEMORE,
                SoundPEATS"). None/"" = no hotwords. The factory fills
                this from the dictionary when ``dictionary_hotwords`` is
                on; QwenEngine (Bengali) has no hotwords support, so the
                main.py post-processing ``apply_hotwords`` covers it.
        """
        if not model_path:
            raise ValueError("model_path is required (read it from app config)")
        model_path = os.path.abspath(os.path.expanduser(model_path))
        if not os.path.isdir(model_path):
            raise FileNotFoundError(f"model directory not found: {model_path}")
        if not os.path.isfile(os.path.join(model_path, "model.bin")):
            raise FileNotFoundError(
                f"not a CTranslate2 model directory (no model.bin): {model_path}"
            )
        self.model_path = model_path
        self.device = device
        self.compute_type = compute_type
        self.language = language
        self.hotwords = hotwords or None

        # Imported here (not at module top) so importing this module never
        # fails on a machine without faster-whisper installed.
        from faster_whisper import WhisperModel

        self._model = WhisperModel(
            model_path, device=device, compute_type=compute_type
        )

    # -- public API -----------------------------------------------------

    def transcribe_file(self, wav_path: str) -> str:
        """Transcribe an audio file (wav/mp3/...) to text.

        The file is decoded by faster-whisper (PyAV) and resampled to
        16 kHz internally. Returns the plain transcript (no timestamps).
        Long files are decoded to samples first so they can be chunked
        at silence pauses (early-stop fix); when the decode fails the
        old single-shot path is used unchanged.
        """
        if not os.path.isfile(wav_path):
            raise FileNotFoundError(f"audio file not found: {wav_path}")
        audio = _load_audio_float32(wav_path)
        if audio is None:
            segments, _info = self._model.transcribe(
                wav_path, language=self.language, task="transcribe",
                hotwords=self.hotwords, without_timestamps=True,
            )
            return "".join(seg.text for seg in segments).strip()
        return self._transcribe_audio(audio)

    def _transcribe_audio(self, audio: np.ndarray) -> str:
        """Transcribe float32 16 kHz mono audio, chunking long input.

        Audio longer than ``_CHUNK_WINDOW_S`` is split at silence
        pauses and each window is decoded separately, then stitched —
        no window can hit Whisper's 448-token ceiling. Short audio
        takes the exact old single-shot path.
        """
        if (split_audio_at_pauses is not None
                and len(audio) / _SAMPLE_RATE > _CHUNK_WINDOW_S):
            chunks = split_audio_at_pauses(
                audio, _SAMPLE_RATE, max_window_s=_CHUNK_WINDOW_S)
            if len(chunks) > 1:
                texts = []
                for s0, s1 in chunks:
                    segments, _info = self._model.transcribe(
                        audio[s0:s1], language=self.language,
                        task="transcribe", hotwords=self.hotwords,
                        without_timestamps=True,
                    )
                    texts.append("".join(seg.text for seg in segments).strip())
                return " ".join(t for t in texts if t).strip()
        elif split_audio_at_pauses is None and len(audio) / _SAMPLE_RATE > _CHUNK_WINDOW_S:
            log.warning("chunking unavailable (engine/chunking.py not "
                        "importable): long audio transcribed in one call "
                        "and may truncate at the token ceiling")
        segments, _info = self._model.transcribe(
            audio, language=self.language, task="transcribe",
            hotwords=self.hotwords, without_timestamps=True,
        )
        return "".join(seg.text for seg in segments).strip()

    def transcribe_bytes(self, pcm16_bytes: bytes, sample_rate: int = 16000) -> str:
        """Transcribe raw PCM16 mono audio bytes to text.

        Args:
            pcm16_bytes: Little-endian signed 16-bit PCM, mono.
            sample_rate: Sample rate of the bytes (default 16000). Other
                rates are resampled to 16 kHz with linear interpolation.
        """
        if not pcm16_bytes:
            return ""
        if len(pcm16_bytes) % 2 != 0:
            raise ValueError("pcm16_bytes must contain whole 16-bit samples")
        audio = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32)
        audio /= 32768.0
        if sample_rate != _SAMPLE_RATE:
            audio = _resample(audio, sample_rate, _SAMPLE_RATE)
        return self._transcribe_audio(audio)


def _load_audio_float32(path: str) -> np.ndarray | None:
    """Decode an audio file to float32 16 kHz mono, or None if undecodable.

    Used only so long files can be chunked at silence pauses; any
    failure (no soundfile, unsupported format) returns None and the
    caller falls back to faster-whisper's own single-shot decode.
    """
    try:
        import soundfile as sf
    except ImportError:
        return None
    try:
        audio, sr = sf.read(path, dtype="float32", always_2d=True)
    except Exception:
        return None
    audio = audio.mean(axis=1)
    if sr != _SAMPLE_RATE:
        audio = _resample(audio, sr, _SAMPLE_RATE)
    return np.ascontiguousarray(audio, dtype=np.float32)


def _resample(audio: np.ndarray, src_rate: int, dst_rate: int) -> np.ndarray:
    """Linear-interpolation resample (no scipy dependency)."""
    if src_rate <= 0:
        raise ValueError(f"bad sample_rate: {src_rate}")
    n_out = int(round(len(audio) * dst_rate / src_rate))
    if n_out <= 0:
        return np.zeros(0, dtype=np.float32)
    idx = np.linspace(0, len(audio) - 1, n_out)
    return np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)


# -- minimal CLI for smoke-testing: --------------------------------------
#   python engine.py <model_path> <wav_path> [language]
# (model path is an argument, never hardcoded)
if __name__ == "__main__":
    import sys

    if len(sys.argv) not in (3, 4):
        print("usage: python engine.py <ct2-model-dir> <wav-file> [language]",
              file=sys.stderr)
        raise SystemExit(2)
    _t0 = time.perf_counter()
    _eng = Engine(model_path=sys.argv[1],
                  language=sys.argv[3] if len(sys.argv) == 4 else _LANGUAGE)
    print(f"load: {time.perf_counter() - _t0:.2f}s", file=sys.stderr)
    _t0 = time.perf_counter()
    _text = _eng.transcribe_file(sys.argv[2])
    print(f"transcribe: {time.perf_counter() - _t0:.2f}s", file=sys.stderr)
    print(_text)
