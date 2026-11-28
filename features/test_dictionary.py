"""Tests for features/dictionary.py — stdlib unittest, system python3."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.dictionary import Dictionary


class DictionaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "dictionary.json"
        self.d = Dictionary(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_lookup_remove_and_persistence(self):
        self.assertTrue(self.d.add("SoundPEATS", source="manual"))
        self.assertFalse(self.d.add("SoundPEATS"))  # already known
        entry = self.d.lookup("soundpeats")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["word"], "SoundPEATS")
        self.assertEqual(entry["count"], 2)
        # Persisted: a fresh instance on the same file sees it.
        d2 = Dictionary(self.path)
        self.assertEqual(d2.lookup("SOUNDPEATS")["word"], "SoundPEATS")
        self.assertTrue(self.d.remove("soundpeats"))
        self.assertFalse(self.d.remove("soundpeats"))
        self.assertIsNone(self.d.lookup("SoundPEATS"))
        self.assertEqual(json.loads(self.path.read_text())["words"], [])

    def test_all_words_and_hotwords_string(self):
        self.d.add("TIMEMORE")
        self.d.add("HAYLOU")
        self.d.add("70mai")
        words = [e["word"] for e in self.d.all_words()]
        self.assertEqual(words, ["70mai", "HAYLOU", "TIMEMORE"])
        self.assertEqual(self.d.hotwords_string(), "70mai, HAYLOU, TIMEMORE")

    def test_apply_hotwords_fixes_shopmartify(self):
        # The real failure from video reports: "ShopMartify" misheard.
        self.assertEqual(
            self.d.apply_hotwords("সব মার্টিফাই নিয়ে ভিডিও"),
            "ShopMartify নিয়ে ভিডিও")
        self.assertEqual(
            self.d.apply_hotwords("welcome to show go modify"),
            "welcome to ShopMartify")
        self.assertEqual(
            self.d.apply_hotwords("shop martify is great"),
            "ShopMartify is great")

    def test_apply_hotwords_fixes_brand_casing(self):
        self.d.add("SoundPEATS")
        self.d.add("TIMEMORE")
        self.d.add("70mai")
        self.assertEqual(self.d.apply_hotwords("I love soundpeats and timemore"),
                         "I love SoundPEATS and TIMEMORE")
        self.assertEqual(self.d.apply_hotwords("the 70MAI dash cam"),
                         "the 70mai dash cam")
        # Plain words are NOT case-fixed.
        self.d.add("coffee")
        self.assertEqual(self.d.apply_hotwords("hot coffee please"),
                         "hot coffee please")

    def test_learn_from_correction(self):
        self.assertTrue(self.d.learn_from_correction("সব মার্টিফাই", "ShopMartify"))
        self.assertIn("ShopMartify", self.d)
        entry = self.d.lookup("ShopMartify")
        self.assertIn("সব মার্টিফাই", entry["mishearings"])
        self.assertEqual(self.d.apply_hotwords("সব মার্টিফাই"),
                         "ShopMartify")
        # A second, different mishearing of the same word is learned too.
        self.d.learn_from_correction("shop motifi", "ShopMartify")
        self.assertEqual(self.d.apply_hotwords("shop motifi here"),
                         "ShopMartify here")

    def test_empty_and_missing_file(self):
        self.assertEqual(self.d.apply_hotwords(""), "")
        self.assertEqual(self.d.apply_hotwords("plain text"), "plain text")
        self.assertIsNone(self.d.lookup("nope"))
        self.assertFalse(self.d.add("  "))
        # Corrupt file loads as empty, never crashes.
        self.path.write_text("{not json", encoding="utf-8")
        self.assertEqual(len(Dictionary(self.path)), 0)


if __name__ == "__main__":
    unittest.main()
