"""Tests for capture.quiet_mode (feature #3) — stdlib unittest only.

Run:  python3 -m unittest discover -s capture -p "test_*.py" -v
(from ~/workspace/goals/goal/app/)
"""
import math
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from capture import read_wav_pcm
from capture.quiet_mode import (QuietModeConfig, amplify_quiet_audio,
                                apply_quiet_mode, measure_rms_dbfs)

SAMPLE_WAV = Path(__file__).resolve().parent.parent / "engine" / "english-sample-16k.wav"


def scale_pcm(pcm: bytes, factor: float) -> bytes:
    n = len(pcm) // 2
    samples = struct.unpack(f"<{n}h", pcm[:2 * n])
    return struct.pack(f"<{n}h", *(max(-32767, min(32767, int(round(s * factor))))
                                   for s in samples))


def peak_dbfs(pcm: bytes) -> float:
    n = len(pcm) // 2
    samples = struct.unpack(f"<{n}h", pcm[:2 * n])
    peak = max((abs(s) for s in samples), default=0)
    return float("-inf") if peak <= 0 else 20.0 * math.log10(peak / 32768.0)


class TestQuietMode(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pcm = read_wav_pcm(SAMPLE_WAV)
        assert len(cls.pcm) > 0

    def test_defaults(self):
        cfg = QuietModeConfig()
        self.assertEqual(cfg.gain_db, 18.0)
        self.assertEqual(cfg.vad_threshold_dbfs, -50.0)
        self.assertFalse(cfg.noise_suppression)

    def test_whisper_restored_within_3db(self):
        """Real speech attenuated to -30 dBFS, +18 dB gain -> ~-12 dBFS."""
        orig_db = measure_rms_dbfs(self.pcm)
        factor = 10.0 ** ((-30.0 - orig_db) / 20.0)
        whisper = scale_pcm(self.pcm, factor)
        self.assertAlmostEqual(measure_rms_dbfs(whisper), -30.0, delta=0.5)
        restored = amplify_quiet_audio(whisper, 18.0)
        restored_db = measure_rms_dbfs(restored)
        self.assertAlmostEqual(restored_db, -12.0, delta=3.0)
        # Peak never reaches 0 dBFS (tanh limiter, no hard clip).
        self.assertLess(peak_dbfs(restored), 0.0)

    def test_silence_stays_silence(self):
        """No noise pumping: pure silence after +18 dB is still silence."""
        silence = bytes(16000 * 2)  # 1 s of digital silence
        out = amplify_quiet_audio(silence, 18.0)
        self.assertEqual(out, silence)
        self.assertLess(measure_rms_dbfs(out), -50.0)

    def test_loud_input_never_hard_clips(self):
        """Full-scale input + 30 dB gain: peak stays inside int16."""
        n = 16000
        loud = struct.pack(f"<{n}h", *(int(32000 * math.sin(2 * math.pi * 440 * i / 16000))
                                         for i in range(n)))
        out = amplify_quiet_audio(loud, 30.0)
        samples = struct.unpack(f"<{n}h", out)
        self.assertLessEqual(max(abs(s) for s in samples), 32767)
        self.assertLess(peak_dbfs(out), 0.0)
        # The limiter compresses smoothly, not square-wave: at a
        # moderate +6 dB overdrive the output still has hundreds of
        # distinct values (a hard clipper would give ~2). (+30 dB on a
        # full-scale sine saturates most of the cycle by design — that
        # is the limiter doing its job, so it is not asserted here.)
        out6 = amplify_quiet_audio(loud, 6.0)
        s6 = struct.unpack(f"<{n}h", out6)
        self.assertGreater(len(set(s6)), 100)
        self.assertLess(peak_dbfs(out6), 0.0)

    def test_gain_zero_is_identity(self):
        # The soft limiter is near-identity in range: samples below
        # -6 dBFS (|x| < 0.5) pass within 2 LSB; only near-full-scale
        # samples are compressed, and by < 10%.
        out = amplify_quiet_audio(self.pcm, 0.0)
        a = struct.unpack(f"<{len(self.pcm) // 2}h", self.pcm)
        b = struct.unpack(f"<{len(out) // 2}h", out)
        for x, y in zip(a, b):
            if abs(x) < 16384:
                self.assertLessEqual(abs(x - y), 2)
            else:
                self.assertLessEqual(abs(x - y), max(2, abs(x) * 0.10))

    def test_apply_quiet_mode_gate(self):
        """Suppression on: a sub-threshold frame is attenuated, not deleted."""
        cfg = QuietModeConfig(gain_db=0.0, noise_suppression=True)
        # A mid-file slice with real speech content, scaled to ~-60 dBFS.
        frame = self.pcm[32000:32960]
        self.assertGreater(measure_rms_dbfs(frame), -40.0)
        quiet_frame = scale_pcm(frame, 0.001)
        self.assertLess(measure_rms_dbfs(quiet_frame), -50.0)
        out = apply_quiet_mode(quiet_frame, cfg)
        self.assertEqual(len(out), len(quiet_frame))
        self.assertLess(measure_rms_dbfs(out), measure_rms_dbfs(quiet_frame))

    def test_measure_silence_is_minus_inf(self):
        self.assertEqual(measure_rms_dbfs(b""), float("-inf"))
        self.assertEqual(measure_rms_dbfs(bytes(960)), float("-inf"))


if __name__ == "__main__":
    unittest.main()
