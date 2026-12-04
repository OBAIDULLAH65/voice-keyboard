"""Qwen3-ASR Bengali engine for the voice-typing keyboard (Windows app).

Backend: transformers + Qwen3-ASR-0.6B-Bengali (SayedShaun, Apache 2.0).
This is the VERIFIED Bengali engine: on Mim's exact acceptance harness
it scores sentences 18.42% WER, val40 10.99%, no early stop — the best
result of any model tested (base BanglaASR 81.58% / 10.14%, Phase-3 V5
76.32% / 13.24% with early stop). See
``../hidden_files/data/cv-bn/ready-models/eval-qwen3-asr-bn.json``.

Usage mirrors the eval exactly (``eval_qwen.py`` in ready-models/):
AutoProcessor + Qwen3ASRForConditionalGeneration, chat template with the
assistant prefix ``language Bengali<asr_text>``, greedy generate with a
budget of ~30 tokens/second of audio (the model card warns a small fixed
budget silently truncates the transcript).

The model path is NEVER hardcoded here: the caller passes it in, and the
app reads it from its own config file (``qwen_model_path``). Swapping
models means changing the config path only — no code change.

Speed caveat (measured on this VM, 1.5-core CPU): ~105 s to transcribe
29 s of audio (RTF ~3.6). Slower than faster-whisper, but the accuracy
gap (18% vs 76% WER) is what matters for a typing app — a wrong
transcript typed fast is still wrong. PC speed must be measured on
Mim's PC later; do not assume this VM's numbers transfer.

Public API matches ``Engine`` (engine.py) so the two are interchangeable
through the factory (``factory.build_engine``):
    transcribe_file(wav_path) -> str
    transcribe_bytes(pcm16_bytes, sample_rate=16000) -> str

Audio input: ``transcribe_file`` accepts wav (fast path) and any other
format soundfile or PyAV can decode; ``transcribe_bytes`` takes raw
PCM16 mono bytes (the mic/VAD path). Both are normalised to a temp
16 kHz mono wav before the processor sees them, exactly as the eval
does (the eval feeds wav paths to the chat template).
"""

from __future__ import annotations

import os
import tempfile
import time
import wave

import numpy as np

try:  # package import (app root on sys.path): `from engine import Engine`
    from engine.chunking import split_audio_at_pauses
except ImportError:  # running as a script inside engine/
    try:
        from chunking import split_audio_at_pauses
    except ImportError:
        # Chunking unavailable: long audio falls back to a single
        # generate call (the old behaviour). Never crash engine load
        # over it — _transcribe_wav degrades silently to single-shot.
        split_audio_at_pauses = None

__all__ = ["QwenEngine"]

_SAMPLE_RATE = 16000
# Generation budget: ~30 tokens/second of audio, minimum 128, plus a
# 64-token margin — the model card's rule, copied from eval_qwen.py.
_TOKENS_PER_SECOND = 30
_MIN_BUDGET = 128
_BUDGET_MARGIN = 64
# Early-stop fix (2026-12-01): audio longer than this is split at
# silence pauses before decoding (the serving layer chunks >30 s
# natively); each chunk is at most _CHUNK_WINDOW_S and gets its own
# duration-sized budget, so long dictation cannot truncate.
_QWEN_CHUNK_S = 30.0
_CHUNK_WINDOW_S = 25.0


