"""Tests for capture.session (feature #6) — stdlib unittest only.

Run:  python3 -m unittest discover -s capture -p "test_*.py" -v
(from ~/workspace/goals/goal/app/)

All audio is synthetic (sine bursts = speech, zeros = silence) fed
through FileAudioSource, with a stub transcribe callable returning
canned text per segment. No mic, no model.
"""
import math
import struct
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from capture import FileAudioSource, EnergyVAD, write_pcm_wav
from capture.session import ContinuousDictationSession

SAMPLE_RATE = 16000


def tone(seconds: float, freq: float = 440.0, amp: int = 12000) -> bytes:
    n = int(seconds * SAMPLE_RATE)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * freq * i / SAMPLE_RATE))
                                     for i in range(n)))


def silence(seconds: float) -> bytes:
    return bytes(int(seconds * SAMPLE_RATE) * 2)


def make_wav(pcm: bytes, tmpdir: str) -> str:
    path = str(Path(tmpdir) / "input.wav")
    write_pcm_wav(path, pcm)
    return path


class StubTranscriber:
    """Returns canned text per segment; records the wav it was given."""

    def __init__(self, texts):
        self.texts = list(texts)
        self.calls = []
        self.wav_paths = []

    def __call__(self, wav_path: str) -> str:
        self.wav_paths.append(wav_path)
        # The segment wav must be a real, readable wav file.
        with wave.open(wav_path, "rb") as w:
            assert w.getnchannels() == 1 and w.getframerate() == 16000
            assert w.getnframes() > 0
        idx = len(self.calls)
        self.calls.append(wav_path)
        return self.texts[idx] if idx < len(self.texts) else f"extra-{idx}"


class SlowSource:
    """AudioSource that yields frames with a small delay (for stop() tests)."""

    def __init__(self, pcm: bytes, frame_samples: int = 480, delay: float = 0.02):
        self._pcm = pcm
        self._pos = 0
        self._frame = frame_samples
        self._delay = delay

    def read_frames(self, n: int) -> bytes:
        time.sleep(self._delay)
        chunk = self._pcm[self._pos:self._pos + 2 * n]
        self._pos += len(chunk)
        return chunk

    def close(self) -> None:
        pass


class TestContinuousDictation(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.vad = EnergyVAD(threshold_dbfs=-40.0)

    def tearDown(self):
        self._tmp.cleanup()

    def _run(self, pcm, texts, silence_gap_s=0.8):
        wav = make_wav(pcm, self._tmp.name)
        stub = StubTranscriber(texts)
        session = ContinuousDictationSession(
            FileAudioSource(wav), self.vad, stub, silence_gap_s=silence_gap_s)
        segments = session.run()
        return session, stub, segments

    def test_long_pause_segments_but_does_not_stop_session(self):
        """tone, 1.0 s pause (> 0.8 gap), tone -> 2 segments, in order."""
        pcm = tone(0.5) + silence(1.0) + tone(0.5)
        session, stub, segs = self._run(pcm, ["first words", "second words"])
        self.assertEqual([s.text for s in segs], ["first words", "second words"])
        self.assertEqual(session.transcript_text, "first words second words")
        self.assertEqual(session.state, "STOPPED")
        self.assertEqual(len(stub.calls), 2)

    def test_short_pause_does_not_split(self):
        """tone, 0.3 s pause (< 0.8 gap), tone -> ONE segment."""
        pcm = tone(0.5) + silence(0.3) + tone(0.5)
        _, stub, segs = self._run(pcm, ["all of it"])
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0].text, "all of it")
        self.assertEqual(len(stub.calls), 1)

    def test_leading_silence_creates_no_empty_segment(self):
        pcm = silence(1.5) + tone(0.5)
        _, stub, segs = self._run(pcm, ["only this"])
        self.assertEqual(len(segs), 1)
        self.assertEqual(segs[0].text, "only this")

    def test_all_silence_produces_no_segments(self):
        _, stub, segs = self._run(silence(2.0), [])
        self.assertEqual(segs, [])
        self.assertEqual(session_transcript(segs), "")
        self.assertEqual(stub.calls, [])

    def test_stop_flushes_final_partial_segment(self):
        """Tap again mid-speech: the open segment is transcribed, not lost."""
        pcm = tone(1.0)  # no trailing silence at all
        stub = StubTranscriber(["last words"])
        session = ContinuousDictationSession(
            SlowSource(pcm), self.vad, stub, silence_gap_s=0.8)
        t = threading.Thread(target=session.run)
        t.start()
        time.sleep(0.25)  # some frames consumed; segment open, unflushed
        self.assertEqual(session.state, "LISTENING")
        self.assertEqual(session.segments, [])
        session.stop()  # tap again
        t.join(timeout=5)
        self.assertFalse(t.is_alive())
        self.assertEqual([s.text for s in session.segments], ["last words"])
        self.assertEqual(session.transcript_text, "last words")

    def test_stop_is_idempotent_and_state_is_stopped(self):
        session, _, _ = self._run(tone(0.3), ["x"])
        session.stop()
        session.stop()
        self.assertEqual(session.state, "STOPPED")

    def test_segment_start_times_increase(self):
        pcm = tone(0.5) + silence(1.0) + tone(0.5)
        _, _, segs = self._run(pcm, ["a", "b"])
        self.assertLess(segs[0].start_s, segs[1].start_s)
        self.assertAlmostEqual(segs[0].start_s, 0.0, delta=0.05)
        self.assertAlmostEqual(segs[1].start_s, 1.5, delta=0.1)


def session_transcript(segs):
    return " ".join(s.text for s in segs if s.text).strip()


if __name__ == "__main__":
    unittest.main()
