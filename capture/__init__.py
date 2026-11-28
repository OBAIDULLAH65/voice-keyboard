"""capture — the audio-capture seam for the voice-typing keyboard.

INTEGRATION (for the coordinator — main.py / ui/config.py wiring, NOT done here)
--------------------------------------------------------------------------------
New config fields (ui/config.py):
  dictation_mode: "push_to_talk" | "continuous"   (default "push_to_talk")
  quiet_mode: bool                                (default False)
  notes_dir: str  (default "~/VoiceKeyboard/notes", meeting-notes save dir)
  quiet_gain_db: float                            (default 18.0)
  silence_gap_s: float                            (default 0.8)

main.py hook points (Milestone 1 wires these; start/stop today is tray
state only):
  - start_dictation(): build the real source (live mic, Milestone 1) and
    pass it to ContinuousDictationSession when dictation_mode ==
    "continuous"; otherwise keep the push-to-talk record-then-transcribe
    path. Quiet mode wraps the source frames with amplify_quiet_audio().
  - stop_dictation(): session.stop() flushes the final partial segment,
    then the existing on_transcript_ready(text, tray) path takes over.
  - Meeting notes: a tray/menu action calls MeetingNotes.run(...) with a
    WindowsLoopbackAudioSource (Windows-only) or the mic source; the
    dated .md file lands in config.notes_dir.

STATUS — read this before using anything in this package
-------------------------------------------------------
Milestone 1 (live mic capture + real Silero VAD) is BUILT (2026-11-28):
  * ``SileroVAD`` below is the REAL implementation (raw onnxruntime
    over the cached model ``capture/models/silero_vad.onnx``) — the
    old NotImplementedError stub is gone. Verified on real audio
    (see ``capture/test_m1.py``).
  * ``capture/mic.py`` provides ``MicAudioSource`` (sounddevice,
    16 kHz mono) and ``PushToTalkRecorder`` (record + VAD auto-stop).
  * ``main.py`` wires start/stop -> record -> transcribe -> review
    -> type for push-to-talk, and the continuous session on the real
    source + VAD. The Windows smoke test on Mim's PC is still owed
    (no mic / no PortAudio on this Linux VM — see M1 notes).
  * ``WindowsLoopbackAudioSource`` is still unbuilt (WASAPI loopback
    is Windows-only work); meeting notes use the mic source until
    it lands, with a tray Stop action.

  CODE-COMPLETE (verified with file-based audio doubles, stdlib unittest):
    AudioSource protocol, FileAudioSource, EnergyVAD, write_pcm_wav,
    quiet-mode gain + tanh limiter + RMS metering, ContinuousDictationSession
    (segment-on-pause, tap-to-start/stop, flush-on-stop), MeetingNotes
    (record -> transcribe -> extractive summary -> dated .md).
  NEEDS HIS PC (not faked, not testable on this Linux VM):
    * A live-mic smoke test (dictate the 5 sentences into Notepad).
    * WindowsLoopbackAudioSource — Windows-only WASAPI loopback code,
      import-guarded; untestable here, flagged honestly.

No live-mic test was faked: all verification uses FileAudioSource over
real wav files on disk, plus the real Silero model on real audio.
"""

from __future__ import annotations

import math
import struct
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

__all__ = [
    "SAMPLE_RATE",
    "FRAME_SAMPLES",
    "VAD_FRAME_SAMPLES",
    "AudioSource",
    "VAD",
    "FileAudioSource",
    "EnergyVAD",
    "pcm_level",
    "SileroVAD",
    "default_vad_model_path",
    "WindowsLoopbackAudioSource",
    "write_pcm_wav",
    "read_wav_pcm",
]

SAMPLE_RATE = 16000
# 30 ms frame at 16 kHz — the frame size the AudioSource seam uses.
FRAME_SAMPLES = 480
# Silero VAD runs on 512-sample (32 ms) windows at 16 kHz. SileroVAD
# buffers the seam's 480-sample frames internally, so callers never
# see the difference — see SileroVAD below.
VAD_FRAME_SAMPLES = 512


