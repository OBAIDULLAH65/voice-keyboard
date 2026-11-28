"""Tests for Milestone 1 — live mic capture + real Silero VAD.

Run with the venv that has onnxruntime + numpy (no sounddevice needed):
    ~/whisper-venv/bin/python -m unittest discover -s capture -p "test_m1.py" -v
(from ~/workspace/goals/goal/app/)

What is genuinely verified here (nothing faked):
  * SileroVAD runs the REAL cached model (capture/models/silero_vad.onnx)
    on REAL audio — Mim's 5 test sentences (hidden_files/test-audio-16k.wav):
    most frames classify as speech, digital silence does not.
  * PushToTalkRecorder records that same real audio through
    FileAudioSource + the real VAD (auto-stop on trailing silence).
  * ContinuousDictationSession segments the real audio with the real
    VAD (the live path's VAD, replacing test-only EnergyVAD).

What is NOT a live-mic test (and says so):
  * MicAudioSource is verified through a stub `sounddevice` module
    injected into sys.modules: its InputStream feeds canned PCM via
    the real callback path, so the queue / frame-assembly / close
    logic is exercised — but no microphone exists on this VM. The
    no-sounddevice failure (plain MicError) is also tested. The real
    microphone smoke test on Mim's PC is still owed (BUILD-ORDER.md).
"""

from __future__ import annotations

import math
import struct
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from types import ModuleType

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from capture import (
    FRAME_SAMPLES,
    FileAudioSource,
    SileroVAD,
    default_vad_model_path,
    read_wav_pcm,
    write_pcm_wav,
)
from capture.mic import (
    GainAudioSource,
    MicAudioSource,
    MicError,
    PushToTalkRecorder,
    list_input_devices,
)
from capture.session import ContinuousDictationSession

APP_DIR = Path(__file__).resolve().parent.parent
SPEECH_WAV = (APP_DIR.parent / "hidden_files" / "test-audio-16k.wav")
SAMPLE_RATE = 16000


def tone(seconds: float, freq: float = 440.0, amp: int = 12000) -> bytes:
    n = int(seconds * SAMPLE_RATE)
    return struct.pack(
        f"<{n}h",
        *(int(amp * math.sin(2 * math.pi * freq * i / SAMPLE_RATE))
          for i in range(n)))


def silence(seconds: float) -> bytes:
    return bytes(int(seconds * SAMPLE_RATE) * 2)


def rms_dbfs(pcm: bytes) -> float:
    n = len(pcm) // 2
    if n == 0:
        return float("-inf")
    samples = struct.unpack(f"<{n}h", pcm[:2 * n])
    mean_sq = sum(s * s for s in samples) / n
    if mean_sq <= 0:
        return float("-inf")
    return 20.0 * math.log10(math.sqrt(mean_sq) / 32768.0)


def speech_frames(vad: SileroVAD, pcm: bytes) -> tuple[int, int, float]:
    """(speech_frames, total_frames, mean_prob) over 480-sample frames."""
    total = 0
    speech = 0
    probs = []
    for i in range(0, len(pcm) - FRAME_SAMPLES * 2 + 1, FRAME_SAMPLES * 2):
        frame = pcm[i:i + FRAME_SAMPLES * 2]
        p = vad.probability(frame)
        probs.append(p)
        total += 1
        if p >= vad.threshold:
            speech += 1
    return speech, total, (sum(probs) / len(probs) if probs else 0.0)


