"""Tests for features/modes.py — custom prompt modes store + rules.

Run:  ./venv/bin/python -m unittest features.test_modes -v
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.modes import (  # noqa: E402
    Mode,
    ModeStore,
    RuleBasedCleanup,
    TinyLLMCleanup,
    apply_prompt_rules,
    get_cleanup_backend,
)


class TestStoreRoundTrip(unittest.TestCase):
    def test_save_load_round_trip(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "modes.json"
            store = ModeStore(path)
            store.add_mode({
                "name": "Email", "prompt": "formal, two sentences",
                "language": "en", "font": "unicode",
                "hotkey": "Ctrl+Shift+2", "app_exe": "outlook.exe",
            })
            store.save()
            self.assertTrue(path.exists())
            reloaded = ModeStore(path)
            mode = reloaded.get_mode("Email")
            self.assertIsNotNone(mode)
            self.assertEqual(mode.prompt, "formal, two sentences")
            self.assertEqual(mode.app_exe, "outlook.exe")
            self.assertEqual(mode.hotkey, "Ctrl+Shift+2")

    def test_corrupt_file_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "modes.json"
            path.write_text("{not json", encoding="utf-8")
            store = ModeStore(path)
            self.assertEqual(len(store.list_modes()), 1)
            self.assertEqual(store.default_mode().name, "ShopMartify")

    def test_missing_file_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as td:
            store = ModeStore(Path(td) / "nope" / "modes.json")
            self.assertEqual(store.default_mode().name, "ShopMartify")

    def test_upsert_replaces_same_name(self):
        with tempfile.TemporaryDirectory() as td:
            store = ModeStore(Path(td) / "modes.json")
            store.add_mode({"name": "Email", "prompt": "first"})
            store.add_mode({"name": "Email", "prompt": "second"})
            self.assertEqual(len([m for m in store.list_modes()
                                  if m.name == "Email"]), 1)
            self.assertEqual(store.get_mode("Email").prompt, "second")

    def test_bad_mode_rejected(self):
        with self.assertRaises(ValueError):
            Mode.from_dict({"prompt": "no name"})
        with self.assertRaises(ValueError):
            Mode.from_dict({})


class TestShopMartifyDefault(unittest.TestCase):
    def setUp(self):
        with tempfile.TemporaryDirectory() as td:
            self.store = ModeStore(Path(td) / "modes.json")

    def test_default_is_shopmartify(self):
        mode = self.store.default_mode()
        self.assertEqual(mode.name, "ShopMartify")
        self.assertIn("prices in dollars", mode.prompt)
        self.assertIn("short sentences", mode.prompt)

    def test_shopmartify_formats_prices(self):
        mode = self.store.default_mode()
        self.assertEqual(
            apply_prompt_rules("it costs 45 dollars", mode),
            "it costs $45.00")
        self.assertEqual(
            apply_prompt_rules("the price is $45.7 now", mode),
            "the price is $45.70 now")
        self.assertEqual(
            apply_prompt_rules("already $45.77 fine", mode),
            "already $45.77 fine")

    def test_shopmartify_caps_sentences(self):
        mode = self.store.default_mode()
        text = "First sentence. Second sentence. Third sentence."
        self.assertEqual(apply_prompt_rules(text, mode),
                         "First sentence. Second sentence.")


class TestModeForApp(unittest.TestCase):
    def test_known_app(self):
        with tempfile.TemporaryDirectory() as td:
            store = ModeStore(Path(td) / "modes.json")
            store.add_mode({"name": "Email", "prompt": "formal",
                            "app_exe": "outlook.exe"})
            self.assertEqual(store.mode_for_app("outlook.exe").name,
                             "Email")
            self.assertEqual(store.mode_for_app("OUTLOOK.EXE").name,
                             "Email")

    def test_unknown_app_falls_back_to_default(self):
        with tempfile.TemporaryDirectory() as td:
            store = ModeStore(Path(td) / "modes.json")
            store.add_mode({"name": "Email", "prompt": "formal",
                            "app_exe": "outlook.exe"})
            self.assertEqual(store.mode_for_app("chrome.exe").name,
                             "ShopMartify")
            self.assertEqual(store.mode_for_app("").name, "ShopMartify")
            self.assertEqual(store.mode_for_app(None).name, "ShopMartify")


class TestPromptRules(unittest.TestCase):
    def test_sentence_cap_from_prompt(self):
        mode = Mode(name="T", prompt="keep it to two sentences")
        text = "One. Two. Three. Four."
        self.assertEqual(apply_prompt_rules(text, mode), "One. Two.")

    def test_numeric_sentence_cap(self):
        mode = Mode(name="T", prompt="max 3 sentences")
        text = "One. Two. Three. Four."
        self.assertEqual(apply_prompt_rules(text, mode),
                         "One. Two. Three.")

    def test_formal_marker(self):
        mode = Mode(name="T", prompt="formal Bengali, no slang")
        self.assertEqual(apply_prompt_rules("hello world", mode),
                         "Hello world.")

    def test_no_rule_prompt_leaves_text_alone(self):
        mode = Mode(name="T", prompt="be creative and fun")
        text = "it costs 45 dollars. hello world"
        self.assertEqual(apply_prompt_rules(text, mode), text)

    def test_empty_text(self):
        self.assertEqual(apply_prompt_rules("", Mode(name="T")), "")


class TestBackends(unittest.TestCase):
    def test_rule_backend(self):
        backend = RuleBasedCleanup()
        self.assertEqual(
            backend.cleanup("it costs 45 dollars",
                            "prices in dollars, short sentences"),
            "it costs $45.00")

    def test_get_cleanup_backend(self):
        self.assertIsInstance(get_cleanup_backend("rules"),
                              RuleBasedCleanup)
        self.assertIsInstance(get_cleanup_backend("tinyllm"),
                              TinyLLMCleanup)
        with self.assertRaises(ValueError):
            get_cleanup_backend("gpt")

    def test_tinyllm_slot_is_honest(self):
        # No LLM is faked: calling it raises, it never invents text.
        with self.assertRaises(NotImplementedError):
            TinyLLMCleanup().cleanup("hello", "formal")


if __name__ == "__main__":
    unittest.main()
