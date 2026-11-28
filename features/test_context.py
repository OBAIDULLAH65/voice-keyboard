"""Tests for features/context.py — on-screen context extraction + bias.

Run:  ./venv/bin/python -m unittest features.test_context -v
Screen capture itself is Windows-only and is NOT tested here (Linux
must raise NotImplementedError — that is tested). Extraction and
biasing are pure and run anywhere.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.context import (  # noqa: E402
    ScreenContext,
    bias_transcript,
    extract_candidate_words,
    transliterate_bn,
)

# Fixture 1: a fake ShopMartify product page, as seen on screen.
PRODUCT_PAGE = """
TIMEMORE Chestnut S3 Manual Coffee Grinder
Price: $52.50 | Rating: 97.1%
The TIMEMORE S3 is a manual grinder from TIMEMORE. Buy the Chestnut S3
on ShopMartify. Also see SoundPEATS Air5 Pro and the HAYLOU Watch 4S.
"""

# Fixture 2: a fake email thread.
EMAIL_THREAD = """
From: Maria Spanadoris <maria@famadillo.com>
Subject: Re: Dads gifts
Hi Mim, thanks for the SoundPEATS suggestion. The 70mai dash cam looks
good too. Can you send the ShopMartify link for the A810S?
Best, Maria
"""


class TestExtraction(unittest.TestCase):
    def test_product_page(self):
        words = extract_candidate_words(PRODUCT_PAGE)
        for want in ("TIMEMORE", "Chestnut", "S3", "ShopMartify",
                     "SoundPEATS", "Air5", "HAYLOU", "Watch", "4S"):
            self.assertIn(want, words, f"missing {want} in {words}")

    def test_email_thread(self):
        words = extract_candidate_words(EMAIL_THREAD)
        for want in ("Maria", "Spanadoris", "SoundPEATS",
                     "70mai", "ShopMartify", "A810S"):
            self.assertIn(want, words, f"missing {want} in {words}")

    def test_ordinary_words_not_candidates(self):
        words = extract_candidate_words("the quick brown fox jumps over "
                                        "the lazy dog")
        self.assertEqual(words, [])

    def test_sentence_start_words_excluded(self):
        words = extract_candidate_words("The price is good. This is fine.")
        self.assertEqual(words, [])

    def test_dedupe_and_cap(self):
        words = extract_candidate_words("TIMEMORE " * 60 + "ShopMartify")
        self.assertEqual(words, ["TIMEMORE", "ShopMartify"])
        many = " ".join(f"Brand{i}X" for i in range(80))
        self.assertEqual(len(extract_candidate_words(many)), 50)

    def test_empty(self):
        self.assertEqual(extract_candidate_words(""), [])


class TestTransliteration(unittest.TestCase):
    def test_martify(self):
        self.assertEqual(transliterate_bn("মার্টিফাই"), "martifai")

    def test_shob(self):
        # Inherent vowels are kept: সব -> "sobo", not "sob".
        self.assertEqual(transliterate_bn("সব"), "sobo")

    def test_shopmartify_bn(self):
        self.assertEqual(transliterate_bn("শপমার্টিফাই"),
                         "shopomartifai")


class TestBiasing(unittest.TestCase):
    def test_fuzzy_same_script_fix(self):
        words = extract_candidate_words(PRODUCT_PAGE)
        self.assertEqual(
            bias_transcript("the ShopMartifi grinder", words),
            "the ShopMartify grinder")

    def test_bengali_mishearing_fixed(self):
        # The headline case: "সব মার্টিফাই" heard for "ShopMartify".
        words = extract_candidate_words(PRODUCT_PAGE)
        self.assertEqual(
            bias_transcript("সব মার্টিফাই", words), "ShopMartify")

    def test_bengali_mishearing_in_sentence(self):
        words = extract_candidate_words(PRODUCT_PAGE)
        self.assertEqual(
            bias_transcript("আমি সব মার্টিফাই থেকে কিনেছি", words),
            "আমি ShopMartify থেকে কিনেছি")

    def test_brand_mishearing(self):
        words = extract_candidate_words(PRODUCT_PAGE)
        self.assertEqual(
            bias_transcript("টাইমোর গ্রাইন্ডার", words),
            "টাইমোর গ্রাইন্ডার")  # too far from TIMEMORE: left alone

    def test_exact_spelling_unchanged(self):
        words = extract_candidate_words(PRODUCT_PAGE)
        self.assertEqual(
            bias_transcript("ShopMartify is great", words),
            "ShopMartify is great")

    def test_no_candidates_unchanged(self):
        self.assertEqual(bias_transcript("সব মার্টিফাই", []),
                         "সব মার্টিফাই")

    def test_word_boundary_respected(self):
        words = ["ShopMartify"]
        # "ShopMartifyX" is a longer word: must not be rewritten.
        self.assertEqual(bias_transcript("ShopMartifyX", words),
                         "ShopMartifyX")

    def test_email_thread_bias(self):
        words = extract_candidate_words(EMAIL_THREAD)
        self.assertEqual(
            bias_transcript("send the সব মার্টিফাই link", words),
            "send the ShopMartify link")


class TestScreenContext(unittest.TestCase):
    def test_default_off(self):
        self.assertFalse(ScreenContext().enabled)
        self.assertTrue(ScreenContext(enabled=True).enabled)

    def test_disabled_raises(self):
        with self.assertRaises(RuntimeError):
            ScreenContext(enabled=False).get_visible_text()

    def test_linux_raises_not_implemented(self):
        import sys as _sys
        if _sys.platform == "win32":
            self.skipTest("Windows-only check")
        with self.assertRaises(NotImplementedError):
            ScreenContext(enabled=True).get_visible_text()


if __name__ == "__main__":
    unittest.main()
