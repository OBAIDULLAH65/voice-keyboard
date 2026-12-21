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

Affix handling: the Hunspell .aff rules ARE parsed (parse_aff) and
checked in reverse — a candidate word has a known affix stripped
and the reconstructed root must exist in the .dic carrying that
affix flag, with the rule condition matching the root. Expanding
bn_BD forward would produce ~4.4M forms (~25 s), so reverse
checking is what makes বিভক্তি forms (স্কুলগুলো, স্কুলে) pass
without a huge load. A small suffix heuristic remains as a
fallback for forms the .aff flags do not generate (বইটা: বই has
no L flag); strict mode (bn_check_strict) turns that heuristic
off and trusts only dictionary + affix rules.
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
    # হওয়া/যাওয়া/আসা verb forms the .dic lacks as roots
    # (হয়/হয়ে are not in bn_BD.dic at all — measured 2026-12-21).
    "হয়", "হয়ে", "হয়েছে", "হয়েছেন", "হয়েছি", "হচ্ছে", "হচ্ছি",
    "হচ্ছেন", "হলো", "হলেন", "হবো", "হবেন", "গিয়ে", "গিয়েছে",
    "গিয়েছেন", "গিয়েছিলেন", "এসে", "এসেছে", "এসেছেন",
    # Common forms the 2026-12-21 probe flagged:
    "বিশ্ববিদ্যালয়", "পড়েন", "গিয়েছিলাম", "কিনেছি", "খেয়েছি",
    "পড়ছি", "লিখব", "দেখব", "আছো", "করছিলাম",
}
# Rough frequency order: also used to rank suggestions, so a typo
# of a very common word ("teh") suggests that word first ("the"),
# not an alphabetical neighbour ("meh", "tea", ...).
EN_COMMON_ORDER = (
    "the", "be", "to", "of", "and", "a", "in", "that", "it", "was",
    "for", "on", "are", "with", "as", "i", "his", "they", "at",
    "be", "this", "have", "from", "or", "one", "had", "by", "word",
    "but", "not", "what", "all", "were", "we", "when", "your",
    "can", "said", "there", "use", "an", "each", "which", "she",
    "do", "how", "their", "will", "up", "other", "about", "out",
    "many", "then", "them", "these", "so", "some", "her", "would",
    "make", "like", "him", "into", "time", "has", "look", "two",
    "more", "write", "go", "see", "number", "no", "way", "could",
    "people", "my", "than", "first", "water", "been", "call",
    "who", "oil", "its", "now", "find", "long", "down", "day",
    "did", "get", "come", "made", "may", "is", "am", "you", "he",
    "yes", "ok", "please", "thanks",
)
EN_COMMON = set(EN_COMMON_ORDER)
EN_COMMON_RANK = {w: i for i, w in enumerate(EN_COMMON_ORDER)}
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
    return set(load_dic_flags(path))


def load_dic_flags(path: str | Path) -> dict[str, frozenset[str]]:
    """Load a Hunspell .dic as {word: affix flags} (single-char
    flags; morphological fields after whitespace are ignored)."""
    out: dict[str, set[str]] = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f):
            line = line.strip()
            if not line or (i == 0 and line.isdigit()):
                continue
            if "/" in line:
                word, rest = line.split("/", 1)
                flags = (rest.split() or [""])[0]
            else:
                word, flags = line, ""
            word = word.strip().lstrip("*")
            if word:
                out.setdefault(word, set()).update(flags)
    return {w: frozenset(fl) for w, fl in out.items()}


@dataclass
class AffixRule:
    strip: str                 # removed from root ('0' = nothing)
    add: str                   # added to root ('' = nothing)
    add_flags: frozenset[str]  # continuation flags on the derived form
    cond: re.Pattern | None    # condition regex on the root


@dataclass
class AffixRules:
    # flag -> (cross-product allowed, [rules])
    pfx: dict[str, tuple[bool, list[AffixRule]]] = field(default_factory=dict)
    sfx: dict[str, tuple[bool, list[AffixRule]]] = field(default_factory=dict)


