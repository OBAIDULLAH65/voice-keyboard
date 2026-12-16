"""Hands-free continuous dictation (feature #6) — tap once, talk till you stop.

INTEGRATION (for the coordinator — main.py / ui/config.py wiring, NOT done here)
--------------------------------------------------------------------------------
Config fields (ui/config.py):
  dictation_mode: "push_to_talk" | "continuous"  (default "push_to_talk")
  silence_gap_s: float    (default 0.8 — pause that ends a segment)
  quiet_mode: bool        (continuous + quiet combine: gain is applied
                           per frame before the VAD, see quiet_mode.py)

main.py hook points:
  - start_dictation(), when config.dictation_mode == "continuous":
        session = ContinuousDictationSession(source, vad, transcribe_fn,
                                             silence_gap_s=config.silence_gap_s)
        session.start()          # tap once; runs on a worker thread
    stop_dictation():
        session.stop()           # tap again; flushes the final segment
        text = session.transcript_text
        on_transcript_ready(text, tray)   # existing review -> type path
  - transcribe_fn is ``engine.transcribe_file`` (takes a wav path,
    returns str) — the session writes each finished segment to a temp
    wav and calls it. No engine change needed.
  - Push-to-talk is untouched: this session is only constructed in
    continuous mode.

Behaviour (FEATURE-RESEARCH §6): the mic stays open through thinking
pauses. A pause ends a SEGMENT, never the SESSION — the top complaint
about Google Docs Voice Typing is that it auto-stops after ~15 s of
silence and forces a re-click. Here only an explicit stop() (tap again
/ tray Stop) ends the session, and stop() always flushes the final
partial segment so the last words are never lost.

STATUS: code-complete against the AudioSource/VAD seam. Needs the M1
live-mic source to run live; all verification uses FileAudioSource
over synthetic + real wav files. No live-mic test was faked.
"""

from __future__ import annotations

import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import FRAME_SAMPLES, SAMPLE_RATE, AudioSource, VAD, pcm_level, write_pcm_wav

__all__ = ["Segment", "ContinuousDictationSession"]

# transcribe callable: takes a wav file path, returns transcript text.
TranscribeFn = Callable[[str], str]


@dataclass
class Segment:
    """One transcribed chunk of a continuous session."""
    index: int
    text: str
    start_s: float
    duration_s: float
    # Frames of raw audio, kept for debugging/re-transcription only.
    pcm_bytes: bytes = field(default=b"", repr=False)


