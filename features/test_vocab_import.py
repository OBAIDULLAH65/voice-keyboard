"""Tests for features/vocab_import.py — stdlib unittest, system python3.

The prices.json test uses the REAL live catalog fixture downloaded
from shopmartify.com (features/fixtures/prices.json, 49 products) —
no faked product names.
"""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.dictionary import Dictionary
from features.vocab_import import (extract_candidates,
                                   import_from_csv, import_from_json,
                                   import_from_prices_json,
                                   import_from_text)

APP_DIR = Path(__file__).resolve().parent.parent
FIXTURE = APP_DIR / "features" / "fixtures" / "prices.json"


class VocabImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Dictionary(Path(self.tmp.name) / "dictionary.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_from_prices_json_real_catalog(self):
        self.assertTrue(FIXTURE.exists(), "real prices.json fixture missing")
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(len(data["products"]), 49,
                         "live catalog should have 49 products")
        summary = import_from_prices_json(FIXTURE, self.d)
        self.assertGreater(summary["added"], 50)
        self.assertEqual(summary["added"] + summary["already_known"]
                         + summary["skipped"], summary["total"])
        # The real brand names must land in the dictionary.
        for name in ("SoundPEATS", "TIMEMORE", "HAYLOU", "70mai",
                     "ShopMartify", "KOSPET", "MHW-3BOMBER", "Fosi",
                     "BOOSTER", "Xtep", "AZDOME"):
            self.assertIn(name, self.d, "missing brand: %s" % name)
        # Multi-word product names kept whole, not just tokens.
        for phrase in ("HAYLOU Watch 4S", "TIMEMORE Chestnut S3",
                       "70mai Dash Cam", "SoundPEATS Air5 Pro"):
            self.assertIn(phrase, self.d, "missing phrase: %s" % phrase)
        # Hotwords string carries the brands (feeds faster-whisper).
        hot = self.d.hotwords_string()
        self.assertIn("SoundPEATS", hot)
        self.assertIn("TIMEMORE", hot)
        # Re-import is a no-op: everything already known.
        again = import_from_prices_json(FIXTURE, self.d)
        self.assertEqual(again["added"], 0)
        self.assertGreater(again["already_known"], 50)
        # Canonical casing: the mixed-case brand styling wins over
        # all-caps title shouting ("SoundPEATS", not "SOUNDPEATS").
        self.assertEqual(self.d.lookup("soundpeats")["word"], "SoundPEATS")
        self.assertEqual(self.d.apply_hotwords("soundpeats earbuds"),
                         "SoundPEATS earbuds")
        # Measurements / specs are NOT vocabulary.
        for junk in ("1.43", "1080P", "2000km", "10000RPM", "220V",
                     "0.015mm/Click", "2.0 Channel Bluetooth"):
            self.assertNotIn(junk, self.d, "junk kept: %s" % junk)

    def test_import_from_csv(self):
        path = Path(self.tmp.name) / "products.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["name", "price"])
            w.writerow(["SoundPEATS Air6 HS", "33.42"])
            w.writerow(["TIMEMORE Chestnut C2", "45.00"])
            w.writerow(["HAYLOU S35 ANC", "25.40"])
        summary = import_from_csv(path, column="name", dictionary=self.d)
        self.assertEqual(summary["added"], summary["total"] - summary["skipped"])
        for name in ("SoundPEATS", "TIMEMORE", "HAYLOU",
                     "SoundPEATS Air6 HS", "TIMEMORE Chestnut C2"):
            self.assertIn(name, self.d)

    def test_import_from_text(self):
        path = Path(self.tmp.name) / "names.txt"
        path.write_text("SoundPEATS Air5 Pro\nTIMEMORE S3\n70mai A810\n",
                        encoding="utf-8")
        summary = import_from_text(path, self.d)
        self.assertGreater(summary["added"], 0)
        for name in ("SoundPEATS", "TIMEMORE", "70mai", "A810"):
            self.assertIn(name, self.d)

    def test_import_from_json(self):
        path = Path(self.tmp.name) / "data.json"
        path.write_text(json.dumps(
            {"brands": ["SoundPEATS", "HAYLOU"],
             "note": "TIMEMORE grinder is great"}), encoding="utf-8")
        summary = import_from_json(path, self.d)
        self.assertGreater(summary["added"], 0)
        for name in ("SoundPEATS", "HAYLOU", "TIMEMORE"):
            self.assertIn(name, self.d)

    def test_extract_candidates_skips_numbers(self):
        cands, skipped = extract_candidates("Watch 4S 1.43 inch 120+ modes 5")
        self.assertIn("inch", cands)
        self.assertIn("4S", cands)  # model code, kept
        self.assertNotIn("1.43", cands)
        self.assertNotIn("120+", cands)
        self.assertNotIn("5", cands)
        self.assertGreater(skipped, 0)


if __name__ == "__main__":
    unittest.main()
