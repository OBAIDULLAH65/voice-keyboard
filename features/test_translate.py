"""Tests for features/translate.py with the REAL NLLB model.

Run with the venv-qwen env (transformers 5.24.1, torch 2.15.0+cpu) —
NOT the app .venv (translation loads lazily there; torch lives here).
Run as a MODULE from app/ (not as a script file: features/ holds a
numbers.py from another track that would shadow stdlib `numbers`):
    cd app && venv-qwen/bin/python -m pytest features/test_translate.py -v -s
  (or: venv-qwen/bin/python -m features.test_translate)

Pass criteria are CONTENT words, not exact strings — translation
wording varies run to run and model to model. A test fails only when a
key fact (number, name, or topic word) does not survive translation.
The full outputs are printed and also written to
features/test_translate.log so the numbers are auditable, not claimed.
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from features.translate import Translator, normalize_bn_numbers  # noqa: E402

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "models", "nllb-200-distilled-600M")
LOG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_translate.log")

# The 5 known Bengali test sentences (same set as the ASR acceptance set).
BN_SENTENCES = [
    "আমি আজ সকালে দোকানের জন্য তিনটা নতুন প্রোডাক্ট দেখেছি।",
    "এই হেডফোনের দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ।",
    "ShopMartify-তে এখন ঊনপঞ্চাশটা প্রোডাক্ট আছে।",
    "আগামীকাল সকাল নয়টায় মিটিং আছে, দেরি করো না।",
    "ভিডিওটা ইউটিউবে লাইভ হয়েছে, ফেসবুকেও শেয়ার করতে হবে।",
]

# (sentence, words that must survive — any one of each group, case-insensitive)
BN_EN_CHECKS = [
    (BN_SENTENCES[0], [("three", "3"), ("product",)]),
    (BN_SENTENCES[1], [("45", "forty-five", "forty five"), ("dollar", "$")]),
    (BN_SENTENCES[2], [("ShopMartify",), ("49", "forty-nine", "forty nine")]),
    (BN_SENTENCES[3], [("meeting",)]),
    (BN_SENTENCES[4], [("YouTube", "youtube"), ("Facebook", "facebook")]),
]

EN_SENTENCES = [
    "The meeting is tomorrow at nine in the morning, do not be late.",
    "This headphone costs forty-five dollars and the rating is ninety-six percent.",
]

EN_BN_CHECKS = [
    (EN_SENTENCES[0], [("মিটিং",), ("সকাল",)]),
    (EN_SENTENCES[1], [("ডলার",), ("হেডফোন",)]),
]

_tr: Translator | None = None


def _translator() -> Translator:
    global _tr
    if _tr is None:
        _tr = Translator(MODEL_DIR, MODEL_DIR)
        assert _tr.is_available(), "model dir not available"
    return _tr


def _check(out: str, groups: list[tuple]) -> list[str]:
    """Return the list of missing content groups (empty = pass)."""
    low = out.lower()
    return ["/".join(g) for g in groups
            if not any(w.lower() in low for w in g)]


def _log(text: str) -> None:
    print(text, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(text + "\n")


# -- pytest tests (model loads once, shared across tests) ---------------

def test_bn_en_content_survives():
    tr = _translator()
    for sent, groups in BN_EN_CHECKS:
        out = tr.translate_bn_en(sent)
        _log(f"BN: {sent}\nEN: {out}")
        assert not _check(out, groups), f"lost content in: {out!r}"


def test_en_bn_content_survives():
    tr = _translator()
    for sent, groups in EN_BN_CHECKS:
        out = tr.translate_en_bn(sent)
        _log(f"EN: {sent}\nBN: {out}")
        assert not _check(out, groups), f"lost content in: {out!r}"


def test_edge_cases_pass_through():
    tr = _translator()
    assert tr.translate_bn_en("") == ""
    assert tr.translate_bn_en("...") == "..."


def test_normalize_bn_numbers_no_model():
    # Pure unit test — no model load.
    assert normalize_bn_numbers("দাম পয়তাল্লিশ ডলার, রেটিং ছিয়ানব্বই শতাংশ।") == \
        "দাম 45 ডলার, রেটিং 96 শতাংশ।"
    assert normalize_bn_numbers("তিনটা নতুন প্রোডাক্ট") == "3টা নতুন প্রোডাক্ট"
    assert normalize_bn_numbers("সকাল নয়টায় মিটিং") == "সকাল 9টায় মিটিং"
    assert normalize_bn_numbers("ঊনপঞ্চাশটা প্রোডাক্ট") == "49টা প্রোডাক্ট"
    # "শতাংশ" (percent) must NOT be touched by the "শত" -> 100 rule.
    assert "শতাংশ" in normalize_bn_numbers("রেটিং ছিয়ানব্বই শতাংশ")
    assert normalize_bn_numbers("একশত টাকা") == "100 টাকা"


def main() -> int:
    t0 = time.time()
    _log(f"== translate test {time.strftime('%Y-%m-%d %H:%M')} ==\n"
         f"model: {MODEL_DIR}")
    try:
        test_normalize_bn_numbers_no_model()
        test_bn_en_content_survives()
        test_en_bn_content_survives()
        test_edge_cases_pass_through()
    except AssertionError as exc:
        _log(f"RESULT: FAIL — {exc} ({time.time()-t0:.1f}s)")
        return 1
    _log(f"RESULT: 4 test functions passed "
         f"({len(BN_EN_CHECKS)} bn-en + {len(EN_BN_CHECKS)} en-bn sentences, "
         f"total {time.time()-t0:.1f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
