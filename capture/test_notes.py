"""Tests for capture.notes (feature #9) — stdlib unittest only.

Run:  python3 -m unittest discover -s capture -p "test_*.py" -v
(from ~/workspace/goals/goal/app/)

FileAudioSource over the real english sample wav + a stub transcribe
callable. No mic, no model, no Windows loopback.
"""
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from capture import FileAudioSource, write_pcm_wav
from capture.notes import MeetingNotes, summarize, split_sentences

SAMPLE_WAV = Path(__file__).resolve().parent.parent / "engine" / "english-sample-16k.wav"

CANNED = (
    "The supplier will deliver the new headphones on Friday. "
    "The price for the headphones is forty five dollars. "
    "We agreed the headphones need a warranty of one year. "
    "Lunch is at noon tomorrow."
)


class TestSummarize(unittest.TestCase):
    def test_top_sentences_by_keyword_frequency(self):
        out = summarize(CANNED, max_sentences=2)
        self.assertEqual(len(out), 2)
        # "headphones" repeats 3x: all three headphones sentences win.
        self.assertTrue(all("headphones" in s for s in out))
        self.assertNotIn("Lunch is at noon tomorrow.", out)

    def test_original_order_preserved(self):
        out = summarize(CANNED, max_sentences=3)
        self.assertEqual(out, [s for s in split_sentences(CANNED)
                               if "headphones" in s])

    def test_empty_transcript(self):
        self.assertEqual(summarize("", 5), [])
        self.assertEqual(summarize("   ", 5), [])

    def test_fewer_sentences_than_requested(self):
        self.assertEqual(summarize("One sentence only.", 5),
                         ["One sentence only."])


class TestMeetingNotes(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.notes_dir = Path(self._tmp.name) / "notes"

    def tearDown(self):
        self._tmp.cleanup()

    def test_run_writes_dated_md_with_transcript_and_summary(self):
        notes = MeetingNotes(self.notes_dir, summary_sentences=2)
        calls = []

        def stub(wav_path: str) -> str:
            calls.append(wav_path)
            return CANNED

        result = notes.run(FileAudioSource(SAMPLE_WAV), stub,
                           source_label="Supplier call",
                           when=datetime(2026, 11, 28, 10, 30, 0))
        self.assertEqual(len(calls), 1)
        self.assertTrue(result.notes_path.is_file())
        self.assertEqual(result.notes_path.name, "notes-2026-11-28_103000.md")
        self.assertEqual(result.transcript, CANNED)
        self.assertEqual(len(result.summary), 2)
        self.assertGreater(result.duration_s, 0)
        text = result.notes_path.read_text(encoding="utf-8")
        self.assertIn("Supplier call", text)          # source
        self.assertIn("2026-11-28 10:30", text)      # date
        self.assertIn("Duration:", text)              # duration
        self.assertIn("## Summary", text)
        self.assertIn("## Transcript", text)
        self.assertIn(CANNED, text)                  # full transcript
        for line in result.summary:
            self.assertIn(line, text)                # summary lines
        # The wav is kept next to the notes file by default.
        self.assertIsNotNone(result.wav_path)
        self.assertTrue(result.wav_path.is_file())

    def test_empty_recording_still_writes_notes_file(self):
        empty_wav = Path(self._tmp.name) / "empty.wav"
        write_pcm_wav(empty_wav, b"")
        notes = MeetingNotes(self.notes_dir)
        result = notes.run(FileAudioSource(empty_wav), lambda p: "SHOULD NOT RUN",
                           source_label="Test", when=datetime(2026, 11, 28, 9, 0, 0))
        self.assertEqual(result.transcript, "")
        self.assertEqual(result.summary, [])
        text = result.notes_path.read_text(encoding="utf-8")
        self.assertIn("_No transcript._", text)
        self.assertIn("Test", text)


if __name__ == "__main__":
    unittest.main()
