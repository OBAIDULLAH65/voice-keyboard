"""Wave 4 engine-hotwords tests (coordinator-owned).

Split from test_wave4.py because it imports main (PySide6) while the
engine tests need faster-whisper — the two live in different venvs:
  - this file: ~/whisper-venv/bin/python (faster-whisper, no PySide6)
  - test_wave4.py: ./venv/bin/python (PySide6, no faster-whisper)

Run from app/:
    ~/whisper-venv/bin/python -m unittest test_wave4_engine
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

if importlib.util.find_spec("faster_whisper") is None:
    raise unittest.SkipTest("faster-whisper not in this venv")


def _temp_json(data: dict) -> str:
    fd, path = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


class EngineHotwordsTest(unittest.TestCase):
    def test_engine_stores_hotwords(self):
        from engine import Engine
        eng = Engine(model_path=str(APP_DIR / "engine" / "ct2-model"),
                     hotwords="ShopMartify, TIMEMORE")
        self.assertEqual(eng.hotwords, "ShopMartify, TIMEMORE")

    def test_factory_attaches_dictionary_hotwords(self):
        from engine import Engine
        from engine.factory import _apply_dictionary_hotwords
        from features.dictionary import Dictionary
        from ui.config import Config
        path = _temp_json({})
        try:
            d = Dictionary(path)
            d.add("ShopMartify", source="test")
            d.add("TIMEMORE", source="test")
            eng = Engine(model_path=str(APP_DIR / "engine" / "ct2-model"))
            self.assertIsNone(eng.hotwords)
            cfg = Config(data={"dictionary_enabled": True,
                               "dictionary_hotwords": True,
                               "dictionary_path": path})
            _apply_dictionary_hotwords(cfg, eng)
            self.assertIn("ShopMartify", eng.hotwords)
            self.assertIn("TIMEMORE", eng.hotwords)
        finally:
            os.remove(path)


if __name__ == "__main__":
    unittest.main()