class QwenEngine:
    """Thin wrapper around Qwen3-ASR (transformers) for Bengali dictation.

    One instance = one loaded model. Create it once at app start and
    reuse it for every dictation chunk; model load takes ~10-20 s on CPU
    (1.5 GB bf16 weights), transcription of a 29 s clip takes ~105 s on
    this weak VM (RTF ~3.6) — PC numbers are UNKNOWN until measured.
    """

    def __init__(self, model_path: str, language: str = "Bengali"):
        """Load the model.

        Args:
            model_path: Path to a Qwen3-ASR model directory (from config).
                Must contain ``config.json`` and ``model.safetensors``.
                No default — the app config owns this value.
            language: Language name for the chat-template prefix
                (``language <name><asr_text>``). Default ``"Bengali"`` —
                the only value verified on the acceptance harness.
                English goes through the Distil-Whisper engine instead
                (factory.build_engine, language="en").
        """
        if not model_path:
            raise ValueError("model_path is required (read it from app config)")
        model_path = os.path.abspath(os.path.expanduser(model_path))
        if not os.path.isdir(model_path):
            raise FileNotFoundError(f"model directory not found: {model_path}")
        if not os.path.isfile(os.path.join(model_path, "config.json")):
            raise FileNotFoundError(
                f"not a Qwen3-ASR model directory (no config.json): {model_path}"
            )
        if not os.path.isfile(os.path.join(model_path, "model.safetensors")):
            raise FileNotFoundError(
                f"not a Qwen3-ASR model directory (no model.safetensors): {model_path}"
            )
        self.model_path = model_path
        self.language = language

        # Imported here (not at module top) so importing this module never
        # fails on a machine without torch/transformers installed.
        import torch
        from transformers import (
            AutoProcessor,
            Qwen3ASRForConditionalGeneration,
        )
        import transformers

        _major = int(transformers.__version__.split(".")[0])
        _minor = int(transformers.__version__.split(".")[1])
        if (_major, _minor) < (5, 13):
            raise RuntimeError(
                f"Qwen3-ASR needs transformers >= 5.13, got {transformers.__version__}"
            )

        self._torch = torch
        self._processor = AutoProcessor.from_pretrained(model_path)
        # bf16 first (model-card default), float32 fallback on CPU — the
        # eval's exact load order; bf16 worked on this VM.
        self._dtype_used = None
        model = None
        last_exc: Exception | None = None
        for dt in (torch.bfloat16, torch.float32):
            try:
                model = Qwen3ASRForConditionalGeneration.from_pretrained(
                    model_path, dtype=dt
                ).eval().to("cpu")
                self._dtype_used = str(dt)
                break
            except Exception as exc:  # noqa: BLE001 - try the next dtype
                last_exc = exc
        if model is None:
            raise RuntimeError(
                f"could not load Qwen3-ASR model in bf16 or float32: {last_exc}"
            )
        self._model = model

    # -- public API -----------------------------------------------------

    def transcribe_file(self, wav_path: str) -> str:
        """Transcribe an audio file to text.

        Wav files take the fast path; other formats are decoded to a
        temp 16 kHz wav first (soundfile, then PyAV). Returns the plain
        transcript (no timestamps).
        """
        if not os.path.isfile(wav_path):
            raise FileNotFoundError(f"audio file not found: {wav_path}")
        wav_path, duration_s, _tmp = self._normalise_file(wav_path)
        try:
            return self._transcribe_wav(wav_path, duration_s)
        finally:
            if _tmp is not None:
                try:
                    os.unlink(_tmp)
                except OSError:
                    pass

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
        if sample_rate == _SAMPLE_RATE:
            # LOSSLESS path: write the raw PCM bytes unchanged. A float32
            # round-trip (int16 -> /32768 -> *32767 -> int16) loses 1 LSB
            # and flips greedy-decode tokens — proven 2026-11-28: the
            # file path said "49 টা ... দেরি করো না" while the float
            # round-trip said "45 টা ... দেরি কোরো না" on identical audio.
            duration_s = (len(pcm16_bytes) // 2) / _SAMPLE_RATE
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = tf.name
            try:
                with wave.open(tmp_path, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(_SAMPLE_RATE)
                    w.writeframes(pcm16_bytes)
                return self._transcribe_wav(tmp_path, duration_s)
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        audio = np.frombuffer(pcm16_bytes, dtype=np.int16).astype(np.float32)
        audio /= 32768.0
        audio = _resample(audio, sample_rate, _SAMPLE_RATE)
        duration_s = len(audio) / _SAMPLE_RATE
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_path = tf.name
        try:
            _write_wav(tmp_path, audio, _SAMPLE_RATE)
            return self._transcribe_wav(tmp_path, duration_s)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    # -- internals ------------------------------------------------------

    def _transcribe_wav(self, wav_path: str, duration_s: float) -> str:
        """Transcribe a wav, chunking audio over 30 s at silence pauses.

        Audio of 30 s or less takes the eval's exact single-shot path
        (unchanged). Longer audio is split into <=25 s windows at
        silence pauses (engine/chunking.py); each chunk gets its own
        duration-sized budget and the texts are stitched, so long
        dictation cannot truncate.
        """
        if duration_s > _QWEN_CHUNK_S and split_audio_at_pauses is not None:
            audio = _load_audio_float32(wav_path)
            if audio is not None:
                chunks = split_audio_at_pauses(
                    audio, _SAMPLE_RATE, max_window_s=_CHUNK_WINDOW_S)
                if len(chunks) > 1:
                    texts = []
                    for s0, s1 in chunks:
                        texts.append(self._transcribe_chunk(audio[s0:s1]))
                    return " ".join(t for t in texts if t).strip()
        return self._transcribe_single(wav_path, duration_s)

    def _transcribe_chunk(self, audio: np.ndarray) -> str:
        """Transcribe one float32 16 kHz mono chunk via a temp wav."""
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
            tmp_path = tf.name
        try:
            _write_wav(tmp_path, audio, _SAMPLE_RATE)
            return self._transcribe_single(tmp_path, len(audio) / _SAMPLE_RATE)
        finally:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass

    def _transcribe_single(self, wav_path: str, duration_s: float) -> str:
        """The eval's exact usage: chat template + greedy generate."""
        budget = max(_MIN_BUDGET, int(duration_s * _TOKENS_PER_SECOND) + _BUDGET_MARGIN)
        conversation = [
            {"role": "user", "content": [{"type": "audio", "path": str(wav_path)}]},
            {"role": "assistant",
             "content": [{"type": "text",
                          "text": f"language {self.language}<asr_text>"}]},
        ]
        inputs = self._processor.apply_chat_template(
            conversation, tokenize=True, return_dict=True,
            padding=True, continue_final_message=True,
        ).to(self._model.device, self._model.dtype)
        with self._torch.no_grad():
            out = self._model.generate(
                **inputs, max_new_tokens=budget, do_sample=False
            )
        text = self._processor.batch_decode(
            out[:, inputs["input_ids"].shape[1]:], skip_special_tokens=True
        )[0]
        return text.split("<asr_text>", 1)[-1].strip()

    def _normalise_file(self, wav_path: str) -> tuple[str, float, str | None]:
        """Return (wav_path_to_use, duration_s, temp_path_or_None).

        Wav files are used as-is (duration from the header). Anything
        else is decoded to a temp 16 kHz wav (soundfile first, PyAV
        second); an unsupported format raises a clear ValueError.
        """
        try:
            with wave.open(wav_path, "rb") as w:
                frames = w.getnframes()
                rate = w.getframerate()
                if w.getnchannels() == 1 and rate == _SAMPLE_RATE:
                    return wav_path, frames / rate, None
        except (wave.Error, EOFError, OSError):
            pass
        # Not a plain 16 kHz mono wav: decode it.
        try:
            import soundfile as sf

            audio, sr = sf.read(wav_path, dtype="float32", always_2d=True)
            audio = audio.mean(axis=1)
            if sr != _SAMPLE_RATE:
                audio = _resample(audio, sr, _SAMPLE_RATE)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = tf.name
            _write_wav(tmp_path, audio, _SAMPLE_RATE)
            return tmp_path, len(audio) / _SAMPLE_RATE, tmp_path
        except Exception:  # noqa: BLE001 - try PyAV next
            pass
        try:
            import av

            container = av.open(wav_path)
            stream = next(s for s in container.streams if s.type == "audio")
            resampler = av.AudioResampler(
                format="s16", layout="mono", rate=_SAMPLE_RATE
            )
            chunks: list[bytes] = []
            for frame in container.decode(stream):
                for out_frame in resampler.resample(frame):
                    chunks.append(bytes(out_frame.planes[0]))
            pcm = b"".join(chunks)
            audio = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tmp_path = tf.name
            _write_wav(tmp_path, audio, _SAMPLE_RATE)
            return tmp_path, len(audio) / _SAMPLE_RATE, tmp_path
        except Exception as exc:  # noqa: BLE001 - nothing left to try
            raise ValueError(
                f"unsupported audio format (need wav, or soundfile/PyAV to "
                f"decode it): {wav_path}: {exc}"
            ) from exc


def _load_audio_float32(path: str) -> np.ndarray | None:
    """Decode an audio file to float32 16 kHz mono, or None if undecodable.

    Used only so long files can be chunked at silence pauses; any
    failure (no soundfile, unsupported format) returns None and the
    caller falls back to the single-shot path.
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


def _write_wav(path: str, audio: np.ndarray, sample_rate: int) -> None:
    """Write float32 mono audio in [-1, 1] as a 16-bit PCM wav."""
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())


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
#   python qwen_engine.py <model-dir> <wav-file>
# (model path is an argument, never hardcoded)
if __name__ == "__main__":
    import sys

    if len(sys.argv) != 3:
        print("usage: python qwen_engine.py <qwen-model-dir> <wav-file>",
              file=sys.stderr)
        raise SystemExit(2)
    _t0 = time.perf_counter()
    _eng = QwenEngine(model_path=sys.argv[1])
    print(f"load: {time.perf_counter() - _t0:.2f}s "
          f"(dtype { _eng._dtype_used})", file=sys.stderr)
    _t0 = time.perf_counter()
    _text = _eng.transcribe_file(sys.argv[2])
    print(f"transcribe: {time.perf_counter() - _t0:.2f}s", file=sys.stderr)
    print(_text)