def parse_aff(path: str | Path) -> AffixRules:
    """Parse Hunspell .aff PFX/SFX rules (stdlib only).

    Handles the tab/space-mixed bn_BD.aff (some lines carry example
    words after the condition; only the first fields are read) and
    the plain en_US.aff. Malformed lines are skipped, never fatal.
    """
    rules = AffixRules()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) < 4 or parts[0] not in ("PFX", "SFX"):
                continue
            kind, flag = parts[0], parts[1]
            table = rules.pfx if kind == "PFX" else rules.sfx
            if parts[2] in ("Y", "N") and parts[3].rstrip("$").isdigit():
                cross, lst = table.get(flag, (True, []))
                table[flag] = (parts[2] == "Y", lst)
                continue
            strip, add = parts[2], parts[3]
            cond_raw = parts[4] if len(parts) > 4 else "."
            add_flags = frozenset()
            if "/" in add:
                add, fl = add.split("/", 1)
                add_flags = frozenset(fl)
            if add == "0":
                add = ""
            cond = None
            if cond_raw not in (".", ".$", ""):
                pattern = cond_raw.rstrip("$")
                try:
                    cond = re.compile(
                        pattern + "$" if kind == "SFX" else pattern)
                except re.error:
                    cond = None  # broken condition in file: don't block
            cross, lst = table.get(flag, (True, []))
            lst.append(AffixRule(strip, add, add_flags, cond))
            table[flag] = (cross, lst)
    return rules


def _edits1(word: str, alphabet: str) -> set[str]:
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = [a + b[1:] for a, b in splits if b]
    transposes = [a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1]
    replaces = [a + c + b[1:] for a, b in splits if b for c in alphabet]
    inserts = [a + c + b for a, b in splits for c in alphabet]
    return set(deletes + transposes + replaces + inserts)


