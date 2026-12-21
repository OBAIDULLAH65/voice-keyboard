"""Tests for features/bn_check.py (Bengali + English spell check).

Run: python3 -m pytest features/test_bn_check.py
  or python3 features/test_bn_check.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.bn_check import BnEnChecker, apply_fix, get_checker  # noqa: E402


def _checker():
    return BnEnChecker(
        bn_words={"আমি", "বাংলাদেশ", "থেকে", "বই", "স্কুল", "ভালো"},
        en_words={"receive", "message", "tomorrow", "good", "thank"},
        personal={"ShopMartify"})


def test_bengali_spelling_suggestion():
    issues = _checker().check("আমি বাংলাদেস থেকে")
    assert [(i.word, i.lang) for i in issues] == [("বাংলাদেস", "bn")]
    assert "বাংলাদেশ" in issues[0].suggestions


def test_bengali_suffix_not_flagged():
    assert _checker().check("বইটা স্কুলে") == []


def test_english_spelling_suggestion():
    issues = _checker().check("recieve mesage tomorow")
    assert [i.word for i in issues] == ["recieve", "mesage", "tomorow"]
    assert all(i.lang == "en" for i in issues)
    assert "receive" in issues[0].suggestions
    assert "message" in issues[1].suggestions
    assert "tomorrow" in issues[2].suggestions


def test_personal_and_common_not_flagged():
    assert _checker().check("ShopMartify is good") == []


def test_repeated_and_punct():
    kinds = [i.kind for i in _checker().check("আমি আমি ভালো ।")]
    assert "repeated" in kinds and "punct-space" in kinds


def test_apply_fix_accept_only():
    text = "আমি বাংলাদেস"
    issue = _checker().check(text)[0]
    assert apply_fix(text, issue, "বাংলাদেশ") == "আমি বাংলাদেশ"


def test_bundled_dictionaries_load():
    checker = get_checker({"ShopMartify"})
    assert len(checker.bn.words) > 50000
    assert len(checker.en.words) > 30000
    assert checker.check("আমি ভালো আছি। Thank you") == []


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("ALL PASS")