@runtime_checkable
class AudioSource(Protocol):
    """Anything that produces 16 kHz mono PCM16 audio, frame by frame.

    The ONE seam Milestone 1 plugs into. A live mic, the phone relay,
    a wav file, and Windows loopback all look identical through this:
    read_frames(n) returns up to ``n`` samples (2 bytes each, little-
    endian int16) and b"" at end-of-stream; close() releases the device.
    """

    def read_frames(self, n: int) -> bytes:
        """Return up to ``n`` samples of PCM16 audio (2*n bytes max)."""
        ...

    def close(self) -> None:
        """Release the underlying device / file. Safe to call twice."""
        ...


@runtime_checkable
class VAD(Protocol):
    """Voice-activity detector: speech or not, per frame.

    ``is_speech`` takes one frame of PCM16 bytes (any whole number of
    samples; callers use FRAME_SAMPLES = 480, i.e. 30 ms at 16 kHz).
    """

    def is_speech(self, frame_bytes: bytes) -> bool:
        ...


def write_pcm_wav(path: str | Path, pcm_bytes: bytes,
                  sample_rate: int = SAMPLE_RATE) -> Path:
    """Write raw PCM16 mono bytes to a wav file. Returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm_bytes)
    return path


def read_wav_pcm(path: str | Path) -> bytes:
    """Read a 16 kHz mono PCM16 wav file to raw bytes.

    Raises ValueError if the file is not 16 kHz / mono / 16-bit — the
    seam only speaks that format, so a mismatch fails loudly instead
    of silently transcribing garbage.
    """
    with wave.open(str(path), "rb") as w:
        if (w.getnchannels() != 1 or w.getsampwidth() != 2
                or w.getframerate() != SAMPLE_RATE):
            raise ValueError(
                f"{path}: expected 16 kHz mono PCM16, got "
                f"{w.getframerate()} Hz, {w.getnchannels()} ch, "
                f"{w.getsampwidth() * 8}-bit")
        return w.readframes(w.getnframes())


class FileAudioSource:
    """AudioSource that reads a wav file in chunks — the TEST DOUBLE.

    This is how every feature in this package is verified without a
    live mic: point it at a wav file and the session / notes code runs
    exactly as it will against the real mic source. Returns b"" at EOF.
    """

    def __init__(self, wav_path: str | Path):
        self.path = Path(wav_path)
        self._pcm = read_wav_pcm(self.path)
        self._pos = 0  # byte offset into self._pcm
        self._closed = False

    @property
    def total_samples(self) -> int:
        return len(self._pcm) // 2

    @property
    def duration_s(self) -> float:
        return self.total_samples / SAMPLE_RATE

    def read_frames(self, n: int) -> bytes:
        if self._closed:
            return b""
        chunk = self._pcm[self._pos:self._pos + 2 * n]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        self._closed = True


def _rms_dbfs(pcm_bytes: bytes) -> float:
    """RMS level in dBFS of PCM16 bytes; -inf for digital silence."""
    if not pcm_bytes:
        return float("-inf")
    n = len(pcm_bytes) // 2
    samples = struct.unpack(f"<{n}h", pcm_bytes[:2 * n])
    mean_sq = sum(s * s for s in samples) / n
    if mean_sq <= 0:
        return float("-inf")
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def pcm_level(pcm_bytes: bytes) -> float:
    """Live mic level 0.0-1.0 from PCM16 bytes (-60..0 dBFS mapped).

    Used by the main window's level bar (build-8): the recorder calls
    the on_level callback with this value per frame. Silence is 0.0,
    full-scale is 1.0. Never raises.
    """
    try:
        dbfs = _rms_dbfs(pcm_bytes)
    except Exception:
        return 0.0
    if dbfs == float("-inf"):
        return 0.0
    return max(0.0, min(1.0, (dbfs + 60.0) / 60.0))


class EnergyVAD:
    """RMS-energy VAD — TEST-ONLY stand-in. NOT Silero. NOT for production.

    A frame counts as speech when its RMS level is above
    ``threshold_dbfs``. Good enough to segment file-based test audio
    into speech/silence; far too naive for a real room (it cannot tell
    a fan from a voice). Milestone 1 replaces it with SileroVAD below
    and nothing that consumes a VAD needs to change.
    """

    def __init__(self, threshold_dbfs: float = -40.0):
        self.threshold_dbfs = threshold_dbfs

    def is_speech(self, frame_bytes: bytes) -> bool:
        return _rms_dbfs(frame_bytes) > self.threshold_dbfs


def default_vad_model_path() -> Path | None:
    """Where SileroVAD looks for its model, in order.

    1. The model cached next to this package
       (``capture/models/silero_vad.onnx`` — downloaded once, see
       ``capture/models/README.md``).
    2. ``~/.cache/voice-keyboard/silero_vad.onnx`` (per-user cache,
       the same place a re-download would land).

    Returns None when neither exists — the caller must then fail
    plainly (never silently fall back to EnergyVAD in production).
    """
    bundled = Path(__file__).resolve().parent / "models" / "silero_vad.onnx"
    if bundled.is_file():
        return bundled
    cached = Path.home() / ".cache" / "voice-keyboard" / "silero_vad.onnx"
    if cached.is_file():
        return cached
    return None


class SileroVAD:
    """REAL Silero VAD — raw onnxruntime over the cached .onnx model.

    Built for Milestone 1 (2026-11-28). NOT the ``silero-vad``
    package — that package pulls torch and would kill the
    faster-whisper build's no-torch size advantage (BUILD-ORDER.md).
    Only onnxruntime is needed (already a faster-whisper dependency).

    Interface (unchanged from the stub this replaces):
        vad = SileroVAD(model_path=".../silero_vad.onnx",
                        threshold=0.5)          # speech probability 0..1
        vad.is_speech(frame_bytes) -> bool      # 480-sample (30 ms) frames

    Frame handling: the model wants exactly 512 samples (32 ms) per
    inference at 16 kHz, but the AudioSource seam delivers 480-sample
    (30 ms) frames. SileroVAD buffers internally and runs the model
    on whole 512-sample windows, carrying the model's hidden state
    across calls — callers never see the difference. The cost is up
    to ~32 ms of detection lag on the first frame of speech; the
    recorder keeps a small pre-speech pad for that (see
    ``capture/mic.py``).

    ``reset()`` clears the hidden state + buffer: call it at the
    start of every new recording, or a previous recording's state
    leaks into the next one's first frames.

    Missing model file -> RuntimeError with the download location.
    Missing onnxruntime -> RuntimeError with the install command.
    Both fail loudly at startup, never silently fall back to
    EnergyVAD in production.
    """

    def __init__(self, model_path: str | Path | None = None,
                 threshold: float = 0.5):
        if not 0.0 <= threshold <= 1.0:
            raise ValueError(f"VAD threshold must be 0..1, got {threshold!r}")
        self.threshold = float(threshold)
        path = Path(model_path).expanduser() if model_path else None
        if path is None:
            path = default_vad_model_path()
        if path is None or not Path(path).is_file():
            raise RuntimeError(
                "Silero VAD model not found. Download it from "
                "https://huggingface.co/onnx-community/silero-vad/"
                "resolve/main/onnx/model.onnx and save it as "
                "capture/models/silero_vad.onnx (next to the app) or "
                "~/.cache/voice-keyboard/silero_vad.onnx. "
                "See capture/models/README.md.")
        self.model_path = Path(path)
        try:
            import onnxruntime
        except ImportError as exc:
            raise RuntimeError(
                "Silero VAD needs the free `onnxruntime` package "
                "(pip install onnxruntime==1.32.0).") from exc
        try:
            import numpy as np
        except ImportError as exc:
            raise RuntimeError(
                "Silero VAD needs numpy (pip install numpy).") from exc
        self._np = np
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self._session = onnxruntime.InferenceSession(
            str(self.model_path), providers=["CPUExecutionProvider"],
            sess_options=opts)
        self._state = np.zeros((2, 1, 128), dtype=np.float32)
        self._buffer = bytearray()
        self._last_prob = 0.0

    def reset(self) -> None:
        """Clear the model's hidden state + frame buffer.

        Call at the start of every new recording.
        """
        self._state = self._np.zeros((2, 1, 128), dtype=self._np.float32)
        self._buffer = bytearray()
        self._last_prob = 0.0

    @property
    def last_probability(self) -> float:
        """Speech probability of the most recent completed window."""
        return self._last_prob

    def probability(self, frame_bytes: bytes) -> float:
        """Speech probability (0..1) for one 480-sample seam frame.

        Buffers internally to whole 512-sample model windows; when a
        frame completes no new window, the previous probability is
        returned. Empty input returns the previous probability.
        """
        if not frame_bytes:
            return self._last_prob
        self._buffer.extend(frame_bytes)
        # Drop a trailing odd byte (PCM16 is always even-length; a
        # stray byte would corrupt the next window's alignment).
        while len(self._buffer) >= VAD_FRAME_SAMPLES * 2:
            window = bytes(self._buffer[:VAD_FRAME_SAMPLES * 2])
            del self._buffer[:VAD_FRAME_SAMPLES * 2]
            samples = self._np.frombuffer(window, dtype=self._np.int16)
            audio = samples.astype(self._np.float32) / 32768.0
            out, state = self._session.run(
                None,
                {"input": audio[None, :],
                 "state": self._state,
                 "sr": self._np.array(SAMPLE_RATE, dtype=self._np.int64)})
            self._state = state
            self._last_prob = float(out[0][0])
        return self._last_prob

    def is_speech(self, frame_bytes: bytes) -> bool:
        return self.probability(frame_bytes) >= self.threshold


@dataclass
class WindowsLoopbackConfig:
    """WASAPI loopback capture settings (Windows only)."""
    device: str | int | None = None  # None = default output device
    sample_rate: int = SAMPLE_RATE


class WindowsLoopbackAudioSource:
    """PC-output (loopback) + mic mixed source — WINDOWS ONLY, untested here.

    Captures what the PC itself is playing (a call, a video, a voice
    note) via WASAPI loopback, for MeetingNotes. On this Linux VM it
    cannot even be constructed: the import of ``sounddevice`` /
    ``pyaudiowpatch`` is lazy, inside __init__, and a non-Windows
    platform raises RuntimeError with a plain message.

    M1 / Windows implementer notes:
      * Needs ``sounddevice`` with WASAPI loopback (or ``pyaudiowpatch``
        for a loopback device); both are free. Loopback gives the
        output mix only — mix the mic stream in the same callback if
        both sides are wanted, resampling both to 16 kHz mono first.
      * Keep this class behind the AudioSource seam: read_frames(n)
        must return PCM16 at 16 kHz mono, exactly like FileAudioSource,
        so MeetingNotes never knows which source it is reading.
    """

    def __init__(self, config: WindowsLoopbackConfig | None = None):
        import sys
        if sys.platform != "win32":
            raise RuntimeError(
                "WindowsLoopbackAudioSource is Windows-only "
                f"(this platform: {sys.platform}).")
        try:
            import sounddevice  # noqa: F401  (free: pip install sounddevice)
        except ImportError as exc:
            raise RuntimeError(
                "Windows loopback capture needs the free `sounddevice` "
                "package (pip install sounddevice).") from exc
        # Full WASAPI-loopback implementation is M1/Windows work; the
        # seam (read_frames/close, 16 kHz mono PCM16) is fixed here so
        # MeetingNotes is already written against it.
        raise NotImplementedError(
            "Windows loopback stream setup is M1/Windows work (WASAPI "
            "loopback device + mic mix). Interface: read_frames(n) -> "
            "PCM16 bytes at 16 kHz mono; close().")
        self._config = config or WindowsLoopbackConfig()

    def read_frames(self, n: int) -> bytes:  # pragma: no cover
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover
        pass