class ContinuousDictationSession:
    """Tap-once-to-start / tap-again-to-stop dictation over an AudioSource.

    State machine: IDLE -> LISTENING -> STOPPED. While LISTENING the
    loop reads frames, classifies each with the VAD, accumulates speech
    into the current segment, and cuts a segment when silence lasts
    ``silence_gap_s``. Silence at the start (before the first word) is
    ignored — it creates no empty segment. A long thinking pause only
    segments; the session keeps listening until stop() is called.

    Threading: run() blocks on the source; call it on a worker thread
    and stop() from the UI thread. stop() is also safe to call before
    run() (session ends immediately) and twice. EOF from the source
    (FileAudioSource in tests; mic sources run until stop()) ends the
    loop the same way stop() does: flush the partial segment, then exit.
    """

    def __init__(self, source: AudioSource, vad: VAD,
                 transcribe: TranscribeFn,
                 silence_gap_s: float = 0.8,
                 frame_samples: int = FRAME_SAMPLES,
                 sample_rate: int = SAMPLE_RATE,
                 keep_audio: bool = False,
                 on_level=None, on_segment=None):
        """on_level (build-8): optional callable(level 0.0-1.0) fed a
        live mic level per frame (throttled to ~10 Hz) for the main
        window's level bar. A failing callback is swallowed."""
        self.source = source
        self.vad = vad
        self.transcribe = transcribe
        self.silence_gap_s = silence_gap_s
        self.frame_samples = frame_samples
        self.sample_rate = sample_rate
        self.keep_audio = keep_audio
        self.on_level = on_level
        self.on_segment = on_segment
        self._level_tick = 0
        self.segments: list[Segment] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()  # segment buffer: run() vs stop()
        self._state = "IDLE"
        self._tmpdir = tempfile.TemporaryDirectory(prefix="vk-continuous-")
        # Running counters (seconds, from frames read).
        self._elapsed_s = 0.0
        self._segment_start_s: float | None = None
        self._segment_pcm = bytearray()
        self._silence_s = 0.0

    # -- public API ------------------------------------------------------

    @property
    def state(self) -> str:
        """IDLE | LISTENING | STOPPED."""
        return self._state

    @property
    def transcript_text(self) -> str:
        """Running transcript: segments joined in order, one space apart."""
        return " ".join(s.text for s in self.segments if s.text).strip()

    @property
    def elapsed_s(self) -> float:
        return self._elapsed_s

    def start(self) -> None:
        """Mark the session live. Call run() after this (worker thread)."""
        if self._state != "IDLE":
            raise RuntimeError(f"Cannot start a session in state {self._state}")
        self._state = "LISTENING"

    def start_in_thread(self) -> threading.Thread:
        """start() + run() on a daemon worker thread (M1 wiring).

        Returns the thread so the caller can join() it after stop().
        """
        self.start()
        thread = threading.Thread(target=self.run, daemon=True,
                                  name="vk-continuous")
        thread.start()
        self._run_thread = thread
        return thread

    def join(self, timeout: float | None = None) -> None:
        """Wait for the run thread started by start_in_thread()."""
        thread = getattr(self, "_run_thread", None)
        if thread is not None:
            thread.join(timeout=timeout)

    def stop(self) -> None:
        """Tap again: end the session. The run loop flushes the final
        partial segment on its next frame (or immediately if it already
        exited) and then exits. Safe to call twice / before run()."""
        self._stop.set()
        if self._state == "LISTENING":
            # If run() already returned (EOF), flush already happened;
            # _flush_segment is idempotent (no-op on empty buffer).
            self._flush_segment()
            self._state = "STOPPED"

    def run(self) -> list[Segment]:
        """Blocking read loop: run on a worker thread until stop()/EOF.

        Returns the finished segments. Also usable synchronously in
        tests with a FileAudioSource (runs to EOF).
        """
        if self._state == "IDLE":
            self.start()
        frame_s = self.frame_samples / self.sample_rate
        try:
            while not self._stop.is_set():
                frame = self.source.read_frames(self.frame_samples)
                if not frame:
                    break  # end of stream (file double; mic runs till stop)
                if self.on_level is not None:
                    self._level_tick += 1
                    if self._level_tick % 3 == 0:
                        try:
                            self.on_level(pcm_level(frame))
                        except Exception:
                            pass
                self._elapsed_s += frame_s
                with self._lock:
                    if self._stop.is_set():
                        # stop() (other thread) already flushed the open
                        # segment; this frame was read before the stop
                        # landed. Discard it (<= 1 frame, 30 ms) rather
                        # than creating a spurious 1-frame segment.
                        break
                    if self.vad.is_speech(frame):
                        if self._segment_start_s is None:
                            self._segment_start_s = (
                                self._elapsed_s - frame_s)
                        self._segment_pcm.extend(frame)
                        self._silence_s = 0.0
                    else:
                        if self._segment_pcm:
                            self._silence_s += frame_s
                            # Keep trailing-silence frames OUT of the segment
                            # audio (they only waste transcription time).
                            if self._silence_s >= self.silence_gap_s:
                                self._flush_segment_locked()
                    # Leading silence (no open segment): just wait.
        finally:
            with self._lock:
                self._flush_segment_locked()
            self._state = "STOPPED"
            try:
                self.source.close()
            except Exception:
                pass
            # Segment wavs were transcribed already; drop the temp dir
            # (avoids ResourceWarning + /tmp litter across sessions).
            try:
                self._tmpdir.cleanup()
            except Exception:
                pass
        return self.segments

    # -- internals ---------------------------------------------------------

    def _flush_segment(self) -> None:
        """Transcribe the open segment (if any) and append it.

        Thread-safe: may be called from stop() (UI thread) while run()
        is mid-frame. Idempotent — a second call with an empty buffer
        is a no-op, so stop()-then-finally can never double-transcribe.
        """
        with self._lock:
            self._flush_segment_locked()

    def _flush_segment_locked(self) -> None:
        """_flush_segment with self._lock already held."""
        if not self._segment_pcm:
            return
        pcm = bytes(self._segment_pcm)
        start_s = self._segment_start_s or 0.0
        duration_s = len(pcm) / 2 / self.sample_rate
        self._segment_pcm = bytearray()
        self._segment_start_s = None
        self._silence_s = 0.0
        index = len(self.segments)
        wav_path = Path(self._tmpdir.name) / f"segment-{index:03d}.wav"
        write_pcm_wav(wav_path, pcm, self.sample_rate)
        try:
            text = (self.transcribe(str(wav_path)) or "").strip()
        except Exception:
            # One bad segment must not kill the session or lose the
            # segments already collected; record it as empty.
            text = ""
        seg = Segment(
            index=index, text=text, start_s=start_s,
            duration_s=duration_s,
            pcm_bytes=pcm if self.keep_audio else b"")
        self.segments.append(seg)
        if self.on_segment is not None and text:
            try:
                self.on_segment(text)
            except Exception:
                pass  # typing must never kill the session
