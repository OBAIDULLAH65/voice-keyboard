"""Tests for features/numbers.py — number words -> digits, bn + en.

Run:  ./venv/bin/python -m unittest features.test_numbers -v
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.numbers import words_to_digits  # noqa: E402


class TestEnglish(unittest.TestCase):
    def assert_conv(self, src, want):
        self.assertEqual(words_to_digits(src), want, f"input: {src!r}")

    def test_zero_to_nineteen(self):
        self.assert_conv("zero", "0")
        self.assert_conv("five", "5")
        self.assert_conv("nineteen", "19")

    def test_tens(self):
        self.assert_conv("twenty", "20")
        self.assert_conv("ninety nine", "99")

    def test_hyphenated(self):
        self.assert_conv("forty-five", "45")
        self.assert_conv("forty-five dollars", "45 dollars")
        self.assert_conv("twenty-one items", "21 items")

    def test_hundreds(self):
        self.assert_conv("one hundred", "100")
        self.assert_conv("one hundred point five", "100.5")
        self.assert_conv("a hundred dollars", "100 dollars")

    def test_thousands(self):
        self.assert_conv("two thousand and three", "2003")
        self.assert_conv("one thousand two hundred fifty", "1250")

    def test_millions(self):
        self.assert_conv("three million", "3000000")

    def test_decimals(self):
        self.assert_conv("point five", "0.5")
        self.assert_conv("three point one four", "3.14")
        self.assert_conv("zero point seven five", "0.75")

    def test_currency_kept(self):
        self.assert_conv("forty-five dollars", "45 dollars")
        self.assert_conv("one hundred dollars", "100 dollars")

    def test_digits_untouched(self):
        self.assert_conv("$45.77 stays", "$45.77 stays")
        self.assert_conv("price is $45.77", "price is $45.77")
        self.assert_conv("45 dollars", "45 dollars")

    def test_in_sentence(self):
        self.assert_conv("I bought twenty apples", "I bought 20 apples")
        self.assert_conv("one hundred point five kilograms",
                         "100.5 kilograms")

    def test_negative(self):
        self.assert_conv("minus five degrees", "-5 degrees")

    def test_digits_then_scale(self):
        self.assert_conv("45 thousand people", "45000 people")

    def test_punctuation_kept(self):
        self.assert_conv("twenty apples, five oranges.",
                         "20 apples, 5 oranges.")
        self.assert_conv("Is it five?", "Is it 5?")

    def test_no_number_unchanged(self):
        self.assert_conv("hello world", "hello world")
        self.assert_conv("", "")


class TestBengali(unittest.TestCase):
    def assert_conv(self, src, want):
        self.assertEqual(words_to_digits(src), want, f"input: {src!r}")

    def test_zero_to_nineteen(self):
        self.assert_conv("শূন্য", "0")
        self.assert_conv("পাঁচ", "5")
        self.assert_conv("উনিশ", "19")

    def test_tens(self):
        self.assert_conv("বিশ", "20")
        self.assert_conv("নিরানব্বই", "99")

    def test_spec_example(self):
        self.assert_conv("পয়তাল্লিশ", "45")
        self.assert_conv("একশো", "100")

    def test_hundreds(self):
        self.assert_conv("একশো পঁচিশ", "125")
        self.assert_conv("দুইশো পঞ্চাশ", "250")

    def test_thousands(self):
        self.assert_conv("এক হাজার দুইশো পঞ্চাশ", "1250")
        self.assert_conv("দুই হাজার", "2000")

    def test_lakh(self):
        self.assert_conv("এক লাখ", "100000")
        self.assert_conv("দুই লাখ পঞ্চাশ হাজার", "250000")

    def test_decimals(self):
        self.assert_conv("শূন্য দশমিক পাঁচ", "0.5")
        self.assert_conv("একশো দশমিক পাঁচ", "100.5")
        self.assert_conv("তিন পয়েন্ট এক চার", "3.14")

    def test_counters_stripped(self):
        self.assert_conv("তিনটা", "3")
        self.assert_conv("তিনটা বই", "3 বই")
        self.assert_conv("দুটি কলম", "2 কলম")
        self.assert_conv("পাঁচজন মানুষ", "5 মানুষ")

    def test_currency_kept(self):
        self.assert_conv("পয়তাল্লিশ ডলার", "45 ডলার")
        self.assert_conv("একশো ডলার", "100 ডলার")

    def test_bengali_digits_normalised(self):
        self.assert_conv("৪৫", "45")
        self.assert_conv("৪৫.৫ টাকা", "45.5 টাকা")
        self.assert_conv("দাম ৪৫ ডলার", "দাম 45 ডলার")

    def test_in_sentence(self):
        self.assert_conv("আমি পয়তাল্লিশ টাকা দিলাম",
                         "আমি 45 টাকা দিলাম")
        self.assert_conv("একশো পঁচিশ টাকা দাম", "125 টাকা দাম")

    def test_mixed_code_switch(self):
        self.assert_conv("one hundred পঁচিশ", "125")

    def test_no_number_unchanged(self):
        self.assert_conv("আমি ভালো আছি", "আমি ভালো আছি")
        self.assert_conv("", "")


if __name__ == "__main__":
    unittest.main()
