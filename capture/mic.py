"""Live microphone capture (Milestone 1, 2026-11-28).

  MicAudioSource  — sounddevice InputStream behind the AudioSource
                    seam (16 kHz mono PCM16, 480-sample frames).
  GainAudioSource — wraps any AudioSource, applies quiet-mode gain
                    per frame (Wave 4 #3) before the VAD / recorder
                    ever sees the frame.
  PushToTalkRecorder — start/stop recording over any AudioSource,
                    VAD auto-stop, max-duration guard; stop() returns
                    the recorded PCM bytes for transcribe_bytes().

INTEGRATION (main.py wiring — done in main.py, not here)
--------------------------------------------------------
  start_dictation() (push-to-talk):
      source = MicAudioSource(device=cfg.mic_device or None)
      if cfg.quiet_mode: source = GainAudioSource(source, cfg.quiet_gain_db, ...)
      vad = SileroVAD(...) if cfg.vad_auto_stop else None
      recorder = PushToTalkRecorder(source, vad=vad,
                                    auto_stop_silence_s=cfg.vad_auto_stop_silence_s)
      recorder.start()                     # worker thread
  stop_dictation():
      pcm = recorder.stop()                # bytes (b"" when silent)
      text = engine.transcribe_bytes(pcm)  # via main.transcribe_bytes
      on_transcript_ready(text, tray)

STATUS — what is real here, what is not
----------------------------------------
  * The code is real and runs on Windows (sounddevice bundles the
    PortAudio DLL in its wheel; no system install needed there).
  * On THIS Linux VM there is no microphone and no PortAudio library,
    so MicAudioSource cannot open a stream here: constructing it
    raises a plain RuntimeError saying so. That is the honest
    behaviour — the Windows smoke test on Mim's PC is still owed
    (BUILD-ORDER.md Milestone 1 acceptance).
  * All verification here uses a stub `sounddevice` module injected
    into sys.modules (its InputStream feeds canned PCM through the
    real callback path) plus FileAudioSource for the recorder — see
    capture/test_m1.py. No live-mic test was faked: the stub tests
    the queue/frame-assembly logic, not a microphone.
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

from . import FRAME_SAMPLES, SAMPLE_RATE, AudioSource, VAD, pcm_level

__all__ = [
    "MicAudioSource",
    "GainAudioSource",
    "PushToTalkRecorder",
    "list_input_devices",
    "MicError",
]


class MicError(RuntimeError):
    """Plain-language microphone failure (no device, no driver, ...)."""


def list_input_devices() -> list[tuple[int, str]]:
    """[(index, name)] of input devices, [] when sounddevice is missing.

    Never raises: Settings uses this to offer a device picker, and a
    missing package must show an empty list, not crash the window.
    """
    try:
        import sounddevice as sd
    except Exception:
        return []
    try:
        devices = sd.query_devices()
    except Exception:
        return []
    out = []
    for i, dev in enumerate(devices):
        try:
            if dev.get("max_input_channels", 0) > 0:
                out.append((i, str(dev.get("name", f"device {i}"))))
        except Exception:
            continue
    return out


class MicAudioSource:
    """Live microphone as an AudioSource (sounddevice, 16 kHz mono).

    The sounddevice callback runs on PortAudio's thread and pushes
    480-sample chunks into a bounded queue; ``read_frames`` assembles
    exact frames from the queue (leftovers carried over) and blocks
    while the stream is open. ``close()`` stops the stream and makes
    any blocked ``read_frames`` return b"" promptly.

    Args:
        device: None = system default input; int = device index;
            str = device name substring (first match wins).
        blocksize: callback chunk size in samples (480 = the seam frame).
        queue_chunks: max queued chunks (~6 s at 480 samples); when
            full the OLDEST chunk is dropped and ``dropped_chunks``
            counts it — the recorder never blocks the audio thread.
    """

    def __init__(self, device=None, blocksize: int = FRAME_SAMPLES,
                 queue_chunks: int = 200):
        try:
            import sounddevice as sd
        except ImportError as exc:
            raise MicError(
                "Microphone capture needs the free `sounddevice` package "
                "(pip install sounddevice==0.5.6). On Windows the "
                "PortAudio driver comes inside the wheel.") from exc
        self._sd = sd
        self.device = device
        self.blocksize = blocksize
        self._queue: queue.Queue[bytes] = queue.Queue(maxsize=queue_chunks)
        self._leftover = bytearray()
        self._closed = False
        self._started = False
        self.dropped_chunks = 0
        self._stream = None
        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                device=device, blocksize=blocksize,
                callback=self._callback)
        except Exception as exc:
            raise MicError(
                "Could not open the microphone "
                f"(device={device!r}). Is a microphone connected and "
                f"allowed for this app? sounddevice said: {exc}") from exc
        try:
            self._stream.start()
        except Exception as exc:
            try:
                self._stream.close()
            except Exception:
                pass
            self._stream = None
            raise MicError(
                "Could not start the microphone "
                f"(device={device!r}): {exc}") from exc
        self._started = True

    # -- sounddevice callback (audio thread: never block, never raise) --
    def _callback(self, indata, frames, time_info, status):
        if status is not None:
            # Input overflow / underflow: log by counting; the audio
            # keeps flowing and the recorder tolerates the gap.
            try:
                self.dropped_chunks += 1
            except Exception:
                pass
        try:
            chunk = bytes(indata)
        except Exception:
            return
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            # Consumer is behind: drop the OLDEST chunk (keeps latency
            # low) instead of blocking the audio thread.
            try:
                self._queue.get_nowait()
            except queue.Empty:
                pass
            try:
                self._queue.put_nowait(chunk)
            except queue.Full:
                pass
            self.dropped_chunks += 1

    # -- AudioSource -----------------------------------------------------
    def read_frames(self, n: int) -> bytes:
        """Return exactly ``n`` samples (2*n bytes) when the stream is
        open, fewer only after close() drained the queue, b"" at EOF."""
        need = 2 * n
        while len(self._leftover) < need:
            if self._closed and self._queue.empty():
                break
            try:
                chunk = self._queue.get(timeout=0.2)
            except queue.Empty:
                if self._closed:
                    break
                continue  # stream open but quiet: keep waiting
            self._leftover.extend(chunk)
        out = bytes(self._leftover[:need])
        del self._leftover[:len(out)]
        return out

    def close(self) -> None:
        """Stop + close the stream. Idempotent; unblocks read_frames."""
        if self._closed:
            return
        self._closed = True
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    # -- helpers -----------------------------------------------------------
    def __enter__(self) -> "MicAudioSource":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class GainAudioSource:
    """Wrap any AudioSource, apply quiet-mode gain per frame.

    Wave 4 #3 integration: when quiet_mode is on, the mic frames are
    amplified BEFORE the VAD and the recorder see them, so soft speech
    counts as speech and the engine receives normal-level audio. The
    gain uses the same soft-clip protection as the file path
    (capture/quiet_mode.amplify_quiet_audio): loud inputs never
    hard-clip, digital silence stays silence.
    """

    def __init__(self, source: AudioSource, gain_db: float = 18.0,
                 noise_suppression: bool = False,
                 vad_threshold_dbfs: float = -50.0):
        self.source = source
        self.gain_db = gain_db
        self.noise_suppression = noise_suppression
        self.vad_threshold_dbfs = vad_threshold_dbfs

    def read_frames(self, n: int) -> bytes:
        from .quiet_mode import QuietModeConfig, apply_quiet_mode
        raw = self.source.read_frames(n)
        if not raw:
            return raw
        return apply_quiet_mode(raw, QuietModeConfig(
            gain_db=self.gain_db,
            vad_threshold_dbfs=self.vad_threshold_dbfs,
            noise_suppression=self.noise_suppression))

    def close(self) -> None:
        self.source.close()


@dataclass
class RecorderResult:
    """What stop() returns: the audio + how it ended."""
    pcm_bytes: bytes
    duration_s: float
    speech_s: float
    stopped_by: str  # "manual" | "vad_auto_stop" | "max_duration" | "eof"


class PushToTalkRecorder:
    """Record-until-stop over any AudioSource; stop() returns PCM bytes.

    The worker thread reads 480-sample frames, feeds the VAD when one
    is given, and accumulates audio. Auto-stop (only when a VAD is
    supplied AND ``auto_stop_silence_s`` is set): after speech has
    started, ``auto_stop_silence_s`` of continuous silence ends the
    recording by itself — the user just stops talking. A
    ``max_duration_s`` guard (default 120 s) ends a forgotten
    recording; it never runs unbounded.

    The first frames of speech can arrive before the VAD's first
    512-sample window completes (see SileroVAD's buffering note), so
    the recorder keeps a short pre-speech pad: the last
    ``pre_speech_pad_s`` of audio before the first speech frame is
    kept in the recording, so no word start is clipped.

    Threading: ``start()`` spawns the worker; ``stop()`` (UI thread)
    ends it and returns the result. Safe to call stop() twice or
    before start(). ``run()`` is the blocking loop (used by start()
    and directly by tests with a FileAudioSource).
    """

    def __init__(self, source: AudioSource, vad: VAD | None = None,
                 auto_stop_silence_s: float | None = 1.5,
                 max_duration_s: float = 120.0,
                 frame_samples: int = FRAME_SAMPLES,
                 pre_speech_pad_s: float = 0.3,
                 on_level=None, on_auto_stop=None):
        """on_level (build-8): optional callable(level 0.0-1.0) fed a
        live mic level per frame (throttled to ~10 Hz) for the main
        window's level bar. Never blocks or breaks the recording:
        a failing callback is swallowed. None = no level reporting."""
        self.source = source
        self.vad = vad
        self.auto_stop_silence_s = auto_stop_silence_s
        self.max_duration_s = max_duration_s
        self.frame_samples = frame_samples
        self.pre_speech_pad_s = pre_speech_pad_s
        self.on_level = on_level
        self.on_auto_stop = on_auto_stop
        self._level_tick = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._result: RecorderResult | None = None
        self._lock = threading.Lock()

    # -- public API ------------------------------------------------------
    def start(self) -> None:
        """Begin recording on a worker thread. No-op if already started."""
        with self._lock:
            if self._thread is not None:
                return
            self._stop.clear()
            self._result = None
            self._thread = threading.Thread(target=self._run_loop,
                                            daemon=True,
                                            name="vk-recorder")
            self._thread.start()

    def stop(self) -> RecorderResult:
        """End the recording and return the audio.

        Blocks briefly (<= ~0.2 s) for the worker to finish its
        current frame. Returns an empty result when nothing was
        recorded (silence-only input, or stop before start).
        """
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=2.0)
        with self._lock:
            result = self._result
        if result is None:
            return RecorderResult(b"", 0.0, 0.0, "manual")
        return result

    def run(self) -> RecorderResult:
        """Blocking record loop (tests + single-threaded use).

        Reads until stop(), VAD auto-stop, max duration, or EOF from
        the source (FileAudioSource in tests; a mic source runs until
        stop()). Returns the result directly.
        """
        return self._run_loop()

    # -- internals ---------------------------------------------------------
    def _run_loop(self) -> RecorderResult:
        frame_s = self.frame_samples / SAMPLE_RATE
        pad_frames = max(1, int(self.pre_speech_pad_s / frame_s))
        pad: list[bytes] = []  # ring of recent frames, pre-speech only
        pcm = bytearray()
        speech_s = 0.0
        elapsed_s = 0.0
        silence_s = 0.0
        seen_speech = False
        stopped_by = "manual"
        try:
            while not self._stop.is_set():
                frame = self.source.read_frames(self.frame_samples)
                if not frame:
                    stopped_by = "eof"
                    break  # end of stream (file double)
                if self.on_level is not None:
                    # Live level for the main window bar: ~10 Hz, and a
                    # slow/broken callback must never stall the audio.
                    self._level_tick += 1
                    if self._level_tick % 3 == 0:
                        try:
                            self.on_level(pcm_level(frame))
                        except Exception:
                            pass
                elapsed_s += frame_s
                if elapsed_s >= self.max_duration_s:
                    stopped_by = "max_duration"
                    # The frame just read is still part of the audio.
                    pcm.extend(frame)
                    break
                is_speech = True
                if self.vad is not None:
                    try:
                        is_speech = self.vad.is_speech(frame)
                    except Exception:
                        # A VAD error must not kill the recording:
                        # treat the frame as speech and keep going.
                        is_speech = True
                if is_speech:
                    if not seen_speech:
                        # First speech: prepend the pad so the word
                        # start (which the VAD saw late) is kept.
                        for pf in pad:
                            pcm.extend(pf)
                        pad = []
                        seen_speech = True
                    pcm.extend(frame)
                    speech_s += frame_s
                    silence_s = 0.0
                else:
                    if seen_speech:
                        silence_s += frame_s
                        # Trailing silence is NOT stored (it only
                        # wastes transcription time) — but it counts
                        # toward auto-stop.
                        if (self.auto_stop_silence_s is not None
                                and silence_s >= self.auto_stop_silence_s):
                            stopped_by = "vad_auto_stop"
                            break
                    else:
                        # Leading silence: keep only the pad window.
                        pad.append(frame)
                        if len(pad) > pad_frames:
                            pad.pop(0)
        finally:
            try:
                self.source.close()
            except Exception:
                pass
        result = RecorderResult(
            pcm_bytes=bytes(pcm),
            duration_s=len(pcm) / 2 / SAMPLE_RATE,
            speech_s=speech_s,
            stopped_by=stopped_by,
        )
        with self._lock:
            self._result = result
        if stopped_by in ("vad_auto_stop", "max_duration") \
                and self.on_auto_stop is not None:
            try:
                self.on_auto_stop(result)
            except Exception:
                pass
        return result