def _damerau(a: str, b: str) -> int:
    """Damerau-Levenshtein distance (adjacent transposition = 1)."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 2:
        return abs(la - lb)
    prev2 = None
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        cur = [i] + [0] * lb
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if (i > 1 and j > 1 and a[i - 1] == b[j - 2]
                    and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 1)
        prev2, prev = prev, cur
    return prev[lb]


BN_ALPHABET = ("অআইঈউঊঋএঐওঔকখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহ"
               "ািীুূৃেৈোৌ্ড়ঢ়য়ঁংঃ")
EN_ALPHABET = "abcdefghijklmnopqrstuvwxyz'"


def _norm_bn(w: str) -> str:
    """Typed/ASR Bengali writes the nukta letters decomposed
    (U+09AF U+09BC etc.); the Hunspell .dic stores them precomposed
    (U+09DF/U+09DC/U+09DD). NFC does NOT compose these, so map
    explicitly or common words falsely flag."""
    return (w.replace("\u09af\u09bc", "\u09df")
             .replace("\u09a1\u09bc", "\u09dc")
             .replace("\u09a2\u09bc", "\u09dd"))


BN_COMMON = {_norm_bn(w) for w in BN_COMMON}


class SpellChecker:
    """One language: wordlist + .aff rules + personal words.

    strict=True trusts only dictionary + affix rules (the suffix
    heuristic fallback is off).
    """

    def __init__(self, words: set[str], lang: str = "bn",
                 personal: set[str] | None = None,
                 flags: dict[str, frozenset[str]] | None = None,
                 affix: AffixRules | None = None,
                 strict: bool = False):
        self.words = words
        self.lang = lang
        self.personal = {(_norm_bn(w) if lang == "bn" else w).lower()
                         for w in (personal or set())}
        self.flags = flags or {}
        self.affix = affix
        self.strict = strict
        self.alphabet = BN_ALPHABET if lang == "bn" else EN_ALPHABET
        self._known_cache: dict[str, bool] = {}
        self._suggest_cache: dict[str, list[str]] = {}

    def _suffixes(self) -> tuple[str, ...]:
        return BN_SUFFIXES if self.lang == "bn" else EN_SUFFIXES

    # -- reverse affix checking -------------------------------------
    def _undo(self, word: str, kind: str):
        """Yield (root_candidate, flag, rule) undoing one affix."""
        table = self.affix.pfx if kind == "PFX" else self.affix.sfx
        for flag, (_cross, rules) in table.items():
            for rule in rules:
                if not rule.add:
                    continue
                if kind == "SFX" and word.endswith(rule.add) \
                        and len(word) > len(rule.add):
                    root = word[: -len(rule.add)] + (
                        "" if rule.strip == "0" else rule.strip)
                elif kind == "PFX" and word.startswith(rule.add) \
                        and len(word) > len(rule.add):
                    root = ("" if rule.strip == "0" else rule.strip) \
                        + word[len(rule.add):]
                else:
                    continue
                yield root, flag, rule

    def _root_ok(self, root: str, flag: str, rule: AffixRule) -> bool:
        return flag in self.flags.get(root, frozenset()) and (
            rule.cond is None or rule.cond.search(root) is not None)

    def _affix_known(self, w: str) -> bool:
        if not self.affix or not self.flags:
            return False
        forms = [w, w.lower()] if self.lang == "en" else [w]
        for word in forms:
            for kind in ("SFX", "PFX"):
                for root, flag, rule in self._undo(word, kind):
                    if self._root_ok(root, flag, rule):
                        return True
                    # Continuation: root is itself derived by a rule
                    # whose add_flags allow this flag.
                    for kind2 in ("SFX", "PFX"):
                        for root2, flag2, rule2 in self._undo(root, kind2):
                            if flag in rule2.add_flags and \
                                    self._root_ok(root2, flag2, rule2):
                                return True
                    # Cross product: prefix + suffix on one root.
                    other = "PFX" if kind == "SFX" else "SFX"
                    table = self.affix.pfx if kind == "PFX" \
                        else self.affix.sfx
                    if not table.get(flag, (False, []))[0]:
                        continue
                    for root2, flag2, rule2 in self._undo(root, other):
                        otable = self.affix.pfx if other == "PFX" \
                            else self.affix.sfx
                        if otable.get(flag2, (False, []))[0] and \
                                flag in self.flags.get(root2, frozenset()) \
                                and self._root_ok(root2, flag2, rule2):
                            return True
        return False

    def known(self, w: str) -> bool:
        if self.lang == "bn":
            w = _norm_bn(w)
        if w in self._known_cache:
            return self._known_cache[w]
        result = self._known_uncached(w)
        if len(self._known_cache) < 20000:
            self._known_cache[w] = result
        return result

    def _known_uncached(self, w: str) -> bool:
        if not w:
            return True
        if w in BN_COMMON or w.lower() in EN_COMMON:
            return True
        cands = [w, w.lower(), w.capitalize()] if self.lang == "en" else [w]
        for c in cands:
            if c in self.words or c.lower() in self.personal:
                return True
        if self._affix_known(w):
            return True
        if self.strict:
            return False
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
        if self.lang == "bn":
            w = _norm_bn(w)
        key = w.lower() if self.lang == "en" else w
        if key in self._suggest_cache:
            return list(self._suggest_cache[key][:limit])
        out = self._suggest_uncached(w, limit)
        if len(self._suggest_cache) < 5000:
            self._suggest_cache[key] = list(out)
        return out

    def _suggest_uncached(self, w: str, limit: int = 5) -> list[str]:
        low = w.lower() if self.lang == "en" else w
        common = EN_COMMON if self.lang == "en" else BN_COMMON
        cands = [c for c in _edits1(low, self.alphabet)
                 if c in self.words or c in common]
        if not cands and len(low) <= 9:
            # Two-edit search is quadratic in alphabet size; cap the
            # length and stop early so a long unknown word can never
            # hang the panel.
            seen: set[str] = set()
            for e in _edits1(low, self.alphabet):
                for c in _edits1(e, self.alphabet):
                    if c in self.words:
                        seen.add(c)
                if len(seen) >= 40:
                    break
            cands = list(seen)
        # Rank: Damerau-Levenshtein distance (transposition = 1, so
        # "teh"->"the" beats two-edit neighbours), then common-word
        # frequency, then length closeness, then alpha.
        rank = EN_COMMON_RANK if self.lang == "en" else {}
        cands.sort(key=lambda c: (
            _damerau(low, c), rank.get(c, len(rank) + 1000),
            abs(len(c) - len(low)), c))
        out = cands[:limit]
        if self.lang == "en" and w[:1].isupper():
            out = [c.capitalize() for c in out]
        return out


class BnEnChecker:
    """Bengali + English check over one text (mixed text is fine)."""

    def __init__(self, bn_words: set[str] | None = None,
                 en_words: set[str] | None = None,
                 personal: set[str] | None = None,
                 bn_flags: dict[str, frozenset[str]] | None = None,
                 en_flags: dict[str, frozenset[str]] | None = None,
                 bn_affix: AffixRules | None = None,
                 en_affix: AffixRules | None = None,
                 strict: bool = False):
        self.bn = SpellChecker(bn_words or set(), "bn", personal,
                               bn_flags, bn_affix, strict)
        self.en = SpellChecker(en_words or set(), "en", personal,
                               en_flags, en_affix, strict)

    @property
    def strict(self) -> bool:
        return self.bn.strict

    @strict.setter
    def strict(self, value: bool) -> None:
        self.bn.strict = self.en.strict = bool(value)

    def check(self, text: str) -> list[Issue]:
        issues: list[Issue] = []
        # Mask URLs/emails (same length, offsets preserved).
        masked = re.sub(
            r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.]+",
            lambda m: " " * len(m.group()), text)
        prev: tuple[str, int, int] | None = None
        for m in TOKEN_RE.finditer(masked):
            w = m.group()
            lang = "bn" if BN_WORD_RE.fullmatch(w) else "en"
            checker = self.bn if lang == "bn" else self.en
            between = text[prev[2]:m.start()] if prev else ""
            if (prev and prev[0].lower() == w.lower() and len(w) > 1
                    and not re.search(r"[।.!?]", between)):
                issues.append(Issue(prev[1], m.end(), w, "repeated",
                                    lang, [w]))
            elif checker.words and not checker.known(w):
                issues.append(Issue(m.start(), m.end(), w, "spelling",
                                    lang, checker.suggest(w)))
            prev = (w, m.start(), m.end())
        # Space before punctuation is wrong only for a SINGLE mark.
        # Clusters ("!!!", "?!", "।।", "...!") are deliberate
        # emphasis/ellipsis, never flag them (owner test 2026-12-21:
        # "12345 !!!" was falsely flagged).
        for m in re.finditer(r"\s+([।,;:?!])(?![।,;:?!.])", text):
            issues.append(Issue(m.start(), m.end(), m.group(),
                                "punct-space", "bn", [m.group(1)]))
        for m in re.finditer(r"([।,])(?=[\u0980-\u09FFA-Za-z])", text):
            issues.append(Issue(m.start(), m.end(), m.group(),
                                "punct-nospace", "bn", [m.group(1) + " "]))
        for m in re.finditer(r"(?<=\S) {2,}(?=\S)", text):
            issues.append(Issue(m.start(), m.end(), m.group(),
                                "double-space", "bn", [" "]))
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


def _load_language(stem: str):
    """(words, flags, affix) for one dictionary stem, e.g. bn_BD.
    Missing .dic = empty (that language reports nothing); missing
    .aff = wordlist-only checking. Never raises."""
    dic_path = find_dic(stem + ".dic")
    if not dic_path:
        return set(), {}, None
    try:
        flags = load_dic_flags(dic_path)
    except OSError:
        return set(), {}, None
    affix = None
    aff_path = find_dic(stem + ".aff")
    if aff_path:
        try:
            affix = parse_aff(aff_path)
        except OSError:
            affix = None
    return set(flags), flags, affix


def get_checker(personal: set[str] | None = None,
                strict: bool = False) -> BnEnChecker:
    """Lazily load bn_BD + en_US (.dic + .aff) once; missing file =
    that language simply reports no spelling issues (never a crash)."""
    global _checker_cache
    if _checker_cache is None:
        bn_words, bn_flags, bn_affix = _load_language("bn_BD")
        en_words, en_flags, en_affix = _load_language("en_US")
        _checker_cache = BnEnChecker(
            bn_words, en_words, personal,
            bn_flags, en_flags, bn_affix, en_affix, strict)
    else:
        if personal:
            _checker_cache.bn.personal |= {
                _norm_bn(w).lower() for w in personal}
            _checker_cache.en.personal |= {w.lower() for w in personal}
            _checker_cache.bn._known_cache.clear()
            _checker_cache.en._known_cache.clear()
        _checker_cache.strict = strict
    return _checker_cache