class TestSileroVADRealModel(unittest.TestCase):
    """The real model on real audio — not a stub."""

    @classmethod
    def setUpClass(cls):
        cls.model_path = default_vad_model_path()
        assert cls.model_path is not None, "bundled VAD model missing"
        cls.speech_pcm = read_wav_pcm(SPEECH_WAV)

    def test_bundled_model_exists(self):
        self.assertTrue(self.model_path.is_file())
        self.assertGreater(self.model_path.stat().st_size, 1_000_000)

    def test_real_speech_is_mostly_speech(self):
        vad = SileroVAD()
        speech, total, mean_prob = speech_frames(vad, self.speech_pcm)
        self.assertGreater(total, 500, "expected hundreds of frames")
        frac = speech / total
        # The 5 sentences have real pauses between them: most frames
        # are speech, but not all of them.
        self.assertGreater(frac, 0.5, f"only {frac:.2f} of frames speech")
        self.assertLess(frac, 0.95, f"suspiciously all speech: {frac:.2f}")
        self.assertGreater(mean_prob, 0.4)

    def test_digital_silence_is_never_speech(self):
        vad = SileroVAD()
        speech, total, mean_prob = speech_frames(vad, silence(3.0))
        self.assertEqual(total, 100)
        self.assertEqual(speech, 0, f"silence scored as speech: {mean_prob:.3f}")
        self.assertLess(mean_prob, 0.1)

    def test_reset_clears_state(self):
        vad = SileroVAD()
        speech_frames(vad, self.speech_pcm[:SAMPLE_RATE * 2 * 5])
        self.assertGreater(vad.last_probability, 0.0)
        vad.reset()
        self.assertEqual(vad.last_probability, 0.0)
        speech, total, _ = speech_frames(vad, silence(1.0))
        self.assertEqual(speech, 0)

    def test_probability_is_bounded(self):
        vad = SileroVAD()
        for i in range(0, len(self.speech_pcm) - 960 + 1, 960):
            p = vad.probability(self.speech_pcm[i:i + 960])
            self.assertGreaterEqual(p, 0.0)
            self.assertLessEqual(p, 1.0)

    def test_missing_model_fails_plainly(self):
        with self.assertRaises(RuntimeError) as ctx:
            SileroVAD(model_path="/nonexistent/silero_vad.onnx")
        self.assertIn("not found", str(ctx.exception))
        self.assertIn("huggingface", str(ctx.exception))

    def test_bad_threshold_rejected(self):
        with self.assertRaises(ValueError):
            SileroVAD(threshold=1.5)


# -- stub sounddevice -------------------------------------------------------

def make_stub_sounddevice(pcm: bytes, devices=None):
    """A fake `sounddevice` module: InputStream feeds canned PCM via
    the real callback path. `feed_on_start=False` feeds nothing (for
    the blocking-read test)."""
    mod = ModuleType("sounddevice")
    feed = {"pcm": pcm}

    class StubStream:
        def __init__(self, samplerate, channels, dtype, device,
                     blocksize, callback):
            self.samplerate = samplerate
            self.blocksize = blocksize
            self.callback = callback
            self.device = device
            self._closed = False

        def start(self):
            data = feed["pcm"]
            step = self.blocksize * 2
            for i in range(0, len(data), step):
                if self._closed:
                    break
                chunk = data[i:i + step]
                if len(chunk) < step:
                    chunk = chunk + b"\x00" * (step - len(chunk))
                self.callback(chunk, self.blocksize, None, None)

        def stop(self):
            self._closed = True

        def close(self):
            self._closed = True

    def query_devices():
        return devices if devices is not None else [
            {"name": "Stub Mic", "max_input_channels": 2},
            {"name": "Stub Speakers", "max_input_channels": 0},
        ]

    mod.InputStream = StubStream
    mod.query_devices = query_devices
    return mod


