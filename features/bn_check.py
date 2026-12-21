"""Bolun spell check — Bengali + English (Grammarly-style, offline).

Owner request 2026-12-21: like Grammarly's check option, but for
Bengali AND English, inside Bolun. Grammarly/LanguageTool do not
support Bengali, so v1 is an offline Hunspell wordlist check for both
languages (bn_BD + en_US, LibreOffice dictionaries, GPL) plus a
small grammar rule set (repeated word, punctuation spacing).

Honest label in the UI: "বানান পরীক্ষা" (spell check) — not a full
grammar promise. No network, no LLM, stdlib only.

UX contract (normal editable text rule): this module only REPORTS
issues with char offsets and suggestions. Nothing is auto-fixed;
the UI replaces a word only when the user accepts a suggestion.

Dictionary files ship in features/data/ (bundled by packaging) and
are also looked up in <exe-dir>/models/ like the ASR models.
Personal words (features/dictionary.py learned words) count as
known, so names/brands are not flagged.
"""
from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

BN_WORD_RE = re.compile(r"[\u0980-\u09FF]+")
EN_WORD_RE = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
TOKEN_RE = re.compile(r"[\u0980-\u09FF]+|[A-Za-z]+(?:'[A-Za-z]+)?")

# Bengali inflection suffixes stripped before lookup, so common
# বিভক্তি forms (বইটা, স্কুলে, মানুষের) are not false positives
# even though the Hunspell .aff rules are not parsed in v1.
BN_SUFFIXES = (
    "গুলোকে", "গুলোর", "গুলো", "দেরকে", "দের", "টাকে", "টার", "টা",
    "টিকে", "টির", "টি", "খানা", "খানি", "ভাবে", "থেকে", "জন্য",
    "সাথে", "দিয়ে", "করে", "হয়ে", "দেরও", "গুলোও", "কেও", "কেই",
    "কে", "এর", "র", "এ", "তে", "য়", "ও", "ই", "তো",
    # dependent vowel signs + verb endings (স্কুলে, এসেছি, যাবো)
    "েছিলাম", "েছিলেন", "েছিল", "েছি", "েছে", "েছেন", "ছিলাম",
    "ছিলেন", "ছিল", "ছি", "ছে", "ছেন", "বো", "বে", "বেন", "লাম",
    "লেন", "তাম", "তেন", "ের", "ে", "ির", "িতে", "ুন", "ো",
)
# Very common words the raw .dic wordlist misses (affix-generated
# forms in real Hunspell); never flag these.
BN_COMMON = {
    "আমি", "তুমি", "আপনি", "সে", "তারা", "আমরা", "এটা", "ওটা",
    "এই", "ওই", "কী", "কি", "না", "হ্যাঁ", "আছে", "নেই", "হবে",
    "করবো", "করবে", "যাবো", "যাবে", "আসবো", "বলুন", "ধন্যবাদ",
}
EN_COMMON = {
    "is", "am", "are", "was", "were", "be", "been", "being", "i",
    "you", "he", "she", "it", "we", "they", "a", "an", "the",
    "and", "or", "but", "if", "of", "at", "by", "for", "with",
    "to", "in", "on", "not", "no", "yes", "ok", "please", "thanks",
}
# English suffixes handled the same way (stem must be a known word).
EN_SUFFIXES = (
    "'s", "ingly", "edly", "ing", "edly", "ed", "ies", "es", "s",
    "ly", "er", "est", "ness", "ment", "ity", "ful", "less",
)


@dataclass
class Issue:
    start: int
    end: int
    word: str
    kind: str            # spelling | repeated | punct-space | punct-nospace
    lang: str = "bn"     # bn | en
    suggestions: list[str] = field(default_factory=list)


def load_dic(path: str | Path) -> set[str]:
    """Load a Hunspell .dic wordlist (flags after '/' dropped)."""
    words: set[str] = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            w = line.strip().split("/")[0].strip().lstrip("*")
            if i == 0 and w.isdigit():
                continue
            if w:
                words.add(w)
    return words


def _edits1(word: str, alphabet: str) -> set[str]:
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = [a + b[1:] for a, b in splits if b]
    transposes = [a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1]
    replaces = [a + c + b[1:] for a, b in splits if b for c in alphabet]
    inserts = [a + c + b for a, b in splits for c in alphabet]
    return set(deletes + transposes + replaces + inserts)


