"""Split long audio into ~10 s windows at silence pauses (early-stop fix).

Why this exists (diagnosed 2026-12-01, ``diag_v8_results.json``):
Whisper-small's decoder can emit at most 448 tokens per window and
Bengali costs ~3 tokens per character, so a 29 s Bengali utterance
needs ~487 tokens — one generate call truncates mid-sentence. The
diagnosis proved it is a budget cap, not EOS: the 225-token output
ends exactly at the cap, disabling EOS gives byte-identical output,
and chunking at real pauses completes all 5 sentences
(WER 81.58% -> 57.89%). Raising the budget to 444 alone gives 73.68%
(the reference still needs 487 tokens), so chunking is the fix that
actually completes the transcript.

Speech detection: SileroVAD when available (the app's real VAD,
``capture.SileroVAD``); RMS energy fallback otherwise. Only stdlib +
numpy at import time — the ``capture`` import is lazy, so this module
also loads when the app runs without the capture package on the path.

Windows-safe: no Linux-only dependency (numpy + optional onnxruntime
through ``capture``).
"""

from __future__ import annotations

import math

import numpy as np

__all__ = ["split_audio_at_pauses", "speech_flags"]

_SAMPLE_RATE = 16000
_FRAME_SAMPLES = 480  # 30 ms at 16 kHz — the AudioSource seam frame
_RMS_THRESHOLD_DBFS = -40.0  # same default as capture.EnergyVAD


def _rms_speech_flags(audio: np.ndarray) -> list[bool]:
    """Per-30 ms-frame speech flags from RMS energy (fallback detector).

    A frame counts as speech when its RMS level is above -40 dBFS.
    On the 5-sentence test file pauses sit at ~0.002-0.007 RMS
    (-54..-43 dBFS) and speech at ~0.06-0.28, so the threshold
    separates them cleanly; it is only a fallback — SileroVAD is
    preferred whenever it loads.
    """
    n_full = len(audio) // _FRAME_SAMPLES
    flags: list[bool] = []
    if n_full:
        frames = audio[:n_full * _FRAME_SAMPLES].reshape(n_full, _FRAME_SAMPLES)
        rms = np.sqrt((frames.astype(np.float64) ** 2).mean(axis=1))
        with np.errstate(divide="ignore"):
            db = 20.0 * np.log10(np.maximum(rms, 1e-9))
        flags = (db > _RMS_THRESHOLD_DBFS).tolist()
    if len(audio) % _FRAME_SAMPLES:
        tail = audio[n_full * _FRAME_SAMPLES:]
        rms = float(np.sqrt((tail.astype(np.float64) ** 2).mean()))
        flags.append(20.0 * math.log10(max(rms, 1e-9)) > _RMS_THRESHOLD_DBFS)
    return flags


def _vad_speech_flags(audio: np.ndarray,
                      sample_rate: int = _SAMPLE_RATE) -> list[bool] | None:
    """Per-30 ms-frame speech flags from SileroVAD, or None if unusable.

    Returns None (caller falls back to RMS) when the capture package
    is not importable, the model file is missing, or onnxruntime is
    absent — chunking must never fail just because the VAD is missing.
    """
    if sample_rate != _SAMPLE_RATE:
        return None  # SileroVAD only runs at 16 kHz
    try:
        from capture import SileroVAD
    except Exception:
        return None
    try:
        vad = SileroVAD()
    except Exception:
        return None
    try:
        vad.reset()
        pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
        flags: list[bool] = []
        for s in range(0, len(pcm), _FRAME_SAMPLES):
            frame = pcm[s:s + _FRAME_SAMPLES]
            if len(frame) < _FRAME_SAMPLES:
                frame = np.pad(frame, (0, _FRAME_SAMPLES - len(frame)))
            flags.append(bool(vad.is_speech(frame.tobytes())))
        return flags
    except Exception:
        return None


def speech_flags(audio: np.ndarray,
                 sample_rate: int = _SAMPLE_RATE) -> tuple[list[bool], str]:
    """Per-30 ms-frame speech flags + which detector produced them.

    Returns (flags, "silero" | "rms"). Never raises: any VAD failure
    degrades to the RMS fallback.
    """
    flags = _vad_speech_flags(audio, sample_rate)
    if flags is not None:
        return flags, "silero"
    return _rms_speech_flags(audio), "rms"


def split_audio_at_pauses(audio: np.ndarray, sample_rate: int = _SAMPLE_RATE,
                          max_window_s: float = 10.0,
                          min_silence_s: float = 0.3,
                          search_s: float = 2.0,
                          min_chunk_s: float = 1.0) -> list[tuple[int, int]]:
    """Split 16 kHz mono float32 audio into windows at silence pauses.

    Returns [(start_sample, end_sample), ...]. Windows are at most
    ``max_window_s`` long; each boundary is the start of a silence run
    of at least ``min_silence_s`` found within ``search_s`` of the
    ``max_window_s`` target, so splits land in real pauses instead of
    mid-word. When no pause is found near a target, the split is a
    hard cut at the target (better than blowing the token budget).

    Audio shorter than ``max_window_s`` returns a single window —
    short dictation behaves exactly as before. Pure-silence windows
    are dropped, and a tiny trailing window (< ``min_chunk_s``) is
    merged into the previous one. Never returns an empty list for
    non-empty audio.
    """
    n = len(audio)
    if n == 0:
        return []
    if n / sample_rate <= max_window_s:
        return [(0, n)]
    flags, _detector = speech_flags(audio, sample_rate)
    n_frames = len(flags)
    if n_frames == 0:
        return [(0, n)]
    max_win_frames = max(1, int(max_window_s * sample_rate / _FRAME_SAMPLES))
    min_sil_frames = max(1, int(min_silence_s * sample_rate / _FRAME_SAMPLES))
    search_frames = int(search_s * sample_rate / _FRAME_SAMPLES)
    min_chunk_frames = max(1, int(min_chunk_s * sample_rate / _FRAME_SAMPLES))

    bounds = [0]  # frame indices of chunk starts
    start = 0
    while True:
        if n_frames - start <= max_win_frames:
            bounds.append(n_frames)
            break
        target = start + max_win_frames
        lo = max(start + min_chunk_frames, target - search_frames)
        hi = min(n_frames, target + search_frames)
        split = None
        i = lo
        while i < hi:
            if not flags[i]:
                j = i
                while j < n_frames and not flags[j]:
                    j += 1
                if j - i >= min_sil_frames:
                    split = i  # split at the start of the silence run
                    break
                i = j
            else:
                i += 1
        if split is None or split <= start + min_chunk_frames:
            split = target  # no pause nearby: hard cut at the target
        bounds.append(split)
        start = split

    chunks: list[tuple[int, int]] = []
    for a, b in zip(bounds, bounds[1:]):
        s0 = a * _FRAME_SAMPLES
        s1 = min(b * _FRAME_SAMPLES, n)
        if s1 <= s0:
            continue
        if not any(flags[a:b]):
            continue  # pure silence: skip
        chunks.append((s0, s1))
    if not chunks:
        return [(0, n)]
    if len(chunks) > 1:
        last_len = chunks[-1][1] - chunks[-1][0]
        if last_len < min_chunk_s * sample_rate:
            chunks[-2] = (chunks[-2][0], chunks[-1][1])
            chunks.pop()
    return chunks
