"""Tests for features/spelling.py — stdlib unittest, system python3."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.dictionary import Dictionary
from features.spelling import (BENGALI_TABLE, NATO_TABLE,
                               parse_spelling, spell_and_learn)


class SpellingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Dictionary(Path(self.tmp.name) / "dictionary.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_nato_table_complete(self):
        self.assertEqual(len(NATO_TABLE), 26)
        self.assertEqual(len(set(NATO_TABLE.values())), 26)
        self.assertEqual(NATO_TABLE["s"], "sierra")
        self.assertEqual(NATO_TABLE["m"], "mike")

    def test_bengali_table_covers_letters(self):
        # All consonants + vowels that occur in names, one distinct word each.
        for letter in "কখগঘচছজঝটঠডঢতথদধনপফবভমযরলশষসহ":
            self.assertIn(letter, BENGALI_TABLE, "missing: %s" % letter)
        for letter in "অআইঈউঊঋএঐওঔ":
            self.assertIn(letter, BENGALI_TABLE, "missing vowel: %s" % letter)
        self.assertEqual(len(set(BENGALI_TABLE.values())),
                         len(BENGALI_TABLE), "words must be distinct")
        self.assertEqual(BENGALI_TABLE["ক"], "কলম")
        self.assertEqual(BENGALI_TABLE["ম"], "মাছ")

    def test_parse_spelling_nato_shopmartify(self):
        self.d.add("ShopMartify")
        word = parse_spelling(
            "spell sierra hotel oscar papa mike alpha romeo tango "
            "india foxtrot yankee", self.d)
        self.assertEqual(word, "ShopMartify")  # canonical casing from dict

    def test_parse_spelling_digits(self):
        word = parse_spelling("spell seven zero mike alpha india", self.d)
        self.assertEqual(word, "70mai")
        self.assertEqual(parse_spelling("spell seven ০", self.d), "70")

    def test_parse_spelling_bengali_name(self):
        # কলম spelled with the Bengali table: কলম লতা মাছ = ক ল ম.
        word = parse_spelling("বানান করে কলম লতা মাছ", self.d)
        self.assertEqual(word, "কলম")
        word2 = parse_spelling("বানান মাছ আম মাছ আম", self.d)
        self.assertEqual(word2, "মামা")

    def test_parse_spelling_no_trigger_or_unknown(self):
        self.assertIsNone(parse_spelling("sierra hotel oscar", self.d))
        self.assertIsNone(parse_spelling("hello world", self.d))
        self.assertIsNone(parse_spelling("spell sierra unknownword", self.d))
        self.assertIsNone(parse_spelling("spell", self.d))
        self.assertIsNone(parse_spelling("", self.d))

    def test_spell_and_learn_wires_dictionary(self):
        # Dictionary already knows the canonical casing (e.g. imported
        # from the catalog); spelling returns that casing and learns it.
        self.d.add("ShopMartify", source="import:prices.json")
        word = spell_and_learn(
            "spell sierra hotel oscar papa mike alpha romeo tango "
            "india foxtrot yankee", self.d)
        self.assertEqual(word, "ShopMartify")
        entry = self.d.lookup("ShopMartify")
        self.assertIsNotNone(entry)
        self.assertIn("sierra", entry["spelling"])
        # Learned word now fixes future transcripts via the dictionary.
        self.assertEqual(self.d.apply_hotwords("shopmartify"),
                         "ShopMartify")

    def test_spell_and_learn_new_word(self):
        # A word the dictionary does not know yet is learned fresh,
        # with source "spelling".
        word = spell_and_learn(
            "spell tango india mike echo mike oscar romeo echo", self.d)
        self.assertEqual(word, "timemore")
        entry = self.d.lookup("timemore")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["source"], "spelling")

    def test_spell_and_learn_bengali(self):
        word = spell_and_learn("বানান করে কলম লতা মাছ", self.d)
        self.assertEqual(word, "কলম")
        self.assertIn("কলম", self.d)


if __name__ == "__main__":
    unittest.main()