class TestMicAudioSource(unittest.TestCase):
    def test_no_sounddevice_fails_plainly(self):
        # This VM has no sounddevice installed: the error must say so
        # and name the install — not crash with an ImportError.
        self.assertNotIn("sounddevice", sys.modules)
        with self.assertRaises(MicError) as ctx:
            MicAudioSource()
        self.assertIn("sounddevice", str(ctx.exception))
        self.assertIn("pip install", str(ctx.exception))

    def test_list_devices_empty_without_sounddevice(self):
        self.assertEqual(list_input_devices(), [])

    def test_stub_stream_reads_exact_frames(self):
        pcm = tone(1.0)  # 1 s of tone, 33 x 480-sample frames
        stub = make_stub_sounddevice(pcm)
        with unittest.mock.patch.dict(sys.modules, {"sounddevice": stub}):
            src = MicAudioSource()
            try:
                got = src.read_frames(FRAME_SAMPLES)
                self.assertEqual(len(got), FRAME_SAMPLES * 2)
                self.assertEqual(got, pcm[:FRAME_SAMPLES * 2])
                # Second frame: the next 480 samples.
                got2 = src.read_frames(FRAME_SAMPLES)
                self.assertEqual(got2, pcm[FRAME_SAMPLES * 2:FRAME_SAMPLES * 4])
                # A 1000-sample read spans chunk boundaries.
                got3 = src.read_frames(1000)
                self.assertEqual(len(got3), 2000)
                self.assertEqual(got3, pcm[FRAME_SAMPLES * 4:FRAME_SAMPLES * 4 + 2000])
            finally:
                src.close()

    def test_close_unblocks_read_and_is_idempotent(self):
        stub = make_stub_sounddevice(b"")  # feeds nothing
        with unittest.mock.patch.dict(sys.modules, {"sounddevice": stub}):
            src = MicAudioSource()
            result = {}

            def _read():
                result["data"] = src.read_frames(FRAME_SAMPLES)

            t = threading.Thread(target=_read, daemon=True)
            t.start()
            time.sleep(0.3)
            self.assertTrue(t.is_alive(), "read should block while open")
            src.close()
            t.join(timeout=2.0)
            self.assertFalse(t.is_alive(), "close() must unblock read_frames")
            self.assertEqual(result["data"], b"")
            src.close()  # second close: no error
            self.assertEqual(src.read_frames(FRAME_SAMPLES), b"")

    def test_queue_overflow_drops_oldest_and_counts(self):
        # 3 s of audio into a 5-chunk queue: most of it must drop,
        # the recorder must still get data, and drops are counted.
        pcm = tone(3.0)
        stub = make_stub_sounddevice(pcm)
        with unittest.mock.patch.dict(sys.modules, {"sounddevice": stub}):
            src = MicAudioSource(queue_chunks=5)
            try:
                self.assertGreater(src.dropped_chunks, 0)
                got = src.read_frames(FRAME_SAMPLES)
                self.assertEqual(len(got), FRAME_SAMPLES * 2)
            finally:
                src.close()

    def test_list_devices_with_stub(self):
        stub = make_stub_sounddevice(b"")
        with unittest.mock.patch.dict(sys.modules, {"sounddevice": stub}):
            devs = list_input_devices()
        self.assertEqual(devs, [(0, "Stub Mic")])


class TestGainAudioSource(unittest.TestCase):
    def test_quiet_tone_is_boosted(self):
        quiet = tone(0.5, amp=1000)  # ~-30 dBFS
        src = GainAudioSource(
            FileAudioSource(_write_wav(quiet)), gain_db=18.0)
        out = b""
        while True:
            chunk = src.read_frames(FRAME_SAMPLES)
            if not chunk:
                break
            out += chunk
        self.assertGreater(rms_dbfs(out) - rms_dbfs(quiet), 10.0)
        src.close()

    def test_silence_stays_silence(self):
        src = GainAudioSource(
            FileAudioSource(_write_wav(silence(0.5))), gain_db=18.0)
        out = src.read_frames(FRAME_SAMPLES * 10)
        self.assertEqual(out, b"\x00" * len(out))
        src.close()


def _write_wav(pcm: bytes) -> str:
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".wav")
    import os
    os.close(fd)
    write_pcm_wav(path, pcm)
    return path