class SpellChecker:
    """One language: wordlist + personal words + suffix tolerance."""

    def __init__(self, words: set[str], lang: str = "bn",
                 personal: set[str] | None = None):
        self.words = words
        self.lang = lang
        self.personal = {w.lower() for w in (personal or set())}
        sample = list(words)[:8000]
        self.alphabet = "".join(sorted({c for w in sample for c in w
                                        if c.isalpha()}))

    def _suffixes(self) -> tuple[str, ...]:
        return BN_SUFFIXES if self.lang == "bn" else EN_SUFFIXES

    def known(self, w: str) -> bool:
        if not w:
            return True
        if w in BN_COMMON or w.lower() in EN_COMMON:
            return True
        cands = [w, w.lower(), w.capitalize()] if self.lang == "en" else [w]
        for c in cands:
            if c in self.words or c.lower() in self.personal:
                return True
        low = w.lower()
        for suf in self._suffixes():
            if low.endswith(suf) and len(low) > len(suf) + 1:
                stem = low[: -len(suf)]
                stems = [stem, stem + "e"] if self.lang == "en" else [stem]
                if self.lang == "en" and suf == "ies":
                    stems.append(stem + "y")
                if any(s in self.words or s in self.personal
                       for s in stems):
                    return True
        return False

    def suggest(self, w: str, limit: int = 5) -> list[str]:
        low = w.lower() if self.lang == "en" else w
        cands = [c for c in _edits1(low, self.alphabet)
                 if c in self.words]
        if not cands and len(low) <= 12:
            seen: set[str] = set()
            for e in _edits1(low, self.alphabet):
                for c in _edits1(e, self.alphabet):
                    if c in self.words:
                        seen.add(c)
            cands = list(seen)
        # Shorter edit distance first (length closeness), then alpha.
        cands.sort(key=lambda c: (abs(len(c) - len(low)), c))
        out = cands[:limit]
        if self.lang == "en" and w[:1].isupper():
            out = [c.capitalize() for c in out]
        return out


class BnEnChecker:
    """Bengali + English check over one text (mixed text is fine)."""

    def __init__(self, bn_words: set[str] | None = None,
                 en_words: set[str] | None = None,
                 personal: set[str] | None = None):
        self.bn = SpellChecker(bn_words or set(), "bn", personal)
        self.en = SpellChecker(en_words or set(), "en", personal)

    def check(self, text: str) -> list[Issue]:
        issues: list[Issue] = []
        prev: tuple[str, int] | None = None
        for m in TOKEN_RE.finditer(text):
            w = m.group()
            lang = "bn" if BN_WORD_RE.fullmatch(w) else "en"
            checker = self.bn if lang == "bn" else self.en
            if prev and prev[0].lower() == w.lower() and len(w) > 1:
                issues.append(Issue(prev[1], m.end(), w, "repeated",
                                    lang, [w]))
            elif checker.words and not checker.known(w):
                issues.append(Issue(m.start(), m.end(), w, "spelling",
                                    lang, checker.suggest(w)))
            prev = (w, m.start())
        for m in re.finditer(r"\s+([।,;:?!])", text):
            issues.append(Issue(m.start(), m.end(), m.group(),
                                "punct-space", "bn", [m.group(1)]))
        for m in re.finditer(r"([।,])(?=[\u0980-\u09FFA-Za-z])", text):
            issues.append(Issue(m.start(), m.end(), m.group(),
                                "punct-nospace", "bn", [m.group(1) + " "]))
        return sorted(issues, key=lambda i: i.start)


def apply_fix(text: str, issue: Issue, choice: str) -> str:
    return text[:issue.start] + choice + text[issue.end:]


def _candidate_dirs() -> list[Path]:
    dirs: list[Path] = []
    exe_dir = Path(sys.executable).resolve().parent
    dirs += [exe_dir / "models", exe_dir / "features" / "data",
             exe_dir / "_internal" / "features" / "data"]
    here = Path(__file__).resolve().parent
    dirs += [here / "data", here.parent / "models"]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        dirs.append(Path(meipass) / "features" / "data")
    env = os.environ.get("VOICE_KEYBOARD_MODELS_DIR")
    if env:
        dirs.insert(0, Path(env))
    return dirs


def find_dic(name: str) -> Path | None:
    for d in _candidate_dirs():
        p = d / name
        if p.is_file():
            return p
    return None


_checker_cache: BnEnChecker | None = None


def get_checker(personal: set[str] | None = None) -> BnEnChecker:
    """Lazily load bn_BD.dic + en_US.dic once; missing file = that
    language simply reports no spelling issues (never a crash)."""
    global _checker_cache
    if _checker_cache is None:
        bn_path, en_path = find_dic("bn_BD.dic"), find_dic("en_US.dic")
        _checker_cache = BnEnChecker(
            load_dic(bn_path) if bn_path else set(),
            load_dic(en_path) if en_path else set(),
            personal)
    elif personal:
        _checker_cache.bn.personal |= {w.lower() for w in personal}
        _checker_cache.en.personal |= {w.lower() for w in personal}
    return _checker_cache
