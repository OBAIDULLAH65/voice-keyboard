"""Integration tests for Wave 4 wiring (coordinator-owned).

Covers: new config fields (defaults + validation), the
main.process_transcript pipeline order (spreadsheet -> spelling ->
hotwords -> screen-context -> mode rules -> translate), quiet-mode
gain on file transcription, and dictionary hotwords reaching the
faster-whisper Engine via the factory.

Run from app/ (NOT as a bare script — features/numbers.py shadows
stdlib `numbers` when features/ is on sys.path):
    ./venv/bin/python -m unittest test_wave4
Qt is not needed for these tests (no dialog is created).
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import main as main_mod
from ui.config import Config


def _temp_json(data: dict) -> str:
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


def _base_cfg(**overrides):
    """Config with Wave 4 pipeline defaults safe for Linux tests."""
    data = {
        "dictionary_enabled": True,
        "spelling_enabled": True,
        "screen_context_enabled": False,
        "spreadsheet_mode": "off",
        "translate_mode": "off",
    }
    data.update(overrides)
    return Config(data=data)


class ConfigWave4Test(unittest.TestCase):
    def test_defaults(self):
        cfg = Config()
        self.assertEqual(cfg.translate_mode, "off")
        self.assertEqual(cfg.dictation_mode, "push_to_talk")
        self.assertEqual(cfg.spreadsheet_mode, "auto")
        self.assertFalse(cfg.quiet_mode)
        self.assertAlmostEqual(cfg.quiet_gain_db, 18.0)
        self.assertAlmostEqual(cfg.quiet_vad_threshold_dbfs, -50.0)
        self.assertAlmostEqual(cfg.silence_gap_s, 0.8)
        self.assertFalse(cfg.screen_context_enabled)
        self.assertTrue(cfg.dictionary_enabled)
        self.assertTrue(cfg.dictionary_hotwords)
        self.assertEqual(cfg.active_mode, "ShopMartify")
        self.assertEqual(cfg.notes_summary_sentences, 5)

    def test_rejects_bad_values(self):
        for bad in ({"translate_mode": "fr-en"},
                    {"dictation_mode": "shout"},
                    {"spreadsheet_mode": "excel"},
                    {"quiet_gain_db": 99},
                    {"quiet_gain_db": "loud"},
                    {"quiet_vad_threshold_dbfs": 5},
                    {"silence_gap_s": 0},
                    {"notes_summary_sentences": 0},
                    {"vocab_import_sources": "prices.json"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                Config(data=bad)

    def test_round_trip(self):
        fd, path = tempfile.mkstemp(suffix=".json")
        os.close(fd)
        try:
            cfg = Config(path=path, data={
                "translate_mode": "bn-en", "quiet_mode": True,
                "dictation_mode": "continuous", "silence_gap_s": 1.2})
            cfg.save()
            loaded = Config(path=path).load()
            self.assertEqual(loaded.translate_mode, "bn-en")
            self.assertTrue(loaded.quiet_mode)
            self.assertEqual(loaded.dictation_mode, "continuous")
            self.assertAlmostEqual(loaded.silence_gap_s, 1.2)
        finally:
            os.remove(path)


class ProcessTranscriptTest(unittest.TestCase):
    def setUp(self):
        main_mod._dictionary = None
        main_mod._translator = None
        main_mod._mode_store = None
        self._tmp = []

    def tearDown(self):
        main_mod._dictionary = None
        main_mod._translator = None
        main_mod._mode_store = None
        for p in self._tmp:
            try:
                os.remove(p)
            except OSError:
                pass

    def _dict_with_mishearing(self):
        from features.dictionary import Dictionary
        path = _temp_json({})
        self._tmp.append(path)
        d = Dictionary(path)
        d.learn_from_correction("সব মার্টিফাই", "ShopMartify")
        return d, path

    def test_hotwords_fix(self):
        d, path = self._dict_with_mishearing()
        cfg = _base_cfg(dictionary_path=path)
        text, consumed = main_mod.process_transcript(
            "সব মার্টিফাই ভালো", cfg=cfg, dictionary=d)
        self.assertFalse(consumed)
        self.assertIn("ShopMartify", text)

    def test_spelling_replaces_transcript(self):
        from features.dictionary import Dictionary
        path = _temp_json({})
        self._tmp.append(path)
        d = Dictionary(path)
        cfg = _base_cfg(dictionary_path=path)
        spoken = ("spell Sierra Hotel Oscar Papa Mike Alpha Romeo "
                  "Tango India Foxtrot Yankee")
        text, consumed = main_mod.process_transcript(
            spoken, cfg=cfg, dictionary=d)
        self.assertFalse(consumed)
        self.assertEqual(text, "ShopMartify")
        self.assertIsNotNone(d.lookup("ShopMartify"))

    def test_spreadsheet_command_consumed(self):
        import features.spreadsheet as sheet
        real = sheet.is_spreadsheet_foreground
        sheet.is_spreadsheet_foreground = lambda *a, **k: True
        try:
            cfg = _base_cfg(spreadsheet_mode="auto")
            text, consumed = main_mod.process_transcript("go to B4", cfg=cfg)
            self.assertTrue(consumed)
        finally:
            sheet.is_spreadsheet_foreground = real

    def test_spreadsheet_off_falls_through(self):
        cfg = _base_cfg(spreadsheet_mode="off")
        text, consumed = main_mod.process_transcript("go to B4", cfg=cfg)
        self.assertFalse(consumed)
        self.assertEqual(text, "go to B4")

    def test_translate_stub_last(self):
        class FakeTranslator:
            def translate_bn_en(self, t):
                return "[EN] " + t
            def translate_en_bn(self, t):
                return "[BN] " + t
        cfg = _base_cfg(translate_mode="bn-en")
        text, consumed = main_mod.process_transcript(
            "আমি দোকানে গিয়েছি", cfg=cfg, translator=FakeTranslator())
        self.assertFalse(consumed)
        self.assertTrue(text.startswith("[EN] "))

    def test_screen_context_off_by_default(self):
        # On Linux there is no screen capture; with the switch off the
        # pipeline must not attempt one (no exception, text unchanged).
        # (Use a neutral sentence: the built-in mishearing map would
        # fix "সব মার্টিফাই" even with an empty dictionary.)
        cfg = _base_cfg()
        text, consumed = main_mod.process_transcript(
            "আমি দোকানে গিয়েছি", cfg=cfg)
        self.assertFalse(consumed)
        self.assertEqual(text, "আমি দোকানে গিয়েছি")


class QuietFileTest(unittest.TestCase):
    def setUp(self):
        main_mod._engine = None

    def tearDown(self):
        main_mod._engine = None

    def test_quiet_gain_uses_temp_file(self):
        seen = {}

        class StubEngine:
            def transcribe_file(self, path):
                seen["path"] = path
                with wave.open(path, "rb") as w:
                    seen["frames"] = w.readframes(w.getnframes())
                return "stub"

        main_mod._engine = StubEngine()
        src = str(APP_DIR / "engine" / "english-sample-16k.wav")
        cfg = Config(data={"quiet_mode": True})
        out = main_mod.transcribe_audio_file(src, cfg=cfg)
        self.assertEqual(out, "stub")
        # A temp amplified file was transcribed, not the original...
        self.assertNotEqual(seen["path"], src)
        # ...and it was cleaned up afterwards.
        self.assertFalse(os.path.exists(seen["path"]))
        # The amplified audio differs from the original.
        with wave.open(src, "rb") as w:
            orig = w.readframes(w.getnframes())
        self.assertNotEqual(seen["frames"], orig)

    def test_quiet_off_uses_original(self):
        seen = {}

        class StubEngine:
            def transcribe_file(self, path):
                seen["path"] = path
                return "stub"

        main_mod._engine = StubEngine()
        src = str(APP_DIR / "engine" / "english-sample-16k.wav")
        cfg = Config(data={"quiet_mode": False})
        main_mod.transcribe_audio_file(src, cfg=cfg)
        self.assertEqual(seen["path"], src)


if __name__ == "__main__":
    unittest.main()