class TestPushToTalkRecorder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speech_pcm = read_wav_pcm(SPEECH_WAV)

    def test_records_real_speech_to_eof(self):
        src = FileAudioSource(SPEECH_WAV)
        rec = PushToTalkRecorder(src, vad=SileroVAD(),
                                 auto_stop_silence_s=None)
        result = rec.run()
        self.assertGreater(result.duration_s, 15.0,
                           "most of the 29 s file should be recorded")
        self.assertLessEqual(result.duration_s, 29.1)
        self.assertGreater(result.speech_s, 10.0)
        self.assertEqual(result.stopped_by, "eof")

    def test_auto_stop_on_trailing_silence(self):
        # Speech, 2 s of silence, speech again — the recorder must
        # stop by itself in the silence and keep only the first part.
        # NOTE on the fixture: Mim's recording has ~0.9 s of lead
        # silence and ~1 s pauses between sentences, so the head must
        # be long enough (8 s) and the auto-stop gap (1.5 s) longer
        # than an inter-sentence pause — otherwise it correctly
        # segments at the pause instead (that is the feature working).
        head = self.speech_pcm[:SAMPLE_RATE * 2 * 8]
        pcm = head + silence(2.0) + head
        path = _write_wav(pcm)
        rec = PushToTalkRecorder(FileAudioSource(path), vad=SileroVAD(),
                                 auto_stop_silence_s=1.5)
        result = rec.run()
        self.assertEqual(result.stopped_by, "vad_auto_stop")
        self.assertLess(result.duration_s, 7.0,
                        "should stop before the second burst")
        self.assertGreater(result.duration_s, 3.0)

    def test_silence_only_records_nothing(self):
        path = _write_wav(silence(3.0))
        rec = PushToTalkRecorder(FileAudioSource(path), vad=SileroVAD(),
                                 auto_stop_silence_s=0.5)
        result = rec.run()
        self.assertEqual(result.pcm_bytes, b"")
        self.assertEqual(result.duration_s, 0.0)
        self.assertEqual(result.stopped_by, "eof")

    def test_manual_stop_and_double_stop(self):
        # A file source reads at full speed (no real-time pacing), so
        # the recorder would hit EOF in milliseconds. Pace the reads
        # like a real mic: 30 ms per frame.
        class PacedAudioSource:
            def __init__(self, inner):
                self._inner = inner

            def read_frames(self, n):
                time.sleep(n / SAMPLE_RATE)
                return self._inner.read_frames(n)

            def close(self):
                self._inner.close()

        rec = PushToTalkRecorder(
            PacedAudioSource(FileAudioSource(SPEECH_WAV)), vad=None,
            auto_stop_silence_s=None)
        rec.start()
        time.sleep(0.2)
        result = rec.stop()
        self.assertGreater(result.duration_s, 0.0)
        self.assertLess(result.duration_s, 1.0)
        self.assertEqual(result.stopped_by, "manual")
        again = rec.stop()
        self.assertEqual(again.pcm_bytes, result.pcm_bytes)

    def test_stop_before_start_is_empty(self):
        rec = PushToTalkRecorder(FileAudioSource(SPEECH_WAV))
        result = rec.stop()
        self.assertEqual(result.pcm_bytes, b"")
        self.assertEqual(result.stopped_by, "manual")

    def test_max_duration_guard(self):
        path = _write_wav(tone(5.0))
        rec = PushToTalkRecorder(FileAudioSource(path), vad=None,
                                 auto_stop_silence_s=None,
                                 max_duration_s=0.5)
        result = rec.run()
        self.assertEqual(result.stopped_by, "max_duration")
        self.assertLess(result.duration_s, 1.0)


class TestContinuousSessionWithRealVAD(unittest.TestCase):
    """The live continuous path: real source + real Silero VAD."""

    def test_segments_real_speech(self):
        calls = []

        def fake_transcribe(wav_path):
            calls.append(wav_path)
            return "segment text"

        session = ContinuousDictationSession(
            FileAudioSource(SPEECH_WAV), vad=SileroVAD(),
            transcribe=fake_transcribe, silence_gap_s=0.8)
        segments = session.run()
        self.assertGreaterEqual(len(segments), 1)
        self.assertEqual(len(calls), len(segments))
        self.assertTrue(session.transcript_text)
        self.assertEqual(session.state, "STOPPED")


if __name__ == "__main__":
    unittest.main()
