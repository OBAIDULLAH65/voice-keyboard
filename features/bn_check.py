"""Lingvox spell check — Bengali + English (Grammarly-style, offline).

Owner request 2026-12-21: like Grammarly's check option, but for
Bengali AND English, inside Lingvox. Grammarly/LanguageTool do not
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
from array import array
from bisect import bisect_left
from dataclasses import dataclass, field
from pathlib import Path
from zlib import crc32

BN_WORD_RE = re.compile(r"[\u0980-\u09FF\u200c\u200d]+")
# \u0259 = Azerbaijani schwa (ə), outside Latin Extended-A.
EN_WORD_RE = re.compile(
    r"[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0259]+"
    r"(?:'[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0259]+)?")
TOKEN_RE = re.compile(
    r"[\u0980-\u09FF\u200c\u200d]+|"
    r"[\u0900-\u0963\u0970-\u097F\u200c\u200d]+|"
    r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
    r"\u200c\u200d]+|"
    r"[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0259]+"
    r"(?:'[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f\u0259]+)?")
HI_WORD_RE = re.compile(
    r"[\u0900-\u0963\u0970-\u097F\u200c\u200d]+")
UR_WORD_RE = re.compile(
    r"[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
    r"\u200c\u200d]+")

# Bengali inflection suffixes stripped before lookup, so common
# বিভক্তি forms (বইটা, স্কুলে, মানুষের) are not false positives
# even though the Hunspell .aff rules are not parsed in v1.
BN_SUFFIXES = (
    "গুলোকে", "গুলোর", "গুলোতে", "গুলোয়", "গুলো", "গুলিকে",
    "গুলির", "গুলিতে", "গুলি", "দেরকে", "দের", "টাকে", "টার", "টা",
    "টিকে", "টির", "টি", "টিতে", "টায়", "খানা", "খানি", "খানায়", "এরা", "েরা", "ভাবে", "থেকে", "জন্য",
    "সাথে", "দিয়ে", "করে", "হয়ে", "দেরও", "গুলোও", "কেও", "কেই", "রা",
    "কে", "এর", "র", "এ", "তে", "য়", "ও", "ই", "তো", "গণ", "সহ",
    "য়েরা", "য়ের", "য়ে", "য়েই", "য়েও", "ছিলো",
    # dependent vowel signs + verb endings (স্কুলে, এসেছি, যাবো)
    "েছিলাম", "েছিলেন", "েছিল", "েছি", "েছে", "েছেন", "ছিলাম",
    "ছিলেন", "ছিল", "ছি", "ছে", "ছেন", "বো", "বে", "বেন", "লাম",
    "লেন", "তাম", "তেন", "ের", "ে", "ির", "িতে", "ুন", "ো", "েই", "ভরে",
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
    "বসব", "কিনলাম", "তৃণভূমি", "উচ্ছ্বাস",
    "পড়ছি", "লিখব", "দেখব", "আছো", "করছিলাম", "ফিরব", "ফিরবো",
    "আসব", "আসবো", "বলব", "খাব", "খাবো", "পড়ব", "শুনব", "চাই",
    # Realistic-document probe 2026-12-21 (paragraph/দরখাস্ত/notice):
    # correct words the .dic misses — pronouns, প্রচলিত রূপ, official
    # formulae and common loanwords. Never flag these.
    "এটি", "সেটি", "ওটি", "যেটি", "পুরনো", "এতদ্বারা",
    "নির্দেশক্রমে", "অর্ধবার্ষিক", "স্মার্টওয়াচ", "স্মার্টফোন",
    # Deep-probe 2026-12-21 v2 (69 correct bn sentences, 7 FP):
    # future verb stems, religious/halal vocabulary, tech loanwords
    # and official words the .dic misses. Curated, measured — each
    # of these false-flagged in a correct sentence or is the
    # correct target of a common typo (গারি->গাড়ি, পরান->পড়ান).
    "করব", "যাব", "দেব", "নেব", "পাব", "পাচ্ছি", "পাচ্ছো",
    "পাচ্ছে", "পাচ্ছেন", "গাড়ি", "বাড়ি", "পাখি", "পড়ান",
    "মোবাইল", "কীবোর্ড", "ব্লুটুথ", "উল্লিখিত", "বিপদসীমা",
    "যাকাত", "রাসুল", "নামাজ", "রোজা", "হালাল", "হারাম",
    "মুসল্লি", "তারাবি", "কোরআন", "আলহামদুলিল্লাহ",
    "ইনশাআল্লাহ", "মসজিদ", "ওমরাহ", "সুন্নত", "ফরজ",
    "জান্নাত", "জাহান্নাম", "ফেরেশতা", "সাহাবি", "তিলাওয়াত",
    "মাদ্রাসা", "মুয়াজ্জিন", "খুতবা", "সেহরি", "ইফতার",
    "কুরবানি", "মুসলমান", "ঈদ", "হজ",
}
# Bengali reduplication is correct usage, not a repeated-word error
# (সঙ্গে সঙ্গে = immediately, ধীরে ধীরে = slowly). Physical-test
# probe 2026-12-21 flagged সঙ্গে সঙ্গে in a correct sentence.
BN_REDUPLICATION = {
    "সঙ্গে", "ধীরে", "আস্তে", "বার", "হাতে", "মনে", "একে", "নিজে",
    "আগে", "পিছে", "কাছে", "মাঝে", "পাশে", "অল্প", "দিন", "রাত",
    "বছর", "মাস", "ঘরে", "চোখে", "মুখে", "কানে", "পায়ে", "একটু",
    # কখনও কখনও / যখন যখন / যেখানে যেখানে ... (measured
    # false-flagged in correct Wikipedia sentences 2026-12-21)
    "কখনও", "কখনো", "যখন", "তখন", "যেখানে", "সেখানে", "যেমন",
    "তেমন", "কিছু", "কেউ", "যে", "সে", "যা", "তা", "যত", "তত",
    # Round 3 (2026-12-21): measured correct reduplications in
    # fresh Wikipedia sentences — লক্ষ লক্ষ, হাজার হাজার,
    # স্থানে স্থানে, নিজ নিজ, পৃথক পৃথক, সাথে সাথে.
    "লক্ষ", "হাজার", "কোটি", "শত", "স্থানে", "জায়গায়", "নিজ",
    "পৃথক", "সাথে", "দিকে", "পথে", "যার", "তার",
    # Round 13: animal-sound reduplication (ঘেউ ঘেউ).
    "ঘেউ", "মিউ", "কুহু", "হাম্বা", "কিচির", "টিপ", "ঝম",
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
    "able", "ible", "ist", "ism",
)
# Hindi (Devanagari) — Tier-1 language, offline hi_IN Hunspell
# (LibreOffice, GPL-2.0-or-later; see features/data/README.md).
# Common words the .dic roots miss as standalone forms + accepted
# spelling variants that must NEVER be flagged (हिन्दी/हिंदी both
# standard; गये/हुये older variants are warning-only via grammar
# rules, not spelling errors).
HI_COMMON = {
    "मैं", "तुम", "आप", "वह", "हम", "यह", "ये", "वे", "क्या", "कौन",
    "है", "हैं", "हूँ", "हो", "था", "थी", "थे", "नहीं", "और", "भी",
    "ही", "तो", "का", "की", "के", "को", "में", "से", "पर", "ने",
    "लिए", "साथ", "बाद", "पहले", "अब", "आज", "कल", "यहाँ", "वहाँ",
    "कहाँ", "कब", "क्यों", "कैसे", "कितना", "बहुत", "अच्छा", "अच्छी",
    "धन्यवाद", "नमस्ते", "हिंदी", "हिन्दी", "भारत", "स्कूल", "घर",
    "पानी", "किताब", "लड़का", "लड़की", "समय", "काम", "दिन", "रात",
    "चाहिए", "सकता", "सकती", "रहा", "रही", "रहे", "गया", "गई",
    "गए", "हुआ", "हुई", "हुए", "करना", "होना", "जाना", "आना",
}
# Hindi inflection endings stripped before lookup (oblique/plural/
# verb forms the .aff flags do not always generate).
HI_SUFFIXES = (
    "ियों", "ियाँ", "िया", "ों", "एँ", "ें", "ोंगे", "ेंगी", "ेगा",
    "ेगी", "ता", "ती", "ते", "ना", "नी", "ने", "कर", "या", "यी",
    "ये", "ए", "ी", "े", "ा",
)
HI_ALPHABET = ("अआइईउऊऋएऐओऔकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह"
               "ािीुूृेैोौ्ंँः़")
# Known Hindi misspellings: never suggested, always flagged.
HI_KNOWN_MISSPELLINGS = {
    "क्यूंकि", "क्यूँकि", "इसलिये", "चाहिये", "लीजिये", "कीजिये",
    "दीजिये", "जायेगा", "आयेगा", "होगाा", "स्कुल", "कितब",
}


@dataclass
class Issue:
    start: int
    end: int
    word: str
    kind: str            # spelling | repeated | punct-space | ...
    lang: str = "bn"     # bn | en
    suggestions: list[str] = field(default_factory=list)
    explanation: str = ""   # short Bengali "কেন ভুল" for the panel
    severity: str = "error"  # error | warning | info
    confidence: float = 0.0  # 0 = unset; learning.issue_confidence fills


# Bengali label + explanation per issue kind (panel shows both).
KIND_INFO = {
    "spelling": ("বানান", "শব্দটা অভিধানে পাওয়া যায়নি — বানান ভুল হতে পারে।"),
    "repeated": ("একই শব্দ দুবার", "একই শব্দ পরপর দুবার এসেছে।"),
    "punct-space": ("যতিচিহ্নের আগে ফাঁক",
                    "যতিচিহ্নের আগে ফাঁক (space) থাকে না।"),
    "punct-nospace": ("যতিচিহ্নের পরে ফাঁক নেই",
                      "যতিচিহ্নের পরে একটা ফাঁক থাকা উচিত।"),
    "double-space": ("দুইবার ফাঁক", "পরপর দুইবার ফাঁক পড়েছে।"),
    "capitalization": ("বড় হাতের অক্ষর",
                       "বাক্যের শুরুতে / নামের ক্ষেত্রে বড় হাতের অক্ষর হয়।"),
    "contraction": ("Apostrophe নেই",
                    "সংক্ষিপ্ত রূপে apostrophe (') লাগে।"),
    "article": ("a/an ভুল", "স্বরধ্বনির আগে an, ব্যঞ্জনধ্বনির আগে a বসে।"),
    "subject-verb": ("Subject-verb মিল নেই",
                     "Subject অনুযায়ী verb-এর রূপ মিলছে না।"),
    "preposition": ("Preposition ভুল",
                    "এই শব্দের সঙ্গে এই preposition বসে না।"),
    "variant": ("প্রমিত বানান (strict)",
                "প্রচলিত রূপ, তবে প্রমিত বানান আলাদা (strict mode)।"),
    "sadhu-cholito": ("সাধু/চলিত মিশ্রণ",
                      "একই লেখায় সাধু ও চলিত রূপ মিশে গেছে।"),
    "pronoun-mix": ("তুমি/আপনি/তুই অসঙ্গতি",
                    "একই লেখায় সম্বোধনের রূপ বদলে গেছে।"),
    "tense-mix": ("কালের অসঙ্গতি",
                  "সময়ের শব্দের সঙ্গে ক্রিয়ার কাল মিলছে না।"),
    "bracket": ("বন্ধনী/উদ্ধৃতি মেলেনি",
                "খোলা বন্ধনী বা উদ্ধৃতি চিহ্ন বন্ধ হয়নি (বা উল্টোটা)।"),
    "long-sentence": ("লম্বা বাক্য",
                      "বাক্যটা অনেক লম্বা — ভেঙে লিখলে পড়তে সহজ হবে।"),
    "wordiness": ("অপ্রয়োজনীয় শব্দ",
                  "কম শব্দে একই কথা বলা যায়।"),
    "word-choice": ("শব্দ বদল (ঐচ্ছিক)",
                    "চাইলে এই শব্দের বদলে অন্য শব্দ ব্যবহার করা যায়।"),
    "homophone": ("একই উচ্চারণের ভুল শব্দ",
                  "শুনতে একই রকম হলেও এই জায়গায় অন্য শব্দটি বসবে।"),
    "tense": ("ক্রিয়ার কাল ভুল",
              "সময়ের শব্দ অনুযায়ী ক্রিয়ার কাল মিলছে না।"),
    "uncountable": ("গণনা করা যায় না এমন শব্দ",
                    "এই শব্দের বহুবচন হয় না / a-an বসে না।"),
    "collocation": ("শব্দজোড়া ভুল",
                    "এই দুই শব্দ একসঙ্গে এভাবে বসে না।"),
    "grammar": ("ব্যাকরণের নিয়ম",
                "বাংলা ব্যাকরণের নিয়ম অনুযায়ী এই রূপটি শুদ্ধ নয়।"),
}


def kind_label(kind: str) -> str:
    return KIND_INFO.get(kind, (kind, ""))[0]


def _issue(start, end, word, kind, lang, suggestions=(),
           severity="error", explanation=""):
    return Issue(start, end, word, kind, lang, list(suggestions),
                 explanation or KIND_INFO.get(kind, ("", ""))[1],
                 severity)


def load_dic(path: str | Path) -> set[str]:
    """Load a Hunspell .dic wordlist (flags after '/' dropped)."""
    return set(load_dic_flags(path))


def _split_flags(raw: str, flag_mode: str = "char",
                 aliases: dict[str, frozenset[str]] | None = None,
                 ) -> frozenset[str]:
    """Hunspell flag field -> flag set. Modes: char (default,
    one flag per character), long (two-char flags), num
    (comma-separated numbers), UTF-8 (char). AF aliases: a
    numeric field naming an alias expands to its flag set."""
    if not raw:
        return frozenset()
    if aliases and raw in aliases:
        return aliases[raw]
    if flag_mode == "long":
        return frozenset(raw[i:i + 2]
                         for i in range(0, len(raw) - 1, 2))
    if flag_mode == "num":
        return frozenset(x for x in raw.split(",") if x)
    return frozenset(raw)


def _open_text(path, encoding="utf-8"):
    """Open a .dic/.aff, transparently gunzipping .gz packs
    (language packs ship compressed; core files stay plain)."""
    if str(path).endswith(".gz"):
        import gzip
        return gzip.open(path, "rt", encoding=encoding,
                         errors="replace")
    return open(path, encoding=encoding, errors="replace")


def load_dic_flags(path: str | Path, flag_mode: str = "char",
                   aliases: dict[str, frozenset[str]] | None = None,
                   encoding: str = "utf-8",
                   ) -> dict[str, frozenset[str]]:
    """Load a Hunspell .dic as {word: affix flags} (morphological
    fields after whitespace are ignored)."""
    out: dict[str, set[str]] = {}
    with _open_text(path, encoding) as f:
        for i, line in enumerate(f):
            line = line.strip().lstrip("\ufeff")
            if not line or (i == 0 and line.isdigit()):
                continue
            if "/" in line:
                word, rest = line.split("/", 1)
                raw = (rest.split() or [""])[0]
            else:
                word, raw = line, ""
            word = word.strip().lstrip("*")
            if word:
                out.setdefault(word, set()).update(
                    _split_flags(raw, flag_mode, aliases))
    return {w: _intern_flags(frozenset(fl)) for w, fl in out.items()}


# RAM (owner optimize rule, 2026-12-22): most dictionary roots
# share the same few affix-flag combinations, but a fresh
# frozenset per root cost ~15 MB (bn) of the active footprint.
# Interning keeps one object per distinct combination; semantics
# are identical (frozensets are immutable and compared by value).
_FLAG_CACHE: dict[frozenset, frozenset] = {}


def _intern_flags(fl: frozenset) -> frozenset:
    hit = _FLAG_CACHE.get(fl)
    if hit is None:
        _FLAG_CACHE[fl] = fl
        return fl
    return hit


class _PackedFlags:
    """{root: affix flags} as a sorted word list + array of
    flag-set ids, instead of an 80k-entry dict.

    RAM (owner optimize rule, 2026-12-22 round 2): the flags
    dicts were the largest remaining active block (bn 8.8 MB /
    en 4.6 MB / hi 6.3 MB deep-measured, mostly dict table).
    Packed they kept only the word strings themselves, one
    pointer list and a small id array; distinct flag sets stay
    interned and shared. The surface used elsewhere is kept:
    .get()/in/len/bool/iter, .keys() (set-like: in/len/iter/|),
    .values()/.items(). Iteration is sorted order — callers
    must not depend on dictionary-file order.

    RAM round 4 (2026-12-23): the word list itself is now one
    UTF-8 blob + array('I') offsets (like _FreqRank), not a
    list of str objects — 80k bn + 50k en str objects were the
    largest remaining active block. Iteration decodes on the
    fly in sorted order; callers must not expect the iterated
    strings to be shared/interned objects. Lookup encodes the
    word once and bisects a crc32 hash array (C bisect over
    array('I') + word-index array), verifying the blob slice
    on a hash hit — a Python binary search over blob slices
    measured ~6x slower per lookup than the old list bisect
    and doubled suggest() time, while the hash index is
    ~1.5x the list bisect at 6-8 bytes/word; an 8192-bucket
    prefix index over the hash array (32 KB/language) cuts
    most of that gap again.
    """

    __slots__ = ("_blob", "_offsets", "_ids", "_sets",
                 "_hashes", "_hash_idx", "_buckets",
                 "_bucket_shift")

    def __init__(self, flags: dict | None = None):
        if not flags:
            self._blob = b""
            self._offsets = array("I", [0])
            self._ids = array("H")
            self._sets = ()
            self._hashes = array("I")
            self._hash_idx = array("H")
            self._buckets = array("I", [0, 0])
            self._bucket_shift = 32
            return
        sets: list[frozenset] = []
        set_id: dict[frozenset, int] = {}
        words = sorted(flags)
        for w in words:
            fl = flags[w]
            if fl not in set_id:
                set_id[fl] = len(sets)
                sets.append(fl)
        # RAM round 3: distinct flag sets number in the hundreds/
        # low thousands, so ids fit array('H') (half the bytes);
        # fall back to 'I' if a pack ever exceeds 65535 sets.
        tc = "H" if len(sets) <= 65535 else "I"
        self._ids = array(tc, (set_id[flags[w]] for w in words))
        self._sets = tuple(sets)
        self._offsets = array("I", [0]) * (len(words) + 1)
        blob = bytearray()
        # Packed (crc32 << 32) | word_index ints: sorting one
        # int list is measurably cheaper than 80k tuples on
        # the wake/load path.
        hashed = []
        for i, w in enumerate(words):
            kb = w.encode("utf-8")
            blob += kb
            self._offsets[i + 1] = len(blob)
            hashed.append((crc32(kb) << 32) | i)
        self._blob = bytes(blob)
        hashed.sort()
        self._hashes = array("I", (h >> 32 for h in hashed))
        tc = "H" if len(words) <= 65536 else "I"
        self._hash_idx = array(
            tc, (h & 0xFFFFFFFF for h in hashed))
        # Bucket prefix index: start position per top-bits
        # bucket of the crc32, so lookup bisects ~10 hashes
        # instead of the whole array. Scaled down for small
        # packs; 8192 buckets (32 KB) at bn/en/hi size.
        bits = min(13, max(0, (len(words) - 1).bit_length() - 3))
        self._bucket_shift = 32 - bits
        self._buckets = array(
            "I",
            [bisect_left(self._hashes, b << self._bucket_shift)
             for b in range(1 << bits)] + [len(words)])

    def _find(self, word) -> int:
        if not isinstance(word, str):
            return -1
        kb = word.encode("utf-8")
        hashes = self._hashes
        h = crc32(kb)
        b = h >> self._bucket_shift
        p = bisect_left(hashes, h, self._buckets[b],
                        self._buckets[b + 1])
        if p >= len(hashes) or hashes[p] != h:
            return -1
        off, blob = self._offsets, self._blob
        while p < len(hashes) and hashes[p] == h:
            wi = self._hash_idx[p]
            if blob[off[wi]:off[wi + 1]] == kb:
                return wi
            p += 1
        return -1

    def _word_at(self, i: int) -> str:
        off = self._offsets
        return self._blob[off[i]:off[i + 1]].decode("utf-8")

    def get(self, word: str, default=None):
        i = self._find(word)
        return self._sets[self._ids[i]] if i >= 0 else default

    def __getitem__(self, word: str) -> frozenset:
        i = self._find(word)
        if i < 0:
            raise KeyError(word)
        return self._sets[self._ids[i]]

    def __contains__(self, word) -> bool:
        # Inlined _find: membership is the suggest()/check() hot
        # path (tens of thousands of candidate lookups per
        # suggest), so it must not pay a second Python call.
        if not isinstance(word, str):
            return False
        kb = word.encode("utf-8")
        hashes = self._hashes
        h = crc32(kb)
        b = h >> self._bucket_shift
        p = bisect_left(hashes, h, self._buckets[b],
                        self._buckets[b + 1])
        if p >= len(hashes) or hashes[p] != h:
            return False
        off, blob = self._offsets, self._blob
        while p < len(hashes) and hashes[p] == h:
            wi = self._hash_idx[p]
            if blob[off[wi]:off[wi + 1]] == kb:
                return True
            p += 1
        return False

    def __len__(self) -> int:
        return len(self._ids)

    def __bool__(self) -> bool:
        return bool(self._ids)

    def __iter__(self):
        off, blob = self._offsets, self._blob
        return (blob[off[i]:off[i + 1]].decode("utf-8")
                for i in range(len(self._ids)))

    def keys(self):
        return self

    def values(self):
        return [self._sets[i] for i in self._ids]

    def items(self):
        return [(self._word_at(n), self._sets[i])
                for n, i in enumerate(self._ids)]

    def __or__(self, other):
        return set(self) | set(other)

    def __ror__(self, other):
        return set(other) | set(self)


class _PackedIndex:
    """Sorted key -> words index stored as one UTF-8 blob plus
    array('I') offsets/word-ids instead of dict[str, list[str]].

    The deletion index (bn 184k keys) and phonetic index (82k
    keys) as plain dicts cost ~60 MB traced RAM once suggest()
    had run; packed they cost a few MB. Lookup is a binary
    search over the blob (UTF-8 byte order == codepoint order,
    so encoded keys compare exactly like the strings). The
    candidate SET returned is identical to the dict version.

    RAM round 3: with pack_words=True the vocab itself is
    stored as a UTF-8 blob + offsets and decoded on lookup.
    The deletion vocab is decoded fresh from the packed
    _FreqRank, so keeping it as 30k str objects would hand
    back the freq packing win. RAM round 4: _PackedFlags is
    blob-packed too, so the phonetic vocab no longer shares
    str objects with it and also uses pack_words=True (the
    blob duplicates the dictionary text, but a retained list
    of 85k decoded str objects would cost far more).
    """

    __slots__ = ("blob", "offsets", "word_idx", "words",
                 "_words_blob", "_words_offsets")

    def __init__(self, words, pairs, pack_words=False):
        # words: list[str] (sorted by caller for determinism);
        # pairs: list[(key_bytes, word_index)], duplicates ok.
        pairs = sorted(set(pairs))
        if pack_words:
            self.words = None
            self._words_offsets = array("I", [0]) \
                * (len(words) + 1)
            wblob = bytearray()
            for i, w in enumerate(words):
                wblob += w.encode("utf-8")
                self._words_offsets[i + 1] = len(wblob)
            self._words_blob = bytes(wblob)
        else:
            self.words = words
            self._words_blob = None
            self._words_offsets = None
        self.offsets = array("I", [0]) * (len(pairs) + 1)
        # RAM round 3: word ids fit array('H') when the vocab
        # is <= 65536 words (en/hi deletion indexes); the bn
        # phonetic vocab (~85k) keeps 'I'.
        tc = "H" if len(words) <= 65536 else "I"
        self.word_idx = array(tc, [0]) * len(pairs)
        blob = bytearray()
        for i, (key, wi) in enumerate(pairs):
            blob += key
            self.offsets[i + 1] = len(blob)
            self.word_idx[i] = wi
        self.blob = bytes(blob)

    def get(self, key: str) -> list[str]:
        kb = key.encode("utf-8")
        off, blob = self.offsets, self.blob
        lo, hi = 0, len(self.word_idx)
        while lo < hi:
            mid = (lo + hi) // 2
            if blob[off[mid]:off[mid + 1]] < kb:
                lo = mid + 1
            else:
                hi = mid
        out = []
        i = lo
        if self.words is not None:
            while i < len(self.word_idx) \
                    and blob[off[i]:off[i + 1]] == kb:
                out.append(self.words[self.word_idx[i]])
                i += 1
        else:
            woff, wblob = self._words_offsets, self._words_blob
            while i < len(self.word_idx) \
                    and blob[off[i]:off[i + 1]] == kb:
                wi = self.word_idx[i]
                out.append(wblob[woff[wi]:woff[wi + 1]]
                           .decode("utf-8"))
                i += 1
        return out


class _FreqRank:
    """{word: rank} packed as a sorted UTF-8 blob + offsets +
    ranks array, like _PackedIndex/_BigramCounts.

    RAM round 3 (2026-12-23): the sorted word list kept 30k
    separate str objects per language (bn 2.12 MB + en 1.44 MB
    deep-measured, only ~1/3 of them shared with the .dic
    roots) plus a pointer list. The blob keeps the same words
    in ~0.77 MB total; ranks fit array('H') at 30k entries.
    Same .get()/in/len/iter surface the checker uses; lookup
    is a binary search over the blob (UTF-8 byte order ==
    codepoint order), iteration decodes on the fly.
    """

    __slots__ = ("_blob", "_offsets", "_ranks")

    def __init__(self, items=()):
        # items: iterable of (word, rank); first rank wins.
        seen = {}
        for w, r in items:
            seen.setdefault(w, r)
        words = sorted(seen)
        ranks = [seen[w] for w in words]
        tc = "H" if all(0 <= r <= 65535 for r in ranks) else "I"
        self._ranks = array(tc, ranks)
        self._offsets = array("I", [0]) * (len(words) + 1)
        blob = bytearray()
        for i, w in enumerate(words):
            blob += w.encode("utf-8")
            self._offsets[i + 1] = len(blob)
        self._blob = bytes(blob)

    @classmethod
    def from_dict(cls, d):
        return cls(d.items())

    def _find(self, word) -> int:
        if not isinstance(word, str):
            return -1
        kb = word.encode("utf-8")
        off, blob = self._offsets, self._blob
        lo, hi = 0, len(self._ranks)
        while lo < hi:
            mid = (lo + hi) // 2
            if blob[off[mid]:off[mid + 1]] < kb:
                lo = mid + 1
            else:
                hi = mid
        if lo < len(self._ranks) \
                and blob[off[lo]:off[lo + 1]] == kb:
            return lo
        return -1

    def get(self, word, default=None):
        i = self._find(word)
        return self._ranks[i] if i >= 0 else default

    def __contains__(self, word):
        return self._find(word) >= 0

    def __getitem__(self, word):
        i = self._find(word)
        if i < 0:
            raise KeyError(word)
        return self._ranks[i]

    def __len__(self):
        return len(self._ranks)

    def __iter__(self):
        off, blob = self._offsets, self._blob
        return (blob[off[i]:off[i + 1]].decode("utf-8")
                for i in range(len(self._ranks)))

    def __bool__(self):
        return bool(self._ranks)


class _BigramCounts:
    """{(prev, next): count} packed like _PackedIndex: sorted
    UTF-8 blob of "prev\\x1fnext" keys + array('I') counts.
    Only .get((a, b), 0) / len / truthiness are used."""

    __slots__ = ("blob", "offsets", "counts")

    def __init__(self, items=()):
        pairs = sorted(
            ((a + "\x1f" + b).encode("utf-8"), n)
            for (a, b), n in items)
        self.offsets = array("I", [0]) * (len(pairs) + 1)
        # RAM round 3: counts are small (max 740 measured);
        # array('H') when they fit, else 'I'.
        tc = "H" if all(0 <= n <= 65535 for _, n in pairs) \
            else "I"
        self.counts = array(tc, [0]) * len(pairs)
        blob = bytearray()
        for i, (key, n) in enumerate(pairs):
            blob += key
            self.offsets[i + 1] = len(blob)
            self.counts[i] = n
        self.blob = bytes(blob)

    def get(self, pair, default=0):
        kb = (pair[0] + "\x1f" + pair[1]).encode("utf-8")
        off, blob = self.offsets, self.blob
        lo, hi = 0, len(self.counts)
        while lo < hi:
            mid = (lo + hi) // 2
            if blob[off[mid]:off[mid + 1]] < kb:
                lo = mid + 1
            else:
                hi = mid
        if lo < len(self.counts) \
                and blob[off[lo]:off[lo + 1]] == kb:
            return self.counts[lo]
        return default

    def __len__(self):
        return len(self.counts)

    def __bool__(self):
        return bool(self.counts)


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
    flag_mode: str = "char"   # char | long | num
    encoding: str = "utf-8"
    aliases: dict[str, frozenset[str]] = field(default_factory=dict)


def parse_aff(path: str | Path) -> AffixRules:
    """Parse Hunspell .aff PFX/SFX rules (stdlib only).

    Handles the tab/space-mixed bn_BD.aff (some lines carry example
    words after the condition; only the first fields are read) and
    the plain en_US.aff. Malformed lines are skipped, never fatal.
    """
    rules = AffixRules()
    if str(path).endswith(".gz"):
        import gzip
        raw = gzip.open(path, "rb").read()
    else:
        raw = Path(path).read_bytes()
    # SET declares the encoding (some packs are ISO8859-x).
    head = raw[:4096].decode("ascii", errors="ignore")
    for line in head.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[0] == "SET":
            enc = parts[1].strip()
            try:
                b"".decode(enc)
                rules.encoding = enc
            except (LookupError, UnicodeDecodeError):
                pass
        if len(parts) >= 2 and parts[0] == "FLAG":
            mode = parts[1].strip().lower()
            rules.flag_mode = {"long": "long", "num": "num"}.get(
                mode, "char")
    text = raw.decode(rules.encoding, errors="replace")
    alias_no = 0
    for line in text.splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == "AF" and \
                    not parts[1].isdigit():
                # AF alias definition: AF <flags> (numbered in
                # order of appearance; .dic refers to the number)
                alias_no += 1
                rules.aliases[str(alias_no)] = _split_flags(
                    parts[1], rules.flag_mode)
                continue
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
            add_flags = _intern_flags(frozenset())
            if "/" in add:
                add, fl = add.split("/", 1)
                add_flags = _intern_flags(_split_flags(
                    fl, rules.flag_mode, rules.aliases))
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



# --- Bengali weighted edit cost (2026-12-21, owner: "আরো শিখো") ---
# Plain edit distance treats ণ->ন (classic confusion) the same as
# ণ->ক (unrelated). Weighted cost makes confusable swaps cheap so
# the correct standard spelling ranks first. Costs tuned on the
# typo probe (400 generated confusion/deletion typos).
_BN_CHEAP_PAIRS = [frozenset(p) for p in (
    ("ণ", "ন"), ("শ", "ষ"), ("ষ", "স"), ("শ", "স"),
    ("ি", "ী"), ("ু", "ূ"), ("ে", "ৈ"), ("ো", "ৌ"),
    ("\u09dc", "\u09b0"), ("\u09dd", "\u09dc"), ("\u09df", "\u09af"), ("\u09df", "\u0987"),
    ("ং", "ঙ"), ("ৎ", "ত"), ("জ", "য"), ("ব", "ভ"),
)]
_BN_MED_PAIRS = [frozenset(p) for p in (
    ("ক", "খ"), ("গ", "ঘ"), ("চ", "ছ"), ("জ", "ঝ"), ("ট", "ঠ"),
    ("ড", "ঢ"), ("ত", "থ"), ("দ", "ধ"), ("প", "ফ"), ("ব", "ভ"),
    ("ক", "গ"), ("চ", "জ"), ("ট", "ড"), ("ত", "দ"), ("প", "ব"),
    ("অ", "আ"), ("ই", "এ"), ("উ", "ও"), ("া", "ো"), ("ে", "া"),
    ("ি", "ে"), ("ু", "ো"), ("র", "ল"), ("ন", "ম"), ("ঙ", "ন"),
)]
_BN_VOWEL_SIGNS = set("ািীুূৃেৈোৌ")


def _bn_sub_cost(a: str, b: str) -> float:
    if a == b:
        return 0.0
    pair = frozenset((a, b))
    if pair in _BN_CHEAP_PAIRS:
        return 0.25
    if pair in _BN_MED_PAIRS:
        return 0.55
    if a in _BN_VOWEL_SIGNS and b in _BN_VOWEL_SIGNS:
        return 0.6
    return 1.0


def _bn_indel_cost(ch: str) -> float:
    if ch in "ঁ়":
        return 0.2          # চন্দ্রবিন্দু / নুক্তা drop
    if ch == "্":
        return 0.3          # হসন্ত / conjunct variation
    if ch in _BN_VOWEL_SIGNS:
        return 0.6
    return 1.0


def _bn_cost(a: str, b: str) -> float:
    """Weighted Bengali edit cost (confusions cheap, unrelated
    changes expensive, first-letter change penalised extra)."""
    la, lb = len(a), len(b)
    prev2 = None
    prev = [0.0] * (lb + 1)
    for j in range(1, lb + 1):
        prev[j] = prev[j - 1] + _bn_indel_cost(b[j - 1])
    for i in range(1, la + 1):
        cur = [prev[0] + _bn_indel_cost(a[i - 1])] + [0.0] * lb
        for j in range(1, lb + 1):
            cur[j] = min(
                prev[j] + _bn_indel_cost(a[i - 1]),
                cur[j - 1] + _bn_indel_cost(b[j - 1]),
                prev[j - 1] + _bn_sub_cost(a[i - 1], b[j - 1]))
            if (i > 1 and j > 1 and a[i - 1] == b[j - 2]
                    and a[i - 2] == b[j - 1]):
                cur[j] = min(cur[j], prev2[j - 2] + 0.7)
        prev2, prev = prev, cur
    cost = prev[lb]
    if a and b and a[0] != b[0] and \
            frozenset((a[0], b[0])) not in _BN_CHEAP_PAIRS:
        cost += 0.3
    return cost


_BN_PHONETIC_MAP = {ord(k): v for k, v in {
    "\u09a3": "\u09a8", "\u09b7": "\u09b8", "\u09b6": "\u09b8",
    "\u09c0": "\u09bf", "\u09c2": "\u09c1", "\u09c8": "\u09c7",
    "\u09cc": "\u09cb", "\u0982": "\u0999", "\u0981": "",
    "\u09cd": "", "\u09ce": "\u09a4", "\u09dc": "\u09b0",
    "\u09dd": "\u09b0", "\u09df": "\u09af",
}.items()}


def _bn_phonetic_key(w: str) -> str:
    """Collapse confusable letters: words sharing a key are
    candidate corrections for each other (multi-confusion typos
    that one-edit generation misses)."""
    return w.translate(_BN_PHONETIC_MAP)


# Hindi confusions: vowel-sign length (ि/ी, ु/ू), anusvara/
# chandrabindu (ं/ँ), nukta drops (ड़/ड, ज़/ज, फ़/फ), श/ष/स, ण/न.
_HI_CHEAP_PAIRS = [frozenset(p) for p in (
    ("ि", "ी"), ("ु", "ू"), ("े", "ै"), ("ो", "ौ"), ("ं", "ँ"),
    ("श", "ष"), ("ष", "स"), ("श", "स"), ("ण", "न"), ("ड़", "ड"),
    ("ढ़", "ढ"), ("ज़", "ज"), ("फ़", "फ"), ("क़", "क"), ("ख़", "ख"),
    ("ग़", "ग"), ("व", "ब"), ("ज्ञ", "ग्य"),
)]
_HI_VOWEL_SIGNS = set("ािीुूृेैोौ")


def _hi_cost(a: str, b: str) -> float:
    la, lb = len(a), len(b)
    prev = [float(j) for j in range(lb + 1)]
    for i in range(1, la + 1):
        cur = [float(i)] + [0.0] * lb
        for j in range(1, lb + 1):
            x, y = a[i - 1], b[j - 1]
            if x == y:
                sub = 0.0
            elif frozenset((x, y)) in _HI_CHEAP_PAIRS:
                sub = 0.25
            elif x in _HI_VOWEL_SIGNS and y in _HI_VOWEL_SIGNS:
                sub = 0.6
            else:
                sub = 1.0
            cur[j] = min(prev[j] + (0.2 if x in "ँं़" else 1.0),
                         cur[j - 1] + (0.2 if y in "ँं़" else 1.0),
                         prev[j - 1] + sub)
        prev = cur
    cost = prev[lb]
    if a and b and a[0] != b[0] and \
            frozenset((a[0], b[0])) not in _HI_CHEAP_PAIRS:
        cost += 0.3
    return cost


# Curated collocations for context re-ranking (own list, no corpus
# text bundled: a clean small open bigram source was not available
# without a multi-hundred-MB Wikipedia dump; see DATA notes).
BN_COLLOCATIONS = {
    # Round 19 everyday pairs (authored):
    ("ঈদের", "ছুটিতে"), ("ছুটিতে", "বাড়ি"), ("কবিতা", "আবৃত্তি"),
    ("তরকারি", "রাঁধলাম"), ("তরকারি", "রাঁধা"), ("আলু", "দিয়ে"),
    ("বাজেট", "তৈরি"), ("সেতু", "নদীর"),
    ("আসসালামু", "আলাইকুম"), ("কেমন", "আছেন"), ("কেমন", "আছো"),
    ("ভালো", "আছি"), ("ধন্যবাদ", "আপনাকে"), ("বাংলাদেশের", "রাজধানী"),
    ("আগামীকাল", "যাব"), ("গতকাল", "গিয়েছিলাম"), ("এখন", "করছি"),
    ("আজ", "হবে"), ("কাল", "হবে"), ("খুব", "ভালো"), ("অনেক", "ধন্যবাদ"),
    ("দয়া", "করে"), ("মনে", "হয়"), ("জানি", "না"), ("পারি", "না"),
    ("হতে", "পারে"), ("করা", "হবে"), ("করতে", "হবে"), ("যেতে", "হবে"),
    ("বলা", "হয়েছে"), ("দেখা", "হবে"), ("কথা", "বলুন"), ("কাজ", "করুন"),
    ("স্কুলে", "যাব"), ("বাড়িতে", "আছি"), ("অফিসে", "যাব"),
    ("বাজারে", "যাব"), ("নামাজ", "পড়ব"), ("বই", "পড়ব"),
    ("ভাত", "খাব"), ("চা", "খাব"), ("পানি", "খাব"),
    # Everyday pairs (curated 2026-12-21 training round):
    ("শুভ", "সকাল"), ("শুভ", "রাত্রি"), ("শুভ", "জন্মদিন"),
    ("ঈদ", "মোবারক"), ("নামাজ", "পড়ুন"), ("কোরআন", "পড়ুন"),
    ("স্কুলে", "যায়"), ("স্কুলে", "যাই"), ("বাড়ি", "যাব"),
    ("বাড়িতে", "যাব"), ("অফিসে", "আছি"), ("বাজারে", "গিয়েছিলাম"),
    ("হাসপাতালে", "যাব"), ("ডাক্তার", "দেখাব"), ("ওষুধ", "খাব"),
    ("পরীক্ষা", "দেব"), ("পরীক্ষা", "হবে"), ("ক্লাস", "হবে"),
    ("মিটিং", "হবে"), ("কাজ", "হবে"), ("কাজ", "করব"),
    ("ফোন", "করব"), ("ফোন", "করুন"), ("মেসেজ", "পাঠাব"),
    ("টাকা", "দেব"), ("টাকা", "পাঠাব"), ("বই", "কিনব"),
    ("গান", "শুনব"), ("ছবি", "দেখব"), ("খেলা", "দেখব"),
    ("ক্রিকেট", "খেলব"), ("ফুটবল", "খেলব"), ("ঘুমাতে", "যাব"),
    ("খেতে", "যাব"), ("পড়তে", "বসব"), ("লিখতে", "হবে"),
    ("যেতে", "পারি"), ("করতে", "পারি"), ("বলতে", "পারি"),
    ("আসতে", "পারি"), ("খেতে", "পারি"), ("দেখতে", "পারি"),
    ("ভালো", "লাগে"), ("ভালো", "হবে"), ("খারাপ", "লাগে"),
    ("মনে", "পড়ে"), ("মনে", "আছে"), ("জানা", "আছে"),
    ("বলা", "যায়"), ("করা", "যায়"), ("হওয়া", "উচিত"),
    ("করা", "উচিত"), ("যাওয়া", "উচিত"), ("সবাই", "আসুন"),
    ("আপনি", "আসুন"), ("তুমি", "এসো"), ("আপনি", "বসুন"),
    ("দয়া", "করে"), ("অনুগ্রহ", "করে"), ("সাহায্য", "করুন"),
    ("সাহায্য", "করব"), ("চেষ্টা", "করব"), ("চেষ্টা", "করুন"),
    ("শুরু", "করব"), ("শুরু", "হবে"), ("শেষ", "হবে"),
    ("শেষ", "করব"), ("তৈরি", "আছি"), ("রাজি", "আছি"),
    ("খুশি", "হলাম"), ("দুঃখিত", "আমি"), ("আসসালামু", "আলাইকুম"),
}
# Person -> verb endings that agree (context bonus/penalty).
BN_PERSON_ENDINGS = {
    "আমি": ("ছি", "লাম", "তাম", "ব", "বো", "ি"),
    "তুমি": ("ছো", "লে", "তে", "বে", "ো"),
    "আপনি": ("ছেন", "লেন", "তেন", "বেন", "ুন"),
    "সে": ("ছে", "ল", "ত", "বে", "ে"),
    "তারা": ("ছে", "ল", "ত", "বে", "ে"),
    "আমরা": ("ছি", "লাম", "তাম", "ব", "বো", "ি"),
}


BN_ALPHABET = ("অআইঈউঊঋএঐওঔকখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহ"
               "ািীুূৃেৈোৌ্ড়ঢ়য়ঁংঃ")
EN_ALPHABET = "abcdefghijklmnopqrstuvwxyz'"


def _norm_bn(w: str) -> str:
    """Typed/ASR Bengali writes the nukta letters decomposed
    (U+09AF U+09BC etc.); the Hunspell .dic stores them precomposed
    (U+09DF/U+09DC/U+09DD). NFC does NOT compose these, so map
    explicitly or common words falsely flag."""
    return (w.replace("\u200c", "").replace("\u200d", "")
             .replace("\u09af\u09bc", "\u09df")
             .replace("\u09a1\u09bc", "\u09dc")
             .replace("\u09a2\u09bc", "\u09dd"))


BN_COMMON = {_norm_bn(w) for w in BN_COMMON}
# Suffixes/reduplication must be normalized too: _norm_bn composes
# য় to U+09DF, so a decomposed "য়" suffix never matched ভাষায় /
# পরীক্ষায় and correct words were flagged (physical test 2026-12-21).
BN_SUFFIXES = tuple(_norm_bn(s) for s in BN_SUFFIXES)
# Ambiguous endings where the suffix heuristic alone must not
# mark a form known unless the form is corpus-attested.
BN_AMBIG_SUFFIXES = tuple(_norm_bn(s) for s in ("ো", "র"))
BN_REDUPLICATION = {_norm_bn(w) for w in BN_REDUPLICATION}
BN_COLLOCATIONS = {(_norm_bn(a), _norm_bn(b))
                   for a, b in BN_COLLOCATIONS}
BN_PERSON_ENDINGS = {_norm_bn(k): tuple(_norm_bn(e) for e in v)
                     for k, v in BN_PERSON_ENDINGS.items()}


_EN_BASE_VERBS = frozenset(
    "take make go come see get give find tell work call try ask "
    "need feel become leave put mean keep let begin seem help talk "
    "turn start show hear play run move live bring happen write sit "
    "stand lose pay meet continue set learn change lead understand "
    "watch follow stop create speak read allow add spend grow open "
    "walk win offer remember love consider appear buy wait serve die "
    "send build stay fall cut reach kill remain be have do say".split())


class SpellChecker:
    """One language: wordlist + .aff rules + personal words.

    strict=True trusts only dictionary + affix rules (the suffix
    heuristic fallback is off).
    """

    def __init__(self, words: set[str], lang: str = "bn",
                 personal: set[str] | None = None,
                 flags: dict[str, frozenset[str]] | None = None,
                 affix: AffixRules | None = None,
                 strict: bool = False,
                 freq_rank=None,
                 extra: set[str] | None = None):
        # RAM: flags are packed (sorted list + id array, see
        # _PackedFlags). When flags covers exactly the wordlist
        # (the bundled-dictionary load path, where words arrives
        # as flags.keys()), .words IS the packed flags object —
        # its keys surface (in/len/iter/union) replaces a second
        # 80k-entry set holding the same strings. Nothing
        # mutates .words.
        self.flags = _PackedFlags(flags) \
            if not isinstance(flags, _PackedFlags) else flags
        if flags and len(words) == len(flags) \
                and words == flags.keys():
            self.words = self.flags
        else:
            self.words = words
        self.lang = lang
        # Frequency rank (0 = most common) from bn_freq/en_freq.txt
        # (FrequencyWords/OpenSubtitles, CC BY-SA 4.0). Used ONLY to
        # rank suggestions and as extra suggestion candidates --
        # never to mark a word known, because subtitle corpora
        # contain common misspellings (হ্যা, কিন্ত, কারন).
        self.freq_rank = _FreqRank.from_dict(freq_rank) \
            if isinstance(freq_rank, dict) else \
            (freq_rank or _FreqRank())
        # Curated supplementary teaching list (bn_extra.txt):
        # district/city/personal names, religious/tech vocabulary
        # and correct common words the .dic misses. These DO count
        # as known.
        self.extra = {(_norm_bn(w) if lang == "bn" else w.lower())
                      for w in (extra or set())}
        self.personal = {(_norm_bn(w) if lang == "bn" else w).lower()
                         for w in (personal or set())}
        self.affix = affix
        self.strict = strict
        if lang in ("bn", "hi", "en"):
            self.alphabet = {"bn": BN_ALPHABET,
                             "hi": HI_ALPHABET}.get(lang, EN_ALPHABET)
        else:
            # Generic pack: alphabet from the dictionary itself
            # (capped; suggestion generation is quadratic in it).
            # Stride-sample: .words may be sorted (packed flags),
            # where the first 20k would miss later letters.
            chars: dict[str, int] = {}
            _sample = list(self.words)
            if len(_sample) > 20000:
                _sample = _sample[::len(_sample) // 20000][:20000]
            for w in _sample:
                for ch in w:
                    if ch.isalpha() or ord(ch) > 0x250:
                        chars[ch] = chars.get(ch, 0) + 1
            self.alphabet = "".join(
                c for c, _ in sorted(chars.items(),
                                     key=lambda kv: -kv[1])[:90])
        self._known_cache: dict[str, bool] = {}
        self._suggest_cache: dict[str, list[str]] = {}
        self._phonetic_index: _PackedIndex | None = None
        self._deletion_index: _PackedIndex | None = None
        # Bigram collocation counts (bn_bigrams.txt/en_bigrams.txt,
        # derived from Wikipedia text, CC BY-SA 4.0): context
        # re-ranking only, never creates flags.
        self.bigrams = _BigramCounts()

    def _suffixes(self) -> tuple[str, ...]:
        return {"bn": BN_SUFFIXES, "hi": HI_SUFFIXES,
                "en": EN_SUFFIXES}.get(self.lang, ())

    # -- reverse affix checking -------------------------------------
    def _undo(self, word: str, kind: str):
        """Yield (root_candidate, flag, rule) undoing one affix.
        Rules are indexed by their add-string (built once per
        affix table) so only rules whose add is an actual
        suffix/prefix of the word are examined — large European
        affix tables made the naive scan seconds-slow."""
        cache_attr = "_sfx_by_add" if kind == "SFX" else "_pfx_by_add"
        index = getattr(self.affix, cache_attr, None)
        if index is None:
            table = self.affix.pfx if kind == "PFX" else self.affix.sfx
            index = {}
            for flag, (_cross, rules) in table.items():
                for rule in rules:
                    if rule.add:
                        index.setdefault(rule.add, []).append(
                            (flag, rule))
            setattr(self.affix, cache_attr, index)
        if kind == "SFX":
            for i in range(1, len(word)):
                for flag, rule in index.get(word[i:], ()):
                    root = word[:i] + (
                        "" if rule.strip == "0" else rule.strip)
                    yield root, flag, rule
        else:
            for i in range(1, len(word)):
                for flag, rule in index.get(word[:i], ()):
                    root = ("" if rule.strip == "0"
                            else rule.strip) + word[i:]
                    yield root, flag, rule

    def _root_ok(self, root: str, flag: str, rule: AffixRule) -> bool:
        return flag in self.flags.get(root, frozenset()) and (
            rule.cond is None or rule.cond.search(root) is not None)

    def _affix_known(self, w: str) -> bool:
        if not self.affix or not self.flags:
            return False
        # Huge generated affix tables (hu/sr/pt: 25k+ rules):
        # direct affix undo only — continuation/cross-product
        # search is combinatorial there. bn/en/hi tables are
        # small and keep the full search (benchmark unchanged).
        if not hasattr(self.affix, "_rule_count"):
            self.affix._rule_count = sum(
                len(r) for _c, r in list(self.affix.sfx.values())
                + list(self.affix.pfx.values()))
        deep = self.affix._rule_count <= 6000
        forms = [w, w.lower(), w.capitalize()] \
            if self.lang not in ("bn", "hi") else [w]
        for word in forms:
            for kind in ("SFX", "PFX"):
                for root, flag, rule in self._undo(word, kind):
                    if self._root_ok(root, flag, rule):
                        return True
                    if not deep:
                        continue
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
        if self.lang == "en" and _en_pattern_repairs(w.lower(),
                                                     self):
            # Orthographic-rule violation (runing, carryed,
            # makeing, acceptible): the suffix heuristic must
            # not wave it through as known.
            return False
        if self.lang == "hi" and w in HI_KNOWN_MISSPELLINGS:
            return False
        if (self.lang == "bn" and w in BN_COMMON) \
                or (self.lang == "en" and w.lower() in EN_COMMON) \
                or (self.lang == "hi" and w in HI_COMMON):
            return True
        cands = [w, w.lower(), w.capitalize(), w.title()] \
            if self.lang not in ("bn", "hi") else [w]
        for c in cands:
            if c in self.words or c.lower() in self.personal \
                    or c in self.extra or c.lower() in self.extra:
                return True
        if not self.strict:
            # Cheap suffix heuristic first (also keeps suggest()'s
            # many known() probes fast); affix rules after.
            low = w.lower()
            for suf in self._suffixes():
                if low.endswith(suf) and len(low) > len(suf) + 1:
                    stem = low[: -len(suf)]
                    # Verb endings need a real stem (আসবে, not
                    # আ+বে); possessive র attaches to vowel-final
                    # stems (আমার, বাবার), not consonant stems
                    # (পাবর is a typo, not পাব+র).
                    if self.lang == "bn" and suf in (
                            "বো", "বে", "বেন", "ছি", "ছে", "ছেন",
                            "লাম", "লেন", "তাম", "তেন") \
                            and len(stem) < 2:
                        continue
                    if self.lang == "bn" and suf == "র" and stem \
                            and stem[-1] not in \
                            "ািীুূৃেৈোৌঅআইঈউঊএঐওঔ\u09df":
                        continue
                    # English derivational suffixes need a stem of
                    # 3+ letters (loer/soer are typos, not lo+er).
                    if self.lang == "en" and suf in (
                            "s", "es", "er", "est", "ly") \
                            and len(stem) < 3:
                        continue
                    # Heuristic-only forms must be corpus-attested
                    # (bn: হেমো/খোদো/বাজোর are typos the suffix
                    # strip waved through; correct inflections
                    # are in bn_freq or generated by .aff rules,
                    # which are still checked after this). English:
                    # stem must be a reasonably common word
                    # (cass/lonly/dixer stems cas/lon/dix are not).
                    if self.lang == "bn" and self.freq_rank \
                            and suf in BN_AMBIG_SUFFIXES \
                            and w not in self.freq_rank \
                            and stem not in BN_COMMON \
                            and not (suf == "র" and (
                                stem in self.words
                                or stem in self.extra
                                or stem in self.personal
                                or (self.known(stem) and not stem.endswith(
                                    tuple(_norm_bn(s) for s in (
                                        "এর", "তে", "কে", "য়", "দের",
                                        "গুলো", "গুলি")))))):
                        # Possessive র on a direct-known vowel-final
                        # stem is regular grammar (ইন্দোনেশিয়ার,
                        # উপজেলার, মির্জার) even when the inflected
                        # form is absent from the frequency corpus;
                        # the corpus guard stays for ো and for
                        # stems that are not themselves known.
                        continue
                    if self.lang == "en" and self.freq_rank \
                            and suf in ("s", "es", "er", "est",
                                        "ly", "ed", "ing") \
                            and stem not in self.extra \
                            and stem not in EN_COMMON \
                            and min(self.freq_rank.get(stem, 99999),
                                    self.freq_rank.get(
                                        stem + "e", 99999)) > 15000 \
                            and not (len(stem) >= 5 and (
                                stem in self.words
                                or stem + "e" in self.words)):
                        # Round 3: a long direct-known stem takes
                        # regular suffixes however rare it is
                        # (anteriorly, clades, usurpations,
                        # psychometrics, onwards); the guard
                        # stays for short stems (cass, lonly).
                        continue
                    stems = [stem, stem + "e",
                             stem.capitalize(),
                             stem.capitalize() + "e"] \
                        if self.lang == "en" else [stem]
                    if self.lang == "en" and suf == "ies":
                        stems.append(stem + "y")
                    if any(s in self.words or s in self.personal
                           or s in BN_COMMON or s in HI_COMMON
                           or s in self.extra
                           for s in stems):
                        return True
            if self.lang == "bn":
                _direct = lambda x: (x in self.words or x in BN_COMMON
                                     or x in self.extra
                                     or x in self.personal)
                # Emphatic ও/ই stacked on an inflected form:
                # দশকেরও, দেশেও, বাড়িতেই (base must itself be a
                # known inflected form, not just any stem).
                if len(w) >= 5 and w[-1] in "ওই" and self.known(w[:-1]) \
                        and w[:-1].endswith(tuple(
                            _norm_bn(s) for s in (
                                "এর", "তে", "য়", "কে", "দের", "গুলো",
                                "গুলি", "টা", "টি", "রা", "ে", "র"))):
                    return True
                # Adjectival য়ীয়/ীয় derivation from a known stem:
                # স্পেনীয় (স্পেন+ীয়), কলম্বীয় (কলম্বিয়া+ীয়),
                # উসমানীয়, কোষীয়. Stem may lose its final া/ি.
                if len(w) >= 5 and w.endswith("\u09df") \
                        and w[-2] == "ী":
                    _st = w[:-2]
                    if _direct(_st) or _direct(_st + "া") \
                            or _direct(_st + "ি"):
                        return True
                # Possessive র on a derived/known stem:
                # গোলদাতার (গোলদাতা+র), স্বাদুপানির. Stem must
                # itself be known and not already বিভক্তি-final
                # (স্কুলেরর must stay flagged).
                if w.endswith("র") and len(w) > 4 \
                        and w[-2] in "ািীুূৃেৈোৌ\u09df" \
                        and self.known(w[:-1]) \
                        and not w[:-1].endswith(tuple(
                            _norm_bn(s) for s in (
                                "এর", "তে", "কে", "য়", "দের",
                                "গুলো", "গুলি"))):
                    return True
                # Demonym িয়ান derivation: ইন্দোনেশিয়ান,
                # কোরিয়ান (stem + য়া is the country name).
                if w.endswith(_norm_bn("য়ান")) and len(w) > 7:
                    _st = w[:-3]
                    if _direct(_st) or _direct(_st + _norm_bn("য়া")) \
                            or _direct(_st + "া"):
                        return True
                # Abstract তা/ত্ব on a known stem: নিষ্পাপতা,
                # পেশাদারত্ব (stem direct-known or common).
                for _suf in ("ত্ব", "তা"):
                    if w.endswith(_suf) and len(w) > len(_suf) + 3:
                        _st = w[: -len(_suf)]
                        if _direct(_st) or self.freq_rank.get(
                                _st, 99999) < 15000:
                            return True
                # ি-adjective from a taught stem: ইসলামি
                # (ইসলাম in extra). Restricted to extra/common
                # stems so স্কুলি-type typos stay flagged.
                if w.endswith("ি") and len(w) >= 5 and (
                        w[:-1] in self.extra
                        or w[:-1] in BN_COMMON):
                    return True
                # Bengali-script acronym: a sequence of English
                # letter names (এলটিটিই = এল+টি+টি+ই, জিবিই,
                # সিভি), optionally + বিভক্তি (এফজিএমের).
                _core = w
                for _suf in ("এর", "তে", "কে", "র", "ে"):
                    _suf = _norm_bn(_suf)
                    if _core.endswith(_suf) and len(_core) > len(_suf) + 3:
                        _core = _core[: -len(_suf)]
                        break
                _letters = {_norm_bn(x) for x in (
                    "এ", "বি", "সি", "ডি", "ই", "এফ", "জি", "এইচ",
                    "আই", "জে", "কে", "এল", "এম", "এন", "ও", "পি", "আর",
                    "কিউ", "আর", "এস", "টি", "ইউ", "ভি", "ডব্লিউ",
                    "এক্স", "ওয়াই", "জেড")}
                for _cand_core in {_core, w}:
                    _reach = {0}
                    for _i in range(len(_cand_core)):
                        if _i in _reach:
                            for _ln in _letters:
                                if _cand_core.startswith(_ln, _i):
                                    _reach.add(_i + len(_ln))
                    if len(_cand_core) >= 4 and \
                            len(_cand_core) in _reach:
                        return True
                # Compound second members (প্রত্যয়/সমাস): stem is a
                # known/common word — সরবরাহকারী, কফিভিত্তিক,
                # হাতাবিহীন, দেশসমূহ, গোলদাতা.
                for _suf in ("কারী", "কারিণী", "কেন্দ্রিক", "ভিত্তিক",
                             "সংক্রান্ত", "মুখী", "প্রবণ", "পূর্ণ",
                             "হীন", "যুক্ত", "বিহীন", "ময়", "দার",
                             "ওয়ালা", "বাজ", "খোর", "গিরি", "পনা",
                             "সমূহ", "দাতা", "বাহী", "ধারী", "শালী"):
                    _suf = _norm_bn(_suf)
                    if w.endswith(_suf) and len(w) > len(_suf) + 2:
                        _st = w[:-len(_suf)]
                        if _direct(_st) or self.freq_rank.get(
                                _st, 99999) < 20000:
                            return True
            if self.lang == "en":
                # British spellings derived from the US dictionary
                # form (Bangladesh follows British English):
                # authorised->authorized, catalogue->catalog,
                # analyse->analyze. Direct-known US form required,
                # so misspellings (membre, starre) stay flagged.
                _lw = w.lower()
                for _a, _b in (("isations", "izations"),
                               ("isation", "ization"),
                               ("ised", "ized"), ("ising", "izing"),
                               ("ise", "ize"), ("ysed", "yzed"),
                               ("yse", "yze"), ("ogues", "ogs"),
                               ("ogue", "og"),
                               # demeanour->demeanor, honour-type
                               ("ours", "ors"), ("our", "or")):
                    if _lw.endswith(_a) and len(_lw) > len(_a) + 2:
                        _us = _lw[:-len(_a)] + _b
                        if _us in self.words or _us in self.extra \
                                or self.known(_us):
                            # synthesised: synthesized is itself
                            # only suffix-known, not a .dic root.
                            return True
                # British double-l: travelled/travelling from
                # traveled/traveling (single-l form must be known).
                for _suf in ("lling", "lled", "ller", "llers"):
                    if _lw.endswith(_suf) and len(_lw) > len(_suf) + 2:
                        _us = _lw[:-len(_suf)] + "l" + _suf[2:]
                        if _us in self.words or _us in self.extra \
                                or self.known(_us):
                            return True
            if self.lang == "bn" and len(w) >= 7:
                # Compound (সমাস): অর্ধবার্ষিক = অর্ধ+বার্ষিক,
                # নির্দেশক্রমে = নির্দেশ+ক্রমে — both parts known
                # words, so the compound is not a spelling error.
                for i in range(4, len(w) - 3):
                    a, b = w[:i], w[i:]
                    # Both parts substantial (পরি+ক্ষার must not make
                    # the typo পরিক্ষার "known").
                    if len(b) >= 4 and \
                            (a in self.words or a in BN_COMMON
                             or a in self.extra
                             or a in BN_VARIANTS) and \
                            (b in self.words or b in BN_COMMON
                             or b in self.extra or b in BN_VARIANTS
                             # Second member inflected/derived but
                             # corpus-common: সরকারব্যবস্থার =
                             # সরকার + ব্যবস্থার, মধ্যমাঠের.
                             or (self.freq_rank.get(b, 99999) < 25000
                                 and self.known(b))):
                        return True
                # Shorter first member (ডানহাতি = ডান+হাতি,
                # শেষভাগ = শেষ+ভাগ): both parts direct-known AND
                # corpus-common, first part not a prefix (পরি+ক্ষার
                # must not rescue the typo পরিক্ষার). Measured on
                # DEV sentences: rescues correct compounds, no
                # planted typo became known.
                a, b = w[:3], w[3:]
                if len(b) >= 4 and a not in (
                        "পরি", "অপ", "উপ", "নি", "বি", "সু", "কু",
                        "প্র", "অনু", "অভি", "প্রতি", "অধি", "অতি",
                        "নির") \
                        and (a in self.words or a in BN_COMMON
                             or a in self.extra) \
                        and (b in self.words or b in BN_COMMON
                             or b in self.extra
                             # Inflected second member: শেষভাগে
                             # = শেষ + ভাগে (known + attested).
                             or (self.known(b)
                                 and self.freq_rank.get(
                                     b, 99999) < 25000)) \
                        and self.freq_rank.get(a, 99999) < 25000 \
                        and self.freq_rank.get(b, 99999) < 25000:
                    return True
        if self.lang == "hi" and ("ँ" in w or "ं" in w):
            # Anusvara/chandrabindu variants both standard in
            # many words (जाऊँगा/जाऊंगा, हँसी/हंसी): never flag.
            for var in (w.replace("ँ", "ं"), w.replace("ं", "ँ")):
                if var != w and (var in self.words
                                 or var in self.extra
                                 or var in HI_COMMON
                                 or self._affix_known(var)):
                    return True
        if self._affix_known(w):
            return True
        return False

    def _root_known(self, c: str) -> bool:
        """Dictionary-root known (word/common/personal, or বিভক্তি
        suffix on a dictionary root). Stricter + far cheaper than
        known() for filtering suggestion candidates: full known()
        let nonsense compounds (ছ্যাবহার) outrank ব্যবহার and made
        suggest() take seconds (physical test 2026-12-21)."""
        if c in self.words or c in BN_COMMON or c in self.personal \
                or c in self.extra:
            return True
        for suf in BN_SUFFIXES:
            if c.endswith(suf) and len(c) > len(suf) + 1:
                stem = c[: -len(suf)]
                if stem in self.words or stem in BN_COMMON or stem in self.extra:
                    return True
        return False

    def _attested(self, c: str) -> bool:
        """Corpus-attested form (freq list): inflected correct forms
        (টিভিতে, আমেরিকার, things, makes) that are not dictionary
        roots. Candidate admission only; known misspellings are
        filtered later and never suggested."""
        if self.freq_rank.get(c, 10 ** 9) >= 30000:
            return False
        # Bengali subtitle corpus contains misspellings (খারপ,
        # টিভিঃ): attested alone is not enough, the form must also
        # be a known word/inflection. English inflections (things,
        # makes) are likewise known via suffix stripping.
        return self.known(c)

    def _deletion_candidates(self, low: str) -> list[str]:
        """SymSpell-style deletion index over attested/taught forms:
        finds edit-distance<=2 candidates (incl. inflected forms)
        that one-edit generation over the raw .dic misses, without
        the quadratic two-edit search. Lazy-built, ~30k forms."""
        if self._deletion_index is None:
            common = {"en": EN_COMMON, "hi": HI_COMMON,
                      "bn": BN_COMMON}.get(self.lang, set())
            vocab = sorted(
                w for w in set(self.freq_rank) | self.extra | common
                if len(w) >= 3)
            pairs = []
            for wi, w in enumerate(vocab):
                for i in range(len(w)):
                    pairs.append(
                        ((w[:i] + w[i + 1:]).encode("utf-8"), wi))
            self._deletion_index = _PackedIndex(
                vocab, pairs, pack_words=True)
        idx = self._deletion_index
        found: set[str] = set(idx.get(low))
        for i in range(len(low)):
            d = low[:i] + low[i + 1:]
            found.update(idx.get(d))
            if d in self.freq_rank or d in self.extra:
                found.add(d)
        # known() filter: freq corpus contains names/misspellings
        # (ritter) that must never be suggested (robustness rule).
        return [c for c in found if c != low
                and abs(len(c) - len(low)) <= 2
                and _damerau(low, c) <= 2 and self.known(c)]

    def suggest(self, w: str, limit: int = 5,
                prev_word: str | None = None,
                next_word: str | None = None) -> list[str]:
        if self.lang == "bn":
            w = _norm_bn(w)
            prev_word = _norm_bn(prev_word) if prev_word else None
            next_word = _norm_bn(next_word) if next_word else None
        key = w.lower() if self.lang == "en" else w
        if prev_word or next_word:
            key = f"{key}|{prev_word or ''}|{next_word or ''}"
        if key in self._suggest_cache:
            return list(self._suggest_cache[key][:limit])
        out = self._suggest_uncached(w, limit, prev_word, next_word)
        if len(self._suggest_cache) < 5000:
            self._suggest_cache[key] = list(out)
        return out

    def _context_adjust(self, cand: str, prev_word, next_word) -> float:
        """Negative = better. Curated collocations + pronoun-verb
        agreement; only re-orders suggestions, never creates flags."""
        adj = 0.0
        if self.bigrams and " " not in cand:
            import math as _m
            _pw = (prev_word or "").lower() if self.lang == "en" else prev_word
            _nw = (next_word or "").lower() if self.lang == "en" else next_word
            for _pair in ((_pw, cand), (cand, _nw)):
                _c = self.bigrams.get(_pair, 0) if _pair[0] and _pair[1] else 0
                if _c:
                    adj -= min(0.95, 0.30 + 0.22 * _m.log10(_c + 1))
        if self.lang == "en":
            prev = (prev_word or "").lower()
            if prev in ("a", "an"):
                if cand.endswith("s") and not cand.endswith("ss"):
                    adj += 0.4  # a students -> student
                vowel = cand[:1] in "aeiou"
                if (prev == "a") == vowel:
                    adj += 0.35  # a apple / an book
            if prev in ("to", "will", "would", "can", "could",
                        "should", "must", "may", "might", "shall"):
                if cand.endswith(("ing", "ed")) or (
                        cand.endswith("s")
                        and not cand.endswith("ss")):
                    adj += 0.4  # to goes/going -> go
                if cand in _EN_BASE_VERBS:
                    adj -= 0.45  # can tae -> take, not tea
            if prev in ("i", "you", "we", "they"):
                if cand.endswith("s") and not cand.endswith("ss"):
                    adj += 0.3  # I thinks -> think
            if prev in ("he", "she", "it"):
                if cand.endswith("s"):
                    adj -= 0.3  # he go -> goes
            return adj
        if self.lang != "bn":
            return adj
        # Bengali pattern context (2026-12-21): infinitive before
        # হবে/পারে/চাই, noun after demonstrative/possessive and
        # before postpositions. Re-ranks only.
        _verb_end = ("ছি", "ছে", "ছো", "ছেন", "লাম", "লেন",
                     "বো", "বেন", "তাম", "তেন")
        _verb_end = tuple(_norm_bn(e) for e in _verb_end)
        if next_word in {_norm_bn(x) for x in (
                "হবে", "পারে", "চাই", "পারি", "পারেন", "পারো",
                "হয়েছে", "উচিত")}:
            if cand.endswith(_norm_bn("তে")):
                adj -= 0.5
        if prev_word in {_norm_bn(x) for x in (
                "এই", "সেই", "কোন", "কোনো", "একটি", "একটা",
                "আমার", "তোমার", "আপনার", "তার", "তাদের",
                "আমাদের")}:
            if cand.endswith(_verb_end):
                adj += 0.4
            # Round 19: after possessive/demonstrative a noun
            # is expected, not a ো-particle form (আমাদের সেত
            # -> সেতু, not সেতো; সে তো stays a separate word).
            if cand.endswith("ো") and cand not in {
                    _norm_bn(x) for x in (
                        "ভালো", "বড়ো", "ছোটো", "কালো",
                        "সাদা", "লাল", "নতুন", "পুরনো")}:
                adj += 0.45
        if next_word in {_norm_bn(x) for x in (
                "থেকে", "জন্য", "সাথে", "দিয়ে", "কাছে", "পরে",
                "আগে", "মধ্যে", "উপরে", "নিচে", "ভিতরে",
                "বাইরে", "দিকে")}:
            if cand.endswith(_verb_end):
                adj += 0.4
        if prev_word and (prev_word, cand) in BN_COLLOCATIONS:
            adj -= 0.8
        if next_word and (cand, next_word) in BN_COLLOCATIONS:
            adj -= 0.8
        if prev_word in BN_PERSON_ENDINGS and " " not in cand:
            mine = BN_PERSON_ENDINGS[prev_word]
            if any(cand.endswith(e) for e in mine):
                adj -= 0.35
            elif any(cand.endswith(e)
                     for p, ends in BN_PERSON_ENDINGS.items()
                     if p != prev_word for e in ends
                     if e not in mine):
                adj += 0.35
        return adj

    def _phonetic_candidates(self, low: str) -> list[str]:
        if self._phonetic_index is None:
            vocab = sorted(
                w for w in self.words | self.extra | BN_COMMON
                if len(w) >= 3)
            pairs = [(_bn_phonetic_key(w).encode("utf-8"), wi)
                     for wi, w in enumerate(vocab)]
            # pack_words: vocab strings are decoded fresh from
            # the blob-packed _PackedFlags; retaining them as a
            # list would hand back the round-4 RAM win.
            self._phonetic_index = _PackedIndex(
                vocab, pairs, pack_words=True)
        return [c for c in self._phonetic_index.get(
            _bn_phonetic_key(low))
            if c != low and _bn_cost(low, c) <= 1.6]

    def _suggest_uncached(self, w: str, limit: int = 5,
                          prev_word=None, next_word=None) -> list[str]:
        low = w.lower() if self.lang == "en" else w
        common = {"en": EN_COMMON, "hi": HI_COMMON,
                  "bn": BN_COMMON}.get(self.lang, set())
        priority: list[str] = []
        priority_bonus: dict[str, float] = {}
        if self.lang == "hi":
            # Hindi confusable swaps (ि/ी, ं/ँ, nukta, श/स...).
            for a, b in (("ि", "ी"), ("ु", "ू"), ("े", "ै"),
                         ("ो", "ौ"), ("ं", "ँ"), ("श", "स"),
                         ("ष", "स"), ("ण", "न"), ("ड़", "ड"),
                         ("ढ़", "ढ"), ("ज़", "ज"), ("फ़", "फ")):
                for src, dst in ((a, b), (b, a)):
                    start = 0
                    while True:
                        i = low.find(src, start)
                        if i < 0:
                            break
                        cand = low[:i] + dst + low[i + len(src):]
                        if cand != low and (cand in self.words
                                            or cand in HI_COMMON
                                            or cand in self.extra
                                            or self.known(cand)):
                            priority.append(cand)
                        start = i + len(src)
            for i in range(len(low) - 1):
                cand = low[:i] + low[i + 1] + low[i] + low[i + 2:]
                if cand != low and (cand in self.words
                                    or cand in HI_COMMON
                                    or self.known(cand)):
                    priority.append(cand)
        if self.lang == "bn":
            # 1) Confusable-letter swaps (ণ/ন, ষ/স/শ, ি/ী, ু/ূ...):
            # the classic Bengali typo. কারনে->কারণে, পরিক্ষা->পরীক্ষা.
            swaps = (("ণ", "ন"), ("ষ", "স"), ("শ", "স"), ("ষ", "শ"),
                     ("ি", "ী"), ("ু", "ূ"), ("ে", "ৈ"), ("ো", "ৌ"),
                     ("ড়", "র"), ("য়", "য"), ("ৎ", "ত"), ("ং", "ঙ"),
                     ("জ", "য"), ("ব", "ভ"))
            for a, b in swaps:
                for src, dst in ((a, b), (b, a)):
                    start = 0
                    while True:
                        i = low.find(src, start)
                        if i < 0:
                            break
                        cand = low[:i] + dst + low[i + len(src):]
                        if cand != low and (self._root_known(cand)
                                            or self._attested(cand)
                                            or self.known(cand)):
                            priority.append(cand)
                        start = i + len(src)
            # 1a) Adjacent transposition / stray nukta:
            # পউকূলরক্ষী -> উপকূলরক্ষী, মুক্তিপ্রা্পত ->
            # মুক্তিপ্রাপ্ত, কারখানা় -> কারখানায়-type repairs.
            for i in range(len(low) - 1):
                cand = low[:i] + low[i + 1] + low[i] + low[i + 2:]
                if cand != low and (self._root_known(cand)
                                    or self._attested(cand)
                                    or self.known(cand)):
                    priority.append(cand)
            if "\u09bc" in low:
                cand = low.replace("\u09bc", "")
                if self._root_known(cand) or self._attested(cand) \
                        or self.known(cand):
                    priority.append(cand)
            # 1b) Missing conjunct (যুক্তাক্ষর): কতৃপক্ষ -> কর্তৃপক্ষ
            # (insert র্), also generic virama insertion before a
            # consonant. Dictionary-root candidates only.
            for i in range(1, len(low)):
                for ins in ("র্", "্"):
                    cand = low[:i] + ins + low[i:]
                    if self._root_known(cand) or self._attested(cand):
                        priority.append(cand)
            # 1c) Missing doubled conjunct: পিজা -> পিজ্জা,
            # বাচা -> বাচ্চা. Direct-root candidates only.
            for i, ch in enumerate(low):
                if ch in "কখগঘঙচছজঝটঠডঢণতথদধনপফবভমযরলশষসহড়ঢ়য়":
                    cand = low[:i + 1] + "্" + ch + low[i + 1:]
                    if cand in self.words or cand in BN_COMMON \
                            or cand in self.extra:
                        priority.append(cand)
                        # পিজা->পিজ্জা must beat পিঁজা (rare dic word
                        # one cheap ঁ away).
                        priority_bonus[cand] = -2.4
            # 2) Suffix-aware: strip বিভক্তি, fix the stem, reattach.
            # বাংলাদেসের -> বাংলাদেশ+এর, পরিক্ষার -> পরীক্ষা+র. Without
            # this, inflected typos got no/wrong suggestions because
            # the correct inflected form is not a dictionary root.
            for suf in sorted(BN_SUFFIXES, key=len, reverse=True):
                if low.endswith(suf) and len(low) > len(suf) + 2:
                    stem = low[: -len(suf)]
                    if not self.known(stem):
                        for s in self._suggest_uncached(stem, limit):
                            priority.append(s + suf)
                    break
            # 2a) Loanword plural স: শ্টুডিওস -> স্টুডিও + স.
            if low.endswith("স") and len(low) > 4 \
                    and not self.known(low[:-1]):
                for s_ in self._suggest_uncached(low[:-1], limit):
                    if " " not in s_:
                        priority.append(s_ + "স")
            # 2b) Phonetic-key candidates: multi-confusion typos
            # (ণ+ষ+ী wrong at once) that one-edit generation misses.
            for _pc in self._phonetic_candidates(low):
                if _pc in priority:
                    continue  # already a swap/suffix candidate
                priority.append(_pc)
                # Phonetic-only candidates get a smaller bonus:
                # পরবর্ত -> পরবর্তী must beat phonetic প্রবর্ত.
                priority_bonus.setdefault(_pc, -0.25)
            # 2c) Split candidates: যাবোনা-type joined words where
            # both halves are known words (যাব + না). Guarded: both
            # parts direct-known, second part a common particle/
            # verb ending word, so random splits don't appear.
            _split_seconds = {"না", "নি", "তো",
                              "হবে", "হয়", "করে", "গেছে", "আছে"}
            _split_seconds = {_norm_bn(x) for x in _split_seconds}
            for i in range(2, len(low) - 1):
                a, b = low[:i], low[i:]
                # First part must look like a verb form
                # (যাব/যাবে/হবে না): প্রতিষ্ঠান -> প্রতিষ্ঠ না
                # and শ্রমিক -> শ্রম কি were false splits that
                # outranked the real fix (round 3 measure).
                if b in _split_seconds and (
                        a in self.words or a in BN_COMMON
                        or a in self.extra) and (
                        b not in ("না", "নি") or a.endswith(tuple(
                            _norm_bn(e) for e in (
                                "ব", "বে", "বো", "বেন", "ছি", "ছে",
                                "ছেন", "তে", "লাম", "লেন", "য়", "ই",
                                "হবে", "আছে", "গেছে")))):
                    if a.endswith("ো") and (
                            a[:-1] in self.words
                            or a[:-1] in BN_COMMON
                            or a[:-1] in self.extra):
                        a = a[:-1]  # যাবো না -> যাব না (প্রমিত)
                    priority.append(a + " " + b)
        if self.lang == "bn":
            for _ri18, _rep in enumerate(
                    _bn_pattern_repairs(low, self)):
                if _rep not in priority:
                    priority.append(_rep)
                # Round 18: insertion repairs (নাদি) get a
                # weaker bonus than other pattern repairs
                # (ক্ষমা/সভ্য/কৃষি), which must beat frequent
                # edit neighbours.
                _it18 = iter(_rep)
                _ins18 = len(_rep) == len(low) + 1 and all(
                    ch in _it18 for ch in low)
                priority_bonus[_rep] = min(
                    priority_bonus.get(_rep, 0.0),
                    (-0.7 if _ins18 else -3.5)
                    - (0.4 if _ri18 == 0 else 0.0))
        if self.lang == "en":
            for _rep in _en_pattern_repairs(low, self,
                                            flagging=False):
                if _rep not in priority:
                    priority.append(_rep)
                    priority_bonus[_rep] = -1.6
        _transp = [low[:i] + low[i + 1] + low[i] + low[i + 2:]
                   for i in range(len(low) - 1)] \
            if self.lang == "en" else []
        if self.lang in ("bn", "en", "hi"):
            cands = [c for c in list(_edits1(low, self.alphabet))
                     + _transp
                     if c in self.words or c in common
                     or c in self.extra or self._attested(c)
                     or (self.lang == "bn" and self._root_known(c))
                     or (self.lang != "bn" and self.known(c))]
        else:
            # Generic pack: direct dictionary admission first;
            # affix-known admission only for same-prefix
            # candidates (full known() over every edit is far too
            # slow with large European affix tables).
            cands = [c for c in _edits1(low, self.alphabet)
                     if c in self.words or c in self.extra
                     or (c[:2] == low[:2] and self.known(c))]
        # Deletion-index candidates (distance<=2, attested forms):
        # rescues inflected targets and empty-suggestion cases.
        for _dc in self._deletion_candidates(low):
            if _dc not in cands:
                cands.append(_dc)
        if not cands and not priority and len(low) <= 10:
            # Two-edit search is quadratic in alphabet size; cap the
            # length so a long unknown word can never hang the panel.
            seen: set[str] = set()
            for e in _edits1(low, self.alphabet):
                for c in _edits1(e, self.alphabet):
                    if c in self.words or c in self.extra or c in common:
                        seen.add(c)
            cands = list(seen)
        # Rank: Damerau-Levenshtein distance first (transposition
        # = 1, so "teh"->"the"), then real corpus frequency rank
        # (bn_freq/en_freq, 30k words; measured 2026-12-21: Bengali
        # deletion-typo top-1 was only ~14% without it), then a
        # boost for undoing a doubled letter (writter->writer),
        # then length closeness, then alpha. Curated common words
        # get a strong rank even if absent from the freq list.
        def _rank(c: str) -> int:
            # Curated common/extra words are deliberately taught:
            # cap their rank so মবাইল->মোবাইল beats মাইল.
            if c in common:
                return min(self.freq_rank.get(c, 50), 50)
            if c in self.extra:
                # Taught words use their real corpus rank when
                # they have one (name entries like মিনা/তামিম in
                # bn_extra must not outrank common words on an
                # artificial cap); absent from corpus -> 4000.
                return self.freq_rank.get(c, 12000)
            if c in self.freq_rank:
                return self.freq_rank[c]
            if self.lang == "bn":
                # Inflected form absent from corpus: rank by its
                # stem (আর্থিকভাবে via আর্থিক beats nonsense
                # আর্থলিভাবে via rare আর্থলি, measured 2026-12-21).
                best = 10 ** 9
                for suf in BN_SUFFIXES:
                    if c.endswith(suf) and len(c) > len(suf) + 1:
                        stem = c[: -len(suf)]
                        if stem in self.freq_rank:
                            best = min(best,
                                       self.freq_rank[stem] + 8000)
                return best
            return 10 ** 9

        def _morph_attested(c: str) -> bool:
            # Round 19: stem + real বিভক্তি (নাটক+টি, মিছিল+ে,
            # ছাত্র+রা) is a real inflected form even when the
            # exact form is absent from the 30k frequency list;
            # it must not eat the unattested-candidate penalties
            # that let নাটকে/মিলে/ছাত্রের outrank the truncation
            # repair. Stem must itself be attested/common.
            if self.lang != "bn":
                return False
            for suf in ("গুলোকে", "গুলোর", "গুলোতে", "গুলো",
                        "গুলিকে", "গুলির", "গুলি", "দেরকে",
                        "দের", "টাকে", "টার", "টা", "টিকে",
                        "টির", "টিতে", "টি", "তে", "কে",
                        "এর", "রা", "য়", "ে", "র"):
                s = _norm_bn(suf)
                if c.endswith(s) and len(c) > len(s) + 1:
                    stem = c[:-len(s)]
                    # Stem-final shape must fit the suffix:
                    # একসঙ্গেকে/কারাে are nonsense, not
                    # inflections (test_bn_check round 19).
                    if suf in ("কে", "তে", "এর", "দের",
                               "দেরকে") and stem.endswith(
                            ("ে", "ো", "ৈ", "ৌ")):
                        continue
                    if suf == "ে" and stem.endswith(
                            ("া", "ি", "ী", "ু", "ূ", "ে",
                             "ো", "ৈ", "ৌ")):
                        continue
                    if suf == "য়" and not stem.endswith(
                            ("া", "ি", "ী", "ু", "ূ", "ে",
                             "ো", "য়")):
                        continue
                    if stem in common or stem in self.extra \
                            or stem in self.words \
                            or self.freq_rank.get(stem, 99999) \
                            < 25000:
                        return True
            return False

        def _undoubled(c: str) -> bool:
            return any(low[i] == low[i + 1]
                       and c == low[:i] + low[i + 1:]
                       for i in range(len(low) - 1))

        # Typo-model priors (measured 2026-12-21 on synthetic
        # dev probe, 500 typos): a missing letter (candidate is a
        # supersequence of the typo), a vowel-only error (same
        # consonant skeleton) and an adjacent transposition are
        # far more likely than a shorter unrelated common word
        # winning on frequency alone (রাক্ষ->রাক্ষস not রক্ষ,
        # alet->alert not let, borb->barb not born). First-letter
        # changes are rare in real typos.
        def _subseq(a: str, b: str) -> bool:
            it = iter(b)
            return all(ch in it for ch in a)

        def _skeleton(s: str) -> str:
            if self.lang == "bn":
                return "".join(ch for ch in s
                               if ch not in "ািীুূৃেৈোৌঁংঃ্")
            if self.lang == "hi":
                return "".join(ch for ch in s
                               if ch not in "ािीुूृेैोौँंः्")
            return "".join(ch for ch in s if ch not in "aeiou")

        def _transposed(c: str) -> bool:
            return len(c) == len(low) and any(
                c == low[:i] + low[i + 1] + low[i] + low[i + 2:]
                for i in range(len(low) - 1))

        _kb_rows = ("qwertyuiop", "asdfghjkl", "zxcvbnm")

        def _kb_adjacent(c: str) -> bool:
            if len(c) != len(low):
                return False
            diff = [(a, b) for a, b in zip(low, c) if a != b]
            if len(diff) != 1:
                return False
            a, b = diff[0]
            return any(a in row and b in row
                       and abs(row.index(a) - row.index(b)) == 1
                       for row in _kb_rows)

        import math as _math
        _prio = set(priority)

        def _score(c: str) -> float:
            r = min(_rank(c), 30000)
            # Swap/suffix priority is weaker for rare/name
            # candidates (মোসি->মাসি, not the name মোশি).
            bonus = priority_bonus.get(
                c, (-0.8 if (r < 10000 and (c in self.freq_rank
                        or c in common or c in self.extra)) else -0.05)
                if c in _prio else 0.0)
            if " " in c:
                return 0.85 + bonus + 0.16 * _math.log10(60)
            if self.lang in ("bn", "hi"):
                _cost = _bn_cost if self.lang == "bn" else _hi_cost
                s = (_damerau(low, c) + 0.55 * _cost(low, c)
                     + 0.42 * _math.log10(r + 10) + bonus
                     + self._context_adjust(c, prev_word,
                                            next_word))
                if c not in self.words and c not in common \
                        and c not in self.extra \
                        and self.freq_rank.get(c, 10 ** 9) >= 30000 \
                        and not _morph_attested(c):
                    # Unattested inflected form (কারেনে, ভরিতে,
                    # গুডছেন, উচ্চাকাঙ্ক্ষাএ): may rescue empty
                    # suggestions but must not outrank a real
                    # attested/direct word (round 3: 0.30 was
                    # not enough). Round 19: stem+বিভক্তি forms
                    # (নাটকটি) are exempt via _morph_attested.
                    s += 0.90
                if c[:1] != low[:1] and frozenset(
                        (c[:1], low[:1])) not in (
                        _BN_CHEAP_PAIRS if self.lang == "bn"
                        else _HI_CHEAP_PAIRS) \
                        and not _transposed(c):
                    s += 0.35
                if c.endswith(_norm_bn("টা")) and not \
                        low.endswith(_norm_bn("টা")):
                    s += 0.65  # নাটকট->নাটকটি, not নাটকটা
                if c.endswith(_norm_bn("টি")) and \
                        low.endswith("ট"):
                    s -= 0.50
                if len(c) == len(low) + 1 and _subseq(low, c) \
                        and any(ch in "ািীুূেো" for ch in c) \
                        and "ঁ" not in c and "ৎ" not in c:
                    s -= 0.35  # missing vowel sign is the
                    # commonest bn typo (মিছলে->মিছিলে)
                if len(c) == len(low) and c != low and \
                        _cost(low, c) <= 0.55:
                    s -= 0.35  # cheap confusable swap
                    # (রিক্সা->রিকশা, নদি->নদী)
                _ins20 = (len(c) == len(low) + 1 and any(
                    c[:i] + c[i + 1:] == low and c[i] == "ঁ"
                    for i in range(len(c)))) or (
                    len(c) == len(low) + 2 and any(
                        c[i:i + 2] == "র্"
                        and c[:i] + c[i + 2:] == low
                        for i in range(len(c) - 1)))
                if c not in self.freq_rank and \
                        c not in self.extra and c not in common \
                        and not _morph_attested(c) and not _ins20:
                    s += 1.00  # corpus-unattested candidate
                    # (সব্য/ক্রিপি/খিমা) must not beat an
                    # attested neighbour (সভ্য/কৃষি/ক্ষমা)

            else:
                s = (_damerau(low, c)
                     + 0.42 * _math.log10(r + 10) + bonus
                     + self._context_adjust(c, prev_word,
                                            next_word))
                if c[:1] != low[:1] and not _transposed(c):
                    s += 0.55
                if _kb_adjacent(c):
                    s -= 0.15
                if c == low + "e":
                    s -= 0.15
                # Suffix inventions (providless, olympus's for
                # providess/olympuss) must not outrank the plain
                # inflected form.
                if c.endswith(("less", "ness")) \
                        and not low.endswith(("less", "ness")):
                    s += 0.45
                if c.endswith("'s") and "'" not in low:
                    s += 0.35
                if c not in self.words and c not in common \
                        and c not in self.extra \
                        and self.freq_rank.get(c, 10 ** 9) >= 30000 \
                        and not any(
                            c.endswith(_s) and len(c) > len(_s) + 2
                            and (c[: -len(_s)] in self.words
                                 or c[: -len(_s)] + "e"
                                 in self.words)
                            for _s in ("ing", "ed", "es", "s",
                                       "ly", "er", "est")):
                    # hdqrses/molely/leers: suffix-invented,
                    # unattested — must not beat horses/model/less.
                    # Regular inflections (scaled) are exempt.
                    s += 0.55
            if self.lang == "bn":
                for _suf18 in ("তে", "টি", "টা", "কে", "এর",
                               "গুলো", "গুলি", "ে", "য়", "র"):
                    _s18 = _norm_bn(_suf18)
                    if low.endswith(_s18) and \
                            c.endswith(_s18):
                        s -= 0.30
                        break
                if len(c) == len(low) + 1 and _subseq(low, c):
                    _ins18 = [ch for ch in c if ch not in low]
                    if any(ch in "ািীুূেো" for ch in c):
                        s -= 0.20
            if self.lang == "en" and c not in self.words \
                    and c not in common and c not in self.extra \
                    and self.freq_rank.get(c, 10 ** 9) >= 30000:
                s += 0.30  # greating-type invention
            if len(c) == len(low) + 1 and _subseq(low, c):
                s -= 0.45 if self.lang == "bn" else 0.40
                if self.lang == "bn" and c.startswith(low) \
                        and c[-1] in "ািীুূেো":
                    # Round 19: pure truncation — typed word is
                    # the candidate minus its final vowel sign
                    # (নাটকট->নাটকটি, ছাত্রর->ছাত্ররা,
                    # তরকার->তরকারি). Strongest typo model;
                    # unconditional on rank (তরকারি rank 22228
                    # still lost to তারকার before).
                    s -= 0.45
                if self.lang == "bn" and c == low + "র" \
                        and r < 3000:
                    s -= 0.40  # শহ->শহর, বাজর->বাজার class
                if self.lang == "bn" and "্" in c \
                        and len(c) == len(low) + 1:
                    # Missing যুক্তাক্ষর between identical
                    # consonants: আবৃততি->আবৃত্তি.
                    _i19 = next((i for i in range(len(low))
                                 if c[:i] == low[:i]
                                 and c[i] == "্"), None)
                    if _i19 and 0 < _i19 < len(low) \
                            and low[_i19 - 1] == low[_i19]:
                        s -= 0.55
            if self.lang == "bn" and len(c) == len(low) + 1:
                # Round 20: omitted চন্দ্রবিন্দু (বাশের->বাঁশের)
                # is one cheap insertion; rank it above plain
                # substitutions (বাসের).
                _i20 = next((i for i in range(len(c))
                             if c[:i] + c[i + 1:] == low), None)
                if _i20 is not None and c[_i20] == "ঁ":
                    s -= 0.90
            if self.lang == "bn" and len(c) == len(low) + 2:
                # Round 20: omitted রেফ (কমচারী->কর্মচারী).
                _j20 = next((i for i in range(len(c) - 1)
                             if c[i:i + 2] == "র্"
                             and c[:i] + c[i + 2:] == low), None)
                if _j20 is not None:
                    s -= 1.60
            if len(c) == len(low) \
                    and _skeleton(c) == _skeleton(low) and c != low:
                s -= 0.25
            if _transposed(c):
                # English: fork/weed must not beat the common
                # from/were on transposition alone (round 3).
                s -= 0.15 if self.lang == "bn" else 0.35
            if _undoubled(c):
                s -= 0.5
            elif len(c) < len(low):
                # editions/buildings, কাজয->কাজে: the shorter
                # root/singular must not beat the same-length
                # inflected/plural form (round 3).
                s += 0.55 if self.lang == "en" else 0.40
            return s

        # Priority (confusable-swap / suffix-aware / phonetic /
        # split) and edit candidates compete in ONE scored list:
        # a priority candidate no longer automatically beats a
        # much better edit candidate (পরিশ্র->পরিশ্রম, not the
        # swap-generated পরিসর).
        _merged = list(dict.fromkeys(priority + cands))
        _merged.sort(key=lambda c: (_score(c), c))
        priority, cands = _merged, []
        _pre_filter = list(_merged)
        # Never suggest a known misspelling, even if the subtitle
        # frequency corpus contains it (হ্যা, কিন্ত, dont...).
        bad = {"bn": BN_KNOWN_MISSPELLINGS,
               "hi": HI_KNOWN_MISSPELLINGS}.get(
                   self.lang, EN_CONTRACTIONS)
        priority = [c for c in priority if c not in bad]
        cands = [c for c in cands if c not in bad]
        if self.lang == "bn":
            # Robustness (owner rule 2026-12-21: correction must be
            # the correct spelling): drop candidates that are only
            # "known" via suffix-stripping (ব্রহ্মপুত্রর, বিরিয়ানই)
            # unless the typed word itself ends with that suffix
            # (inflected typo -> inflected fix stays allowed).
            def _direct(c: str) -> bool:
                return c in self.words or c in common \
                    or c in self.extra or c in self.personal
            def _ok(c: str) -> bool:
                if " " in c:
                    return all(_direct(part) or part in BN_COMMON
                               for part in c.split())
                if _direct(c):
                    return True
                # Only real বিভক্তি suffixes: single vowel signs
                # (ে/ো) let nonsense like কারাে through as a
                # "suggestion" (robustness rule).
                _bibhokti = ("গুলোকে", "গুলোর", "গুলো", "দেরকে",
                             "দের", "টাকে", "টার", "টা", "টিকে",
                             "টির", "টি", "কে", "এর", "গণ",
                             "খানা", "খানি")
                _bibhokti = tuple(_norm_bn(x) for x in _bibhokti)
                if any(c.endswith(suf) and _direct(c[: -len(suf)])
                       and (low.endswith(suf)
                            or _bn_cost(low, c) <= 0.6)
                       for suf in _bibhokti
                       if len(c) > len(suf) + 1):
                    return True
                # Ambiguous endings (র/তে/য়/ে): only if the whole
                # inflected form is attested in the frequency
                # corpus (কারণে yes, কারাে/সরকারর no).
                if self.freq_rank.get(c, 10 ** 9) < 30000 \
                        and self.known(c):
                    return True
                # Known inflected form one edit from the typo
                # (ভবনটরি->ভবনটির, চরমপণ্থার->চরমপন্থার): these
                # were filtered out leaving NO suggestion at all
                # (measured 2026-12-21 on Wikipedia sentence
                # probe). Guard the nonsense pattern কারাে
                # (root ending া + ে) so robustness holds.
                # Round 19 truncated classifier: দরজট->দরজাটি,
                # খাতট->খাতাটি (stem-final া and টির ি both
                # dropped; distance 2 but a real standard form).
                if c.endswith(_norm_bn("টি")) \
                        and low.endswith("ট") \
                        and _direct(c[:-2]) \
                        and c[:-2][:-1] == low[:-1]:
                    return True
                if _damerau(low, c) <= 1 and self.known(c) \
                        and not (c.endswith(("ে", "ো"))
                                 and c[:-1].endswith(
                                     ("া", "ো", "ে", "ি", "ী"))):
                    return True
                return False
            priority = [c for c in priority if _ok(c)]
            cands = [c for c in cands if _ok(c)]
            # Drop inflected form when its root is also offered
            # (ব্রহ্মপুত্রর next to ব্রহ্মপুত্র is noise, not a fix).
            _all = set(priority) | set(cands)
            def _redundant(c: str) -> bool:
                # Drop only when the root is at least as close to
                # the typo as the inflected form: টিভিত->টিভিতে
                # (distance 1) must not be dropped just because
                # টিভি is also offered (measured 2026-12-21).
                if c.endswith(_norm_bn("টি")) \
                        and low.endswith("ট") \
                        and c[:-2][:-1] == low[:-1]:
                    return False  # দরজাটি is the fix, not noise
                return " " not in c and not _direct(c) and any(
                    c.endswith(suf) and c[: -len(suf)] in _all
                    and _damerau(low, c[: -len(suf)])
                    < _damerau(low, c)
                    for suf in BN_SUFFIXES if len(c) > len(suf) + 1)
            priority = [c for c in priority if not _redundant(c)]
            cands = [c for c in cands if not _redundant(c)]
        # Priority (confusable-swap / suffix-aware) candidates first,
        # de-duplicated, then the ranked edit candidates.
        out: list[str] = []
        for c in priority + cands:
            if c not in out and c != low:
                out.append(c)
        if not out:
            # Never leave a flagged word with no suggestion if a
            # known form was generated but filtered as redundant/
            # unattested (দাড়িেয় -> দাঁড়িয়ে).
            out = [c for c in _pre_filter
                   if c != low and c not in bad
                   and (" " in c or c in self.words
                        or c in common or c in self.extra
                        or self._attested(c))][:limit]
        out = [_norm_bn(c) if self.lang == "bn" else c
               for c in out[:limit]]
        if self.lang == "en" and w[:1].isupper():
            out = [c.capitalize() for c in out]
        return out


# ---------------------------------------------------------------------
# Phase 1 (2026-12-21): offline rule grammar/style, Bengali + English.
# Every rule is conservative: uncertain cases are warning-level or
# strict-only, and correct sentences must stay clean (probe-tested).
# ---------------------------------------------------------------------

# প্রমিত বানান variants: প্রচলিত -> প্রমিত. Only flagged in strict
# mode; in normal mode these count as known (never spelling-flagged).
# ONLY genuinely accepted older spellings belong here. Deep probe
# 2026-12-21 v2 found plain misspellings (প্রান, সেষ, কস্ট, বর্ননা)
# hiding in this list, so normal mode never flagged them — those
# were removed and now get normal spelling issues + suggestions.
BN_VARIANTS = {
    "বাড়ী": "বাড়ি", "গাড়ী": "গাড়ি", "পাখী": "পাখি",
    "কাহিনী": "কাহিনি", "শ্রেণী": "শ্রেণি", "তৈরী": "তৈরি",
    "পোষাক": "পোশাক", "সহযোগীতা": "সহযোগিতা",
    # Round 3: প্রচলিত forms measured red-flagged in correct
    # Wikipedia text — variant (strict warning), never error.
    "যাদুঘর": "জাদুঘর", "চিত্রায়ন": "চিত্রায়ণ",
    "সহধর্মিনী": "সহধর্মিণী", "রাণি": "রানি",
    "দীর্ঘমেয়াদী": "দীর্ঘমেয়াদি", "মরোক্কো": "মরক্কো",
}
BN_VARIANTS = {_norm_bn(k): _norm_bn(v) for k, v in BN_VARIANTS.items()}

# Plain misspellings that happen to exist in bn_BD.dic (কস্ট is in
# the wordlist), so dictionary lookup alone never flags them.
# Curated ষ/স/শ + ণ/ন errors; always flagged with the fix.
BN_KNOWN_MISSPELLINGS = {
    "কস্ট": "কষ্ট", "নস্ট": "নষ্ট", "স্পস্ট": "স্পষ্ট",
    "দৃস্টি": "দৃষ্টি", "সৃস্টি": "সৃষ্টি", "বৃস্টি": "বৃষ্টি",
    "মিস্টি": "মিষ্টি", "যথেস্ট": "যথেষ্ট", "পরিস্কার": "পরিষ্কার",
    "আবিস্কার": "আবিষ্কার", "পুরস্কার": "পুরস্কার",
    "নমস্কার": "নমস্কার", "ব্যাস্ত": "ব্যস্ত", "সুস্থ্য": "সুস্থ",
    "অসুস্থ্য": "অসুস্থ", "দারিদ্রতা": "দারিদ্র্য",
    "সৌজন্যতা": "সৌজন্য", "একত্রিত": "একত্র",
    # High-frequency subtitle-corpus misspellings measured
    # 2026-12-21 against bn_50k: these are common in real typed
    # text, so they must be flagged, never learned as known.
    "হ্যা": "হ্যাঁ", "কিন্ত": "কিন্তু", "উচিৎ": "উচিত",
    "কারন": "কারণ", "কারনে": "কারণে", "খুজে": "খুঁজে",
    "খুজতে": "খুঁজতে", "ব্যাথা": "ব্যথা", "প্রমান": "প্রমাণ",
    "ধারনা": "ধারণা", "ব্যাবহার": "ব্যবহার", "ব্যাবস্থা": "ব্যবস্থা",
    "জিনিষ": "জিনিস", "গ্রহন": "গ্রহণ", "ব্যাক্তি": "ব্যক্তি",
    "মুহুর্তে": "মুহূর্তে", "ভবিষ্যত": "ভবিষ্যৎ",
    "সাধারন": "সাধারণ", "অসাধারন": "অসাধারণ",
    "আক্রমন": "আক্রমণ", "প্রস্তত": "প্রস্তুত",
    "দাড়িয়ে": "দাঁড়িয়ে", "পৌছে": "পৌঁছে", "ভয়ঙ্কর": "ভয়ংকর",
    "প্রান": "প্রাণ", "সেষ": "শেষ", "বর্ননা": "বর্ণনা",
    "যাবোনা": "যাব না", "আসবেনা": "আসবে না", "করবোনা": "করব না",
    "খাবোনা": "খাব না", "দেখবোনা": "দেখব না", "বলবোনা": "বলব না",
    "হবেনা": "হবে না", "পারবোনা": "পারব না",
    # Measured 2026-12-21 against bn_freq top-6000 unknown list:
    # frequent subtitle spellings that are not standard. Flagged
    # with the standard form first, never learned as known.
    "ছিলনা": "ছিল না", "ছিলোনা": "ছিল না",
    "পারেনা": "পারে না", "যাবেনা": "যাবে না",
    "থাকবেনা": "থাকবে না", "লাগবেনা": "লাগবে না",
    "কিছুনা": "কিছু না", "কোনকিছু": "কোনো কিছু",
    "ধরণের": "ধরনের", "ভেঙ্গে": "ভেঙে", "হঠাত": "হঠাৎ",
    "সাক্ষাত": "সাক্ষাৎ", "উচু": "উঁচু", "রুপ": "রূপ", "দক্ষিন": "দক্ষিণ", "পরিমান": "পরিমাণ",
    "ভুত": "ভূত",
    "অনুভুতি": "অনুভূতি", "ইশ্বর": "ঈশ্বর",
    "প্রচন্ড": "প্রচণ্ড", "নিয়ন্ত্রন": "নিয়ন্ত্রণ",
    "অনুসরন": "অনুসরণ", "আচরন": "আচরণ",
    "যতক্ষন": "যতক্ষণ", "কতক্ষন": "কতক্ষণ",
    "চিত্কার": "চিৎকার", "গুরুত্বপূর্ন": "গুরুত্বপূর্ণ",
    "দূর্ঘটনা": "দুর্ঘটনা", "লক্ষী": "লক্ষ্মী",
    "আত্না": "আত্মা", "যায়গা": "জায়গা", "যায়গায়": "জায়গায়",
    "তারাতারি": "তাড়াতাড়ি", "নিশ্চই": "নিশ্চয়ই",
    "সনাক্ত": "শনাক্ত", "পুরষ্কার": "পুরস্কার",
    "যথেষ্ঠ": "যথেষ্ট", "ব্যপারে": "ব্যাপারে",
    "চেস্টা": "চেষ্টা", "কাওকে": "কাউকে",
    "তুমাকে": "তোমাকে", "ধোকা": "ধোঁকা", "খোজ": "খোঁজ",
    "শুভসকাল": "শুভ সকাল", "ঠিকআছে": "ঠিক আছে",
    "মনেহয়": "মনে হয়", "আশাকরি": "আশা করি",
    "অন্যকোন": "অন্য কোনো", "অন্যকেউ": "অন্য কেউ",
    "যদিনা": "যদি না", "জায়গামত": "জায়গামতো",
    "এরচেয়ে": "এর চেয়ে", "তারচেয়ে": "তার চেয়ে",
    # দাঁড়া paradigm without চন্দ্রবিন্দু (corpus-attested
    # misspellings, so the heuristic cannot catch them).
    "দাড়ায়": "দাঁড়ায়", "দাড়ান": "দাঁড়ান",
    # Round 6: ক্ষ pronounced খ্য/ক্খ, so খ্য-spellings are a
    # common error class (শিখ্যা for শিক্ষা); চন্দ্রবিন্দু drop
    # in সাঁতার. Curated common forms, flagged with standard.
    "শিখ্যা": "শিক্ষা", "পরিখ্যা": "পরীক্ষা", "দিখ্যা": "দীক্ষা",
    "রখ্যা": "রক্ষা", "ভিখ্যা": "ভিক্ষা", "লখ্য": "লক্ষ্য",
    "পখ্য": "পক্ষ", "দখ্য": "দক্ষ", "সাখ্যী": "সাক্ষী",
    "সাতার": "সাঁতার",
    "দাড়াল": "দাঁড়াল", "দাড়ালে": "দাঁড়ালে",
    "দাড়াতে": "দাঁড়াতে", "দাড়িয়ে": "দাঁড়িয়ে",
    # 2026-12-22 teaching round: ি/ী, য়-locative and য-ফলা
    # doubling classes with one standard form.
    "শরির": "শরীর", "শরিরে": "শরীরে", "পরিক্ষা": "পরীক্ষা",
    "দির্ঘ": "দীর্ঘ", "গভির": "গভীর", "পুর্ব": "পূর্ব",
    "বিদ্যালায়": "বিদ্যালয়ে", "মহাবিদ্যালায়": "মহাবিদ্যালয়ে",
    "বিশ্ববিদ্যালায়": "বিশ্ববিদ্যালয়ে",
    "ধৈর্য্য": "ধৈর্য", "সৌন্দর্য্য": "সৌন্দর্য",
    "মাধুর্য্য": "মাধুর্য", "ঐক্যতা": "ঐক্য",
    "আবশ্যকীয়": "আবশ্যক", "উৎকর্ষতা": "উৎকর্ষ",
    "দৈন্যতা": "দৈন্য", "নিস্টুর": "নিষ্ঠুর",
    "প্রতিস্ঠা": "প্রতিষ্ঠা", "অনুস্ঠান": "অনুষ্ঠান",
    # 2026-12-23a teaching: ণ/ষ্ণ/ূ/য-ফলা classes, আসা verb
    # written with শ (আশবে), redundant -রা on সবাই/সকলে/কেউ,
    # যায়গা inflected forms. One standard form each.
    "প্রনাম": "প্রণাম", "সাস্থ্য": "স্বাস্থ্য",
    "মুহুর্ত": "মুহূর্ত", "মুহুর্তে": "মুহূর্তে",
    "গ্রহন": "গ্রহণ", "সম্পুর্ণ": "সম্পূর্ণ",
    "অত্যান্ত": "অত্যন্ত", "দায়ীত্ব": "দায়িত্ব",
    "আশবে": "আসবে", "আশব": "আসব", "আশছি": "আসছি",
    "আশছে": "আসছে", "আশছেন": "আসছেন", "আশলাম": "আসলাম",
    "আশলো": "আসলো", "আশেন": "আসেন", "আশো": "আসো",
    "আশবো": "আসবো", "আশবেন": "আসবেন",
    "সবাইরা": "সবাই", "সকলেরা": "সকলে", "কেউরা": "কেউ",
    "যায়গাটা": "জায়গাটা", "যায়গার": "জায়গার",
    "যায়গাতে": "জায়গাতে",
}
BN_KNOWN_MISSPELLINGS = {
    _norm_bn(k): _norm_bn(v)
    for k, v in BN_KNOWN_MISSPELLINGS.items()
    if _norm_bn(k) != _norm_bn(v)}
# Split verb: গিয়ে ছিল -> গিয়েছিল (space inside one verb form)
BN_SPLIT_VERB_HEADS = {"গিয়ে", "করে", "খেয়ে", "দেখে", "বলে",
                       "এসে", "হয়ে", "নিয়ে", "শুনে", "পড়ে"}
BN_SPLIT_VERB_HEADS = {_norm_bn(w) for w in BN_SPLIT_VERB_HEADS}

# সাধু -> চলিত. Flagged only when চলিত markers are also present
# (a consistently সাধু text is left alone).
BN_SADHU_TO_CHOLITO = {
    "করিয়া": "করে", "হইয়া": "হয়ে", "গিয়া": "গিয়ে",
    "করিতেছি": "করছি", "হইতেছে": "হচ্ছে", "তাহার": "তার",
    "তাহারা": "তারা", "উহা": "ওটা", "ইহা": "এটা",
    "যাহা": "যা", "তাহা": "তা", "করিব": "করব", "হইবে": "হবে", "খাইয়া": "খেয়ে", "দেখিয়া": "দেখে", "বলিয়া": "বলে",
    "আসিয়া": "এসে", "লইয়া": "নিয়ে", "হইল": "হলো",
    "করিল": "করল", "বলিল": "বলল", "থাকিয়া": "থেকে",
    "করিতেছে": "করছে", "হইতেছি": "হচ্ছি", "যাইয়া": "গিয়ে",
    "দেখিতেছি": "দেখছি", "বলিতেছি": "বলছি",
    "যাইতেছি": "যাচ্ছি", "খাইতেছি": "খাচ্ছি",
    "দেখিতেছে": "দেখছে", "বলিতেছে": "বলছে",
    "আসিতেছে": "আসছে", "তাহাকে": "তাকে",
    "তাহাদের": "তাদের", "ইহার": "এর", "উহার": "ওর",
    "কাহার": "কার", "করিতেছ": "করছো", "হইতেছ": "হচ্ছো",
    # Round 4: more সাধু forms (flagged only with চলিত markers).
    "পড়িয়া": "পড়ে", "লিখিয়া": "লিখে", "খেলিয়া": "খেলে",
    "শুনিয়া": "শুনে", "করিলাম": "করলাম", "বলিলাম": "বললাম",
    "দেখিলাম": "দেখলাম", "খাইলাম": "খেলাম", "হইলাম": "হলাম",
    "আসিলাম": "আসলাম", "শুনিলাম": "শুনলাম", "পড়িলাম": "পড়লাম",
    "লিখিলাম": "লিখলাম", "যাইতেছে": "যাচ্ছে", "আসিতেছি": "আসছি",
    "কাহাকে": "কাকে", "যাহাকে": "যাকে", "ইহাতে": "এতে",
    "উহাতে": "ওতে", "তাহাতে": "তাতে", "করিবে": "করবে",
    "হইবে2": "হবে", "খাইবে": "খাবে", "দেখিবে": "দেখবে",
    "বলিবে": "বলবে", "যাইবে": "যাবে", "আসিবে": "আসবে",
    "করিলেন": "করলেন", "বলিলেন": "বললেন", "দেখিলেন": "দেখলেন",
    # Round 6: more -ইয়া/-ইল সাধু forms of common verbs.
    "বসিয়া": "বসে", "হাসিয়া": "হেসে", "দৌড়াইয়া": "দৌড়ে",
    "চলিয়া": "চলে", "উঠিয়া": "উঠে", "নামিয়া": "নেমে",
    "ধরিয়া": "ধরে", "রাখিয়া": "রেখে", "কাঁদিয়া": "কেঁদে",
    "নাচিয়া": "নেচে", "গাহিয়া": "গেয়ে", "চাহিয়া": "চেয়ে",
    "পাইয়া": "পেয়ে", "ধুইয়া": "ধুয়ে", "শুইয়া": "শুয়ে",
    "বসিল": "বসল", "হাসিল": "হাসল", "চলিল": "চলল",
    "উঠিল": "উঠল", "ধরিল": "ধরল", "রাখিল": "রাখল",
    "কাঁদিল": "কাঁদল", "নাচিল": "নাচল", "পাইল": "পেল",
    "গাহিল": "গাইল", "বসিলাম": "বসলাম", "চলিলাম": "চললাম",
    "হইলেন": "হলেন", "গেলেন2": "গেলেন",
    # Round 11: আসিল/যাইব/পারিবে/হইতে + সাধু perfect
    # -য়াছে forms (flagged only in চলিত-mixed text).
    "আসিল": "এলো", "যাইব": "যাব", "পারিবে": "পারবে",
    "পারিব": "পারব", "হইতে": "থেকে",
    "আসিয়াছে": "এসেছে", "করিয়াছে": "করেছে",
    "বলিয়াছে": "বলেছে", "গিয়াছে": "গিয়েছে",
    "আসিয়াছেন": "এসেছেন", "করিয়াছেন": "করেছেন",
    "শুনিয়াছি": "শুনেছি", "দেখিয়াছি": "দেখেছি",
    "করিয়াছি": "করেছি", "বলিয়াছি": "বলেছি",
}

# Round 12: সাধু paradigm generation. One authored verb row
# (সাধু base, চলিত conjunctive/past/future/continuous/perfect
# 3rd-person) generates the whole সাধু paradigm — -ইয়া, -ইল/
# -ইলেন/-ইলাম, -ইবে/-ইব, -িতেছে/-িতেছি/-িতেছেন, -য়াছে/
# -য়াছি/-য়াছেন/-য়াছিল — so a new verb generalises instead
# of needing every form listed. Forms are flagged only in
# চলিত-mixed text (see the mixing rule); in consistent সাধু
# text they are correct and count as known words.
_BN_SADHU_VERBS = [
    # (base, conj, past3, fut3, cont3, perf3)
    ("কিনি", "কিনে", "কিনল", "কিনবে", "কিনছে", "কিনেছে"),
    ("রাঁধি", "রেঁধে", "রাঁধল", "রাঁধবে", "রাঁধছে", "রেঁধেছে"),
    ("ঘুমাই", "ঘুমিয়ে", "ঘুমাল", "ঘুমাবে", "ঘুমাচ্ছে", "ঘুমিয়েছে"),
    ("হাঁটি", "হেঁটে", "হাঁটল", "হাঁটবে", "হাঁটছে", "হেঁটেছে"),
    ("আঁকি", "এঁকে", "আঁকল", "আঁকবে", "আঁকছে", "এঁকেছে"),
    ("কাটি", "কেটে", "কাটল", "কাটবে", "কাটছে", "কেটেছে"),
    ("ছাড়ি", "ছেড়ে", "ছাড়ল", "ছাড়বে", "ছাড়ছে", "ছেড়েছে"),
    ("ডাকি", "ডেকে", "ডাকল", "ডাকবে", "ডাকছে", "ডেকেছে"),
    ("ভাবি", "ভেবে", "ভাবল", "ভাববে", "ভাবছে", "ভেবেছে"),
    ("মানি", "মেনে", "মানল", "মানবে", "মানছে", "মেনেছে"),
    ("জানি", "জেনে", "জানল", "জানবে", "জানছে", "জেনেছে"),
    ("বুঝি", "বুঝে", "বুঝল", "বুঝবে", "বুঝছে", "বুঝেছে"),
    ("শিখি", "শিখে", "শিখল", "শিখবে", "শিখছে", "শিখেছে"),
    ("ফিরি", "ফিরে", "ফিরল", "ফিরবে", "ফিরছে", "ফিরেছে"),
    ("পাঠাই", "পাঠিয়ে", "পাঠাল", "পাঠাবে", "পাঠাচ্ছে", "পাঠিয়েছে"),
    ("বানাই", "বানিয়ে", "বানাল", "বানাবে", "বানাচ্ছে", "বানিয়েছে"),
    ("শেখাই", "শিখিয়ে", "শেখাল", "শেখাবে", "শেখাচ্ছে", "শিখিয়েছে"),
    ("দেখাই", "দেখিয়ে", "দেখাল", "দেখাবে", "দেখাচ্ছে", "দেখিয়েছে"),
    ("তুলি", "তুলে", "তুলল", "তুলবে", "তুলছে", "তুলেছে"),
    ("ফেলি", "ফেলে", "ফেলল", "ফেলবে", "ফেলছে", "ফেলেছে"),
    ("ভাঙি", "ভেঙে", "ভাঙল", "ভাঙবে", "ভাঙছে", "ভেঙেছে"),
    ("জিতি", "জিতে", "জিতল", "জিতবে", "জিতছে", "জিতেছে"),
    ("হারি", "হেরে", "হারল", "হারবে", "হারছে", "হেরেছে"),
    ("বাঁচি", "বেঁচে", "বাঁচল", "বাঁচবে", "বাঁচছে", "বেঁচেছে"),
    ("মরি", "মরে", "মরল", "মরবে", "মরছে", "মরেছে"),
    ("লড়ি", "লড়ে", "লড়ল", "লড়বে", "লড়ছে", "লড়েছে"),
    ("খাটি", "খেটে", "খাটল", "খাটবে", "খাটছে", "খেটেছে"),
    ("গড়ি", "গড়ে", "গড়ল", "গড়বে", "গড়ছে", "গড়েছে"),
    ("পড়ি", "পড়ে", "পড়ল", "পড়বে", "পড়ছে", "পড়েছে"),
    ("লিখি", "লিখে", "লিখল", "লিখবে", "লিখছে", "লিখেছে"),
    ("খেলি", "খেলে", "খেলল", "খেলবে", "খেলছে", "খেলেছে"),
    ("শুনি", "শুনে", "শুনল", "শুনবে", "শুনছে", "শুনেছে"),
    ("থাকি", "থেকে", "থাকল", "থাকবে", "থাকছে", "থেকেছে"),
    ("হাসি", "হেসে", "হাসল", "হাসবে", "হাসছে", "হেসেছে"),
    ("কাঁদি", "কেঁদে", "কাঁদল", "কাঁদবে", "কাঁদছে", "কেঁদেছে"),
    ("নাচি", "নেচে", "নাচল", "নাচবে", "নাচছে", "নেচেছে"),
    ("বসি", "বসে", "বসল", "বসবে", "বসছে", "বসেছে"),
    ("চলি", "চলে", "চলল", "চলবে", "চলছে", "চলেছে"),
    ("উঠি", "উঠে", "উঠল", "উঠবে", "উঠছে", "উঠেছে"),
    ("নামি", "নেমে", "নামল", "নামবে", "নামছে", "নেমেছে"),
    ("ধরি", "ধরে", "ধরল", "ধরবে", "ধরছে", "ধরেছে"),
    ("রাখি", "রেখে", "রাখল", "রাখবে", "রাখছে", "রেখেছে"),
    ("খাই", "খেয়ে", "খেল", "খাবে", "খাচ্ছে", "খেয়েছে"),
    ("হই", "হয়ে", "হলো", "হবে", "হচ্ছে", "হয়েছে"),
    ("আসি", "এসে", "এলো", "আসবে", "আসছে", "এসেছে"),
    ("করি", "করে", "করল", "করবে", "করছে", "করেছে"),
    ("বলি", "বলে", "বলল", "বলবে", "বলছে", "বলেছে"),
    ("দেখি", "দেখে", "দেখল", "দেখবে", "দেখছে", "দেখেছে"),
    ("গাহি", "গেয়ে", "গাইল", "গাইবে", "গাইছে", "গেয়েছে"),
    ("চাহি", "চেয়ে", "চাইল", "চাইবে", "চাইছে", "চেয়েছে"),
    ("পাই", "পেয়ে", "পেল", "পাবে", "পাচ্ছে", "পেয়েছে"),
    ("শুই", "শুয়ে", "শুল", "শোবে", "শুচ্ছে", "শুয়েছে"),
    ("ধুই", "ধুয়ে", "ধুল", "ধুবে", "ধুচ্ছে", "ধুয়েছে"),
    ("আনি", "এনে", "আনল", "আনবে", "আনছে", "এনেছে"),
    # Round 13: more সাধু verb rows (ঝুলিয়া/টানিয়া/বাজিল/
    # জ্বলিতেছে/ফুটিয়াছে class generalises to new verbs).
    ("ঝুলি", "ঝুলে", "ঝুলল", "ঝুলবে", "ঝুলছে", "ঝুলেছে"),
    ("টানি", "টেনে", "টানল", "টানবে", "টানছে", "টেনেছে"),
    ("বাজি", "বেজে", "বাজল", "বাজবে", "বাজছে", "বেজেছে"),
    ("সাজি", "সাজিয়ে", "সাজল", "সাজবে", "সাজছে", "সাজিয়েছে"),
    ("মাখি", "মেখে", "মাখল", "মাখবে", "মাখছে", "মেখেছে"),
    ("ঢালি", "ঢেলে", "ঢালল", "ঢালবে", "ঢালছে", "ঢেলেছে"),
    ("গলি", "গলে", "গলল", "গলবে", "গলছে", "গলেছে"),
    ("জ্বলি", "জ্বলে", "জ্বলল", "জ্বলবে", "জ্বলছে", "জ্বলেছে"),
    ("ফুটি", "ফুটে", "ফুটল", "ফুটবে", "ফুটছে", "ফুটেছে"),
    ("ছুটি", "ছুটে", "ছুটল", "ছুটবে", "ছুটছে", "ছুটেছে"),
    ("কাঁপি", "কেঁপে", "কাঁপল", "কাঁপবে", "কাঁপছে", "কেঁপেছে"),
    ("লাফাই", "লাফিয়ে", "লাফাল", "লাফাবে", "লাফাচ্ছে",
     "লাফিয়েছে"),
    ("গোছাই", "গুছিয়ে", "গোছাল", "গোছাবে", "গোছাচ্ছে",
     "গুছিয়েছে"),
    ("মুছি", "মুছে", "মুছল", "মুছবে", "মুছছে", "মুছেছে"),
    ("ঘষি", "ঘষে", "ঘষল", "ঘষবে", "ঘষছে", "ঘষেছে"),
    ("বুনি", "বুনে", "বুনল", "বুনবে", "বুনছে", "বুনেছে"),
    ("ভিজি", "ভিজে", "ভিজল", "ভিজবে", "ভিজছে", "ভিজেছে"),
    ("শুকাই", "শুকিয়ে", "শুকাল", "শুকাবে", "শুকাচ্ছে",
     "শুকিয়েছে"),
    ("রাঙাই", "রাঙিয়ে", "রাঙাল", "রাঙাবে", "রাঙাচ্ছে",
     "রাঙিয়েছে"),
    ("গুটাই", "গুটিয়ে", "গুটাল", "গুটাবে", "গুটাচ্ছে",
     "গুটিয়েছে"),
    ("পালাই", "পালিয়ে", "পালাল", "পালাবে", "পালাচ্ছে",
     "পালিয়েছে"),
    ("জাগি", "জেগে", "জাগল", "জাগবে", "জাগছে", "জেগেছে"),
    ("মিশি", "মিশে", "মিশল", "মিশবে", "মিশছে", "মিশেছে"),
    ("বাড়ি", "বেড়ে", "বাড়ল", "বাড়বে", "বাড়ছে", "বেড়েছে"),
    # Round 14: সাধু causative rows (করাইয়া/দেখাইয়া class:
    # করাইয়া->করিয়ে, করাইল->করাল, করাইতেছে->করাচ্ছে).
    ("করাই", "করিয়ে", "করাল", "করাবে", "করাচ্ছে", "করিয়েছে"),
    ("পড়াই", "পড়িয়ে", "পড়াল", "পড়াবে", "পড়াচ্ছে", "পড়িয়েছে"),
    ("খাওয়াই", "খাইয়ে", "খাওয়াল", "খাওয়াবে", "খাওয়াচ্ছে",
     "খাইয়েছে"),
    ("চালাই", "চালিয়ে", "চালাল", "চালাবে", "চালাচ্ছে",
     "চালিয়েছে"),
    ("বসাই", "বসিয়ে", "বসাল", "বসাবে", "বসাচ্ছে", "বসিয়েছে"),
    ("উড়াই", "উড়িয়ে", "উড়াল", "উড়াবে", "উড়াচ্ছে", "উড়িয়েছে"),
    ("ভাসাই", "ভাসিয়ে", "ভাসাল", "ভাসাবে", "ভাসাচ্ছে",
     "ভাসিয়েছে"),
    ("হাসাই", "হাসিয়ে", "হাসাল", "হাসাবে", "হাসাচ্ছে",
     "হাসিয়েছে"),
    ("জানাই", "জানিয়ে", "জানাল", "জানাবে", "জানাচ্ছে",
     "জানিয়েছে"),
    ("ধরাই", "ধরিয়ে", "ধরাল", "ধরাবে", "ধরাচ্ছে", "ধরিয়েছে"),
    ("ছাড়াই", "ছাড়িয়ে", "ছাড়াল", "ছাড়াবে", "ছাড়াচ্ছে",
     "ছাড়িয়েছে"),
    ("ডাকাই", "ডাকিয়ে", "ডাকাল", "ডাকাবে", "ডাকাচ্ছে",
     "ডাকিয়েছে"),
    ("নামাই", "নামিয়ে", "নামাল", "নামাবে", "নামাচ্ছে",
     "নামিয়েছে"),
    ("থামাই", "থামিয়ে", "থামাল", "থামাবে", "থামাচ্ছে",
     "থামিয়েছে"),
    ("পাড়াই", "পাড়িয়ে", "পাড়াল", "পাড়াবে", "পাড়াচ্ছে",
     "পাড়িয়েছে"),
    ("জাগাই", "জাগিয়ে", "জাগাল", "জাগাবে", "জাগাচ্ছে",
     "জাগিয়েছে"),
    ("নাচাই", "নাচিয়ে", "নাচাল", "নাচাবে", "নাচাচ্ছে",
     "নাচিয়েছে"),
    ("খোলাই", "খুলিয়ে", "খোলাল", "খোলাবে", "খোলাচ্ছে",
     "খুলিয়েছে"),
    ("শোনাই", "শুনিয়ে", "শোনাল", "শোনাবে", "শোনাচ্ছে",
     "শুনিয়েছে"),
    ("বোঝাই", "বুঝিয়ে", "বোঝাল", "বোঝাবে", "বোঝাচ্ছে",
     "বুঝিয়েছে"),
    ("উঠাই", "উঠিয়ে", "উঠাল", "উঠাবে", "উঠাচ্ছে", "উঠিয়েছে"),
    ("কাঁদাই", "কাঁদিয়ে", "কাঁদাল", "কাঁদাবে", "কাঁদাচ্ছে",
     "কাঁদিয়েছে"),
    ("খেলাই", "খেলিয়ে", "খেলাল", "খেলাবে", "খেলাচ্ছে",
     "খেলিয়েছে"),
    ("ঘুমাই", "ঘুমিয়ে", "ঘুমাল", "ঘুমাবে", "ঘুমাচ্ছে",
     "ঘুমিয়েছে"),
    # Round 15: more causative rows (লিখাই/শিখাই/পাঠাই class).
    ("লিখাই", "লিখিয়ে", "লেখাল", "লেখাবে", "লেখাচ্ছে",
     "লিখিয়েছে"),
    ("শিখাই", "শিখিয়ে", "শেখাল", "শেখাবে", "শেখাচ্ছে",
     "শিখিয়েছে"),
    ("পাঠাই", "পাঠিয়ে", "পাঠাল", "পাঠাবে", "পাঠাচ্ছে",
     "পাঠিয়েছে"),
    ("বানাই", "বানিয়ে", "বানাল", "বানাবে", "বানাচ্ছে",
     "বানিয়েছে"),
    ("সাজাই", "সাজিয়ে", "সাজাল", "সাজাবে", "সাজাচ্ছে",
     "সাজিয়েছে"),
    # Round 16: more causative rows (লুকাই/গাওয়াই/ধোয়াই/
    # মোছাই class: লুকাইলেন->লুকালেন, গাওয়াইবেন->গাওয়াবেন).
    ("লুকাই", "লুকিয়ে", "লুকাল", "লুকাবে", "লুকাচ্ছে",
     "লুকিয়েছে"),
    ("গাওয়াই", "গাওয়িয়ে", "গাওয়াল", "গাওয়াবে", "গাওয়াচ্ছে",
     "গাওয়িয়েছে"),
    ("ধোয়াই", "ধুইয়ে", "ধোয়াল", "ধোয়াবে", "ধোয়াচ্ছে",
     "ধুইয়েছে"),
    ("মোছাই", "মুছিয়ে", "মোছাল", "মোছাবে", "মোছাচ্ছে",
     "মুছিয়েছে"),
    # Round 17: more causative rows (চেনাই/ফেরাই/ঘোরাই/
    # টানাই class: চেনাইলেন->চেনালেন, ফেরাইবেন->ফেরাবেন).
    ("চেনাই", "চিনিয়ে", "চেনাল", "চেনাবে", "চেনাচ্ছে",
     "চিনিয়েছে"),
    ("ফেরাই", "ফিরিয়ে", "ফেরাল", "ফেরাবে", "ফেরাচ্ছে",
     "ফিরিয়েছে"),
    ("ঘোরাই", "ঘুরিয়ে", "ঘোরাল", "ঘোরাবে", "ঘোরাচ্ছে",
     "ঘুরিয়েছে"),
    ("টানাই", "টানিয়ে", "টানাল", "টানাবে", "টানাচ্ছে",
     "টানিয়েছে"),
]
_BN_SADHU_PAST_EXC = {"হলো": ("হলেন", "হলাম"),
                      "এলো": ("এলেন", "আসলাম")}
for _base, _conj, _past, _fut, _cont, _perf in _BN_SADHU_VERBS:
    _stem12 = {"এলো": "আস"}.get(
        _past, _past[:-2] if _past.endswith("লো")
        else _past[:-1])
    _phon, _p1 = _BN_SADHU_PAST_EXC.get(
        _past, (_past + "েন", _past + "াম"))
    for _sadhu, _cholito in (
            (_base + "য়া", _conj), (_base + "ল", _past),
            (_base + "লেন", _phon), (_base + "লাম", _p1),
            (_base + "বে", _fut), (_base + "ব", _fut[:-1]),
            (_base + "তেছে", _cont),
            (_base + "তেছি", _cont[:-1] + "ি"),
            (_base + "তেছেন", _cont[:-1] + "েন"),
            (_base + "য়াছে", _perf),
            (_base + "য়াছি", _perf[:-1] + "ি"),
            (_base + "য়াছেন", _perf[:-1] + "েন"),
            (_base + "য়াছিল", _perf[:-1] + "িল"),
            (_base + "বেন", _fut[:-1] + "েন"),
            (_base + "বি", _fut[:-1] + "ি"),
            (_base + "তে", _stem12 + "তে"),
            (_base + "তাম", _stem12 + "তাম"),
            (_base + "তেন", _stem12 + "তেন")):
        BN_SADHU_TO_CHOLITO.setdefault(_sadhu, _cholito)
# দেওয়া/নেওয়া: দিয়া/নিয়া/দিল/নিল are চলিত too, so only the
# unambiguous সাধু forms are taught.
BN_SADHU_TO_CHOLITO.update({
    "দিয়াছে": "দিয়েছে", "দিয়াছি": "দিয়েছি",
    "দিয়াছেন": "দিয়েছেন", "দিতেছে": "দিচ্ছে",
    "দিতেছি": "দিচ্ছি", "দিতেছেন": "দিচ্ছেন",
    "দিবে": "দেবে", "দিবেন": "দেবেন", "দিব": "দেব",
    "নিয়াছে": "নিয়েছে", "নিয়াছি": "নিয়েছি",
    "নিয়াছেন": "নিয়েছেন", "নিতেছে": "নিচ্ছে",
    "নিতেছি": "নিচ্ছি", "নিতেছেন": "নিচ্ছেন",
    "নিবে": "নেবে", "নিবেন": "নেবেন", "নিব": "নেব",
    "লইল": "নিল", "লইলেন": "নিলেন", "লইয়াছে": "নিয়েছে",
    # Round 12 সাধু pronouns / imperative -হ forms.
    "ইহারা": "এরা", "উহারা": "ওরা", "কাহারা": "কারা",
    "যাহারা": "যারা", "ইহাদের": "এদের", "উহাদের": "ওদের",
    "কাহাদের": "কাদের", "যাহাদের": "যাদের", "কেহ": "কেউ", "কেহই": "কেউই",
    # Round 14: causative variant spellings.
    "শুনাইয়া": "শুনিয়ে", "শুনাইল": "শোনাল",
    "শুনাইতেছে": "শোনাচ্ছে", "শুনাইতেছেন": "শোনাচ্ছেন",
    "বুঝাইয়া": "বুঝিয়ে", "বুঝাইল": "বোঝাল",
    "বুঝাইতেছে": "বোঝাচ্ছে", "বুঝাইতেছেন": "বোঝাচ্ছেন",
    "করহ": "করো", "বলহ": "বলো", "দেখহ": "দেখো",
    "শুনহ": "শোনো", "পড়হ": "পড়ো", "লিখহ": "লেখো",
    "খেলহ": "খেলো", "থাকহ": "থাকো", "আসহ": "এসো",
    "হউক": "হোক",
})
# বাড়িতে = 'at home', never সাধু বাড়া+তে (round 13).
for _w13 in ("বাড়িতে", "বাড়িতাম", "বাড়িতেন"):
    BN_SADHU_TO_CHOLITO.pop(_w13, None)
BN_SADHU_TO_CHOLITO = {k.rstrip("2"): v
                       for k, v in BN_SADHU_TO_CHOLITO.items()
                       if k.rstrip("2") != v}


_SADHU_LOAN_STEMS = {_norm_bn(x) for x in (
    "মোবা", "মবা", "প্রোফা", "স্টা", "ইমা", "ডিটা")}


def _bn_sadhu_causative_fix(word):
    """Round 17 generalisation: সাধু causative past/future/
    continuous on an unseen আ-stem (কাটাইলেন->কাটালেন,
    বাঁধাইবেন->বাঁধাবেন, চেনাইতেছে->চেনাচ্ছে). The stem must
    end in া and be at least 3 codepoints, so correct চলিত
    monosyllabic stems stay untouched (চাইলেন/গাইলেন/
    চাইবেন/গাইবেন are correct, never flagged). Conjunctive
    -ইয়া and perfect -ইয়াছে change the stem vowel for some
    verbs (শোনাইয়া->শুনিয়ে), so those stay table-only."""
    for sadhu_suf, cholito_suf in (
            ("ইতেছেন", "চ্ছেন"), ("ইতেছি", "চ্ছি"),
            ("ইতেছে", "চ্ছে"), ("ইলেন", "লেন"),
            ("ইলাম", "লাম"), ("ইবেন", "বেন"),
            ("ইলে", "লে"), ("ইবে", "বে")):
        # Bare -ইল is NOT generalised: loan nouns end in
        # াইল too (মোবাইল/প্রোফাইল/স্টাইল must never flag);
        # known-verb bare past stays table-only.
        suf = _norm_bn(sadhu_suf)
        if word.endswith(suf):
            stem = word[:-len(suf)]
            if stem.endswith("া") and _SADHU_LOAN_STEMS and \
                    stem in _SADHU_LOAN_STEMS:
                return None  # মোবাইলে/প্রোফাইলে: loan noun + এ
            if len(stem) >= 3 and stem.endswith("া"):
                return stem + _norm_bn(cholito_suf)
            return None
    return None
BN_CHOLITO_MARKERS = {
    "করে", "হয়ে", "গিয়ে", "করছি", "হচ্ছে", "তার", "তারা",
    "এটা", "সেটা", "ওটা", "যেটা", "করব", "হবে", "খেয়ে",
    "দেখে", "বলে", "এসে", "নিয়ে", "হলো", "করল", "বলল",
    "করছে", "দেখছি", "বলছি",
    # Round 4: চলিত past/continuous forms are markers too
    # (সে করিয়া বাড়ি ফিরল — ফিরল proves চলিত register).
    "ফিরল", "ফিরে", "এল", "গেল", "করলাম", "বললাম", "দেখলাম",
    "আসলাম", "খেলাম", "গেলাম", "পাঠালাম", "পাঠাল", "ফেলেছে",
    "করেছে", "হয়েছে", "গিয়েছে", "এসেছে", "বলেছে", "দেখেছে",
    "যাচ্ছে", "আসছে", "খাচ্ছে", "পড়ছে", "লিখছে", "শুনছে",
    "করছেন", "যাবেন", "আসবেন", "করবেন", "খাবেন", "বলবেন",
    "যাবে", "আসবে", "করবে", "খাবে", "বলবে", "দেখবে",
    "শুনবে", "পড়বে", "লিখবে", "থাকবে", "খেলবে",
}

# সম্বোধন: role-aligned forms per register.
BN_PRONOUN_SETS = (
    ("আপনি", "আপনার", "আপনাকে", "আপনারা", "আপনাদের"),
    ("তুমি", "তোমার", "তোমাকে", "তোমরা", "তোমাদের"),
    ("তুই", "তোর", "তোকে", "তোরা", "তোদের"),
)

BN_PAST_VERBS = {
    "গিয়েছিলাম", "গিয়েছিল", "করেছিলাম", "করেছিল", "খেয়েছিলাম",
    "দেখেছিলাম", "বলেছিলাম", "এসেছিলাম", "গিয়েছি", "করেছি",
    "খেয়েছি", "দেখেছি", "বলেছি", "এসেছি", "হয়েছে", "হয়েছিল",
}
BN_FUTURE_VERBS = {
    "যাব", "যাবো", "করব", "করবো", "খাব", "খাবো", "দেখব",
    "বলব", "আসব", "আসবো", "হবে", "যাবে", "করবে",
}

BN_SADHU_TO_CHOLITO = {_norm_bn(k): _norm_bn(v)
                       for k, v in BN_SADHU_TO_CHOLITO.items()}
BN_CHOLITO_MARKERS = {_norm_bn(w) for w in BN_CHOLITO_MARKERS}
BN_PRONOUN_SETS = tuple(tuple(_norm_bn(w) for w in forms)
                        for forms in BN_PRONOUN_SETS)
BN_PAST_VERBS = {_norm_bn(w) for w in BN_PAST_VERBS}
BN_FUTURE_VERBS = {_norm_bn(w) for w in BN_FUTURE_VERBS}
BN_FUTURE_VERBS |= {_norm_bn(w) for w in (
    "যাবেন", "করবেন", "আসবেন", "খাবেন", "দেবেন", "নেবেন",
    "পারবেন", "বলবেন", "দেখবেন", "শুনবেন", "পড়বেন", "লিখবেন",
    "থাকবেন", "হবেন", "দেবে", "নেবে", "পারবে", "বলবে", "দেখবে",
    "শুনবে", "পড়বে", "লিখবে", "থাকবে", "খেলবে", "খেলবেন",
    "শিখবে", "শিখবেন", "ঘুমাব", "ঘুমাবে", "ঘুমাবেন", "উঠব",
    "উঠবে", "উঠবেন", "কিনব", "কিনবে", "কিনবেন", "আসবে",
    "খাবে", "দেব", "নেব", "পারব", "হব", "যাবো", "করবো")}
BN_PAST_VERBS |= {_norm_bn(w) for w in (
    "গেলাম", "করলাম", "খেলাম", "আসলাম", "বললাম", "দেখলাম",
    "গেল", "করল", "খেল", "আসল", "বলল", "দেখল", "হলো",
    "গেলেন", "করলেন", "বললেন", "দেখলেন", "হলেন", "এসেছিলেন",
    "দিয়েছে", "দিয়েছেন", "দিয়েছি", "নিয়েছে", "নিয়েছেন",
    "নিয়েছি", "ঘুমিয়েছিলাম", "উঠেছিলাম", "কিনেছিলাম",
    "এসেছে", "এসেছেন", "এসেছি")}
# ক্রিয়া-কাল জোড়া: (অতীত আমি/তুমি-সে/আপনি, ভবিষ্যৎ একই ক্রমে)
_BN_TENSE_TRIPLES = [
    (("গিয়েছিলাম", "গিয়েছিল", "গিয়েছিলেন"),
     ("যাব", "যাবে", "যাবেন")),
    (("করেছিলাম", "করেছিল", "করেছিলেন"),
     ("করব", "করবে", "করবেন")),
    (("খেয়েছিলাম", "খেয়েছিল", "খেয়েছিলেন"),
     ("খাব", "খাবে", "খাবেন")),
    (("দেখেছিলাম", "দেখেছিল", "দেখেছিলেন"),
     ("দেখব", "দেখবে", "দেখবেন")),
    (("বলেছিলাম", "বলেছিল", "বলেছিলেন"),
     ("বলব", "বলবে", "বলবেন")),
    (("এসেছিলাম", "এসেছিল", "এসেছিলেন"),
     ("আসব", "আসবে", "আসবেন")),
    (("দিয়েছিলাম", "দিয়েছিল", "দিয়েছিলেন"),
     ("দেব", "দেবে", "দেবেন")),
    (("নিয়েছিলাম", "নিয়েছিল", "নিয়েছিলেন"),
     ("নেব", "নেবে", "নেবেন")),
    (("গিয়েছি", "গিয়েছে", "গিয়েছেন"), ("যাব", "যাবে", "যাবেন")),
    (("করেছি", "করেছে", "করেছেন"), ("করব", "করবে", "করবেন")),
    (("খেয়েছি", "খেয়েছে", "খেয়েছেন"), ("খাব", "খাবে", "খাবেন")),
    (("দেখেছি", "দেখেছে", "দেখেছেন"), ("দেখব", "দেখবে", "দেখবেন")),
    (("এসেছি", "এসেছে", "এসেছেন"), ("আসব", "আসবে", "আসবেন")),
    (("দিয়েছি", "দিয়েছে", "দিয়েছেন"), ("দেব", "দেবে", "দেবেন")),
    (("নিয়েছি", "নিয়েছে", "নিয়েছেন"), ("নেব", "নেবে", "নেবেন")),
    (("হয়েছি", "হয়েছে", "হয়েছেন"), ("হব", "হবে", "হবেন")),
    (("ঘুমিয়েছিলাম", "ঘুমিয়েছিল", "ঘুমিয়েছিলেন"),
     ("ঘুমাব", "ঘুমাবে", "ঘুমাবেন")),
    (("উঠেছিলাম", "উঠেছিল", "উঠেছিলেন"),
     ("উঠব", "উঠবে", "উঠবেন")),
    (("কিনেছিলাম", "কিনেছিল", "কিনেছিলেন"),
     ("কিনব", "কিনবে", "কিনবেন")),
    (("গেলাম", "গেল", "গেলেন"), ("যাব", "যাবে", "যাবেন")),
    (("করলাম", "করল", "করলেন"), ("করব", "করবে", "করবেন")),
    (("আসলাম", "আসল", "আসলেন"), ("আসব", "আসবে", "আসবেন")),
    (("বললাম", "বলল", "বললেন"), ("বলব", "বলবে", "বলবেন")),
    (("দেখলাম", "দেখল", "দেখলেন"), ("দেখব", "দেখবে", "দেখবেন")),
    (("খেলাম", "খেল", "খেলেন"), ("খাব", "খাবে", "খাবেন")),
    # Round 6: more common verbs incl. তুমি past forms
    # (পড়েছিলে -> পড়বে); order আমি/সে/তুমি/আপনি so the
    # future->past map keeps the সে form first.
    (("খেলেছিলাম", "খেলেছিল", "খেলেছিলে", "খেলেছিলেন"),
     ("খেলব", "খেলবে", "খেলবে", "খেলবেন")),
    (("পড়েছিলাম", "পড়েছিল", "পড়েছিলে", "পড়েছিলেন"),
     ("পড়ব", "পড়বে", "পড়বে", "পড়বেন")),
    (("শুনেছিলাম", "শুনেছিল", "শুনেছিলে", "শুনেছিলেন"),
     ("শুনব", "শুনবে", "শুনবে", "শুনবেন")),
    (("লিখেছিলাম", "লিখেছিল", "লিখেছিলে", "লিখেছিলেন"),
     ("লিখব", "লিখবে", "লিখবে", "লিখবেন")),
    (("গেয়েছিলাম", "গেয়েছিল", "গেয়েছিলে", "গেয়েছিলেন"),
     ("গাইব", "গাইবে", "গাইবে", "গাইবেন")),
    (("কেটেছিলাম", "কেটেছিল", "কেটেছিলে", "কেটেছিলেন"),
     ("কাটব", "কাটবে", "কাটবে", "কাটবেন")),
    (("ফিরেছিলাম", "ফিরেছিল", "ফিরেছিলে", "ফিরেছিলেন"),
     ("ফিরব", "ফিরবে", "ফিরবে", "ফিরবেন")),
    (("বসেছিলাম", "বসেছিল", "বসেছিলে", "বসেছিলেন"),
     ("বসব", "বসবে", "বসবে", "বসবেন")),
    (("চলেছিলাম", "চলেছিল", "চলেছিলে", "চলেছিলেন"),
     ("চলব", "চলবে", "চলবে", "চলবেন")),
    (("উঠেছিলাম", "উঠেছিল", "উঠেছিলে", "উঠেছিলেন"),
     ("উঠব", "উঠবে", "উঠবে", "উঠবেন")),
    (("ঘুমিয়েছিলাম", "ঘুমিয়েছিল", "ঘুমিয়েছিলে",
      "ঘুমিয়েছিলেন"), ("ঘুমাব", "ঘুমাবে", "ঘুমাবে", "ঘুমাবেন")),
    (("কিনেছিলাম", "কিনেছিল", "কিনেছিলে", "কিনেছিলেন"),
     ("কিনব", "কিনবে", "কিনবে", "কিনবেন")),
    (("ধরেছিলাম", "ধরেছিল", "ধরেছিলে", "ধরেছিলেন"),
     ("ধরব", "ধরবে", "ধরবে", "ধরবেন")),
    (("রেখেছিলাম", "রেখেছিল", "রেখেছিলে", "রেখেছিলেন"),
     ("রাখব", "রাখবে", "রাখবে", "রাখবেন")),
    (("পেয়েছিলাম", "পেয়েছিল", "পেয়েছিলে", "পেয়েছিলেন"),
     ("পাব", "পাবে", "পাবে", "পাবেন")),
    (("চেয়েছিলাম", "চেয়েছিল", "চেয়েছিলে", "চেয়েছিলেন"),
     ("চাইব", "চাইবে", "চাইবে", "চাইবেন")),
    (("জেনেছিলাম", "জেনেছিল", "জেনেছিলে", "জেনেছিলেন"),
     ("জানব", "জানবে", "জানবে", "জানবেন")),
    (("বুঝেছিলাম", "বুঝেছিল", "বুঝেছিলে", "বুঝেছিলেন"),
     ("বুঝব", "বুঝবে", "বুঝবে", "বুঝবেন")),
    (("শিখেছিলাম", "শিখেছিল", "শিখেছিলে", "শিখেছিলেন"),
     ("শিখব", "শিখবে", "শিখবে", "শিখবেন")),
    (("হেঁটেছিলাম", "হেঁটেছিল", "হেঁটেছিলে", "হেঁটেছিলেন"),
     ("হাঁটব", "হাঁটবে", "হাঁটবে", "হাঁটবেন")),
    (("দৌড়েছিলাম", "দৌড়েছিল", "দৌড়েছিলে", "দৌড়েছিলেন"),
     ("দৌড়াব", "দৌড়াবে", "দৌড়াবে", "দৌড়াবেন")),
    (("এঁকেছিলাম", "এঁকেছিল", "এঁকেছিলে", "এঁকেছিলেন"),
     ("আঁকব", "আঁকবে", "আঁকবে", "আঁকবেন")),
    (("থেকেছিলাম", "থেকেছিল", "থেকেছিলে", "থেকেছিলেন"),
     ("থাকব", "থাকবে", "থাকবে", "থাকবেন")),
]
BN_PAST_TO_FUTURE = {}
BN_FUTURE_TO_PAST = {}
for _pasts, _futs in _BN_TENSE_TRIPLES:
    for _past, _fut in zip(_pasts, _futs):
        BN_PAST_TO_FUTURE.setdefault(_norm_bn(_past), _norm_bn(_fut))
        # First past form wins for future->past (গিয়েছিলাম type).
        BN_FUTURE_TO_PAST.setdefault(_norm_bn(_fut), _norm_bn(_past))
        if _fut.endswith("ব"):  # যাবো/করবো spelling variant
            BN_FUTURE_TO_PAST.setdefault(
                _norm_bn(_fut + "ো"), _norm_bn(_past))
# অপ্রাণীবাচক কর্মে কে বিভক্তি নয় (ভাতকে -> ভাত), warning only.
BN_INANIMATE_NOUNS = {_norm_bn(w) for w in (
    "ভাত", "বই", "চিঠি", "পানি", "গল্প", "গান", "ছবি", "খাবার",
    "ওষুধ", "কলম", "খাতা", "দুধ", "চা", "কফি", "ফল", "টাকা",
    "কাজ", "খবর", "কথা", "সমস্যা", "প্রশ্ন", "উত্তর", "নাম",
    "ঠিকানা", "সময়", "দিন", "রাত", "সকাল", "বিকেল", "বাজার",
    "স্কুল", "অফিস", "বাড়ি", "ঘর", "রাস্তা", "গাড়ি", "জামা",
    "কাপড়", "জুতা", "ছাতা", "ব্যাগ", "চাবি", "ফোন", "কম্পিউটার",
    # Round 6: household objects (দরজাটাকে -> দরজাটা).
    "দরজা", "জানালা", "আলমারি", "টেবিল", "চেয়ার", "মোবাইল",
    "ঘড়ি", "বিছানা", "বালিশ", "আয়না", "বাতি", "পাখা",
    "চুলা", "হাঁড়ি", "থালা", "গ্লাস", "বোতল", "বাক্স",
    "ঝুড়ি", "সাইকেল", "নৌকা",
    # Round 15: transport nouns (বাসটা ... আছি -> আছে).
    "বাস", "ট্রেন", "রিকশা", "জাহাজ", "বিমান", "লঞ্চ",
    "ট্রাক")}

EN_CONTRACTIONS = {
    "dont": "don't", "isnt": "isn't", "arent": "aren't",
    "wasnt": "wasn't", "werent": "weren't", "hasnt": "hasn't",
    "havent": "haven't", "hadnt": "hadn't", "doesnt": "doesn't",
    "didnt": "didn't", "couldnt": "couldn't", "shouldnt": "shouldn't",
    "wouldnt": "wouldn't", "im": "I'm", "ive": "I've",
    "youre": "you're", "theyre": "they're", "weve": "we've",
    "thats": "that's", "whats": "what's", "heres": "here's",
    "theres": "there's", "youve": "you've", "theyve": "they've",
    "weve": "we've", "isn": "isn't",
    # Bare n't-stems (en_freq top unknown, 2026-12-21): "didn"
    # alone is never a correct word.
    "didn": "didn't", "doesn": "doesn't", "wasn": "wasn't",
    "weren": "weren't", "hasn": "hasn't", "hadn": "hadn't",
    "wouldn": "wouldn't", "couldn": "couldn't",
    "shouldn": "shouldn't", "aren": "aren't",
    "mustn": "mustn't", "needn": "needn't", "ain": "ain't",
}
# Round 6: common English misspellings that dictionary/suffix
# heuristics wave through (happyness, refering, noticable) or
# rank wrong (grammer -> gramer). Curated general list in the
# same spirit as BN_KNOWN_MISSPELLINGS; flagged with the
# standard spelling, accept-only.
EN_KNOWN_MISSPELLINGS = {
    "grammer": "grammar", "begginer": "beginner",
    "happyness": "happiness", "noticable": "noticeable",
    "publically": "publicly", "refering": "referring",
    "recieve": "receive", "seperate": "separate",
    "goverment": "government", "enviroment": "environment",
    "neccessary": "necessary", "adress": "address",
    "calender": "calendar", "definately": "definitely",
    "experiance": "experience", "freind": "friend",
    "knowlege": "knowledge", "libary": "library",
    "maintanance": "maintenance", "ocassion": "occasion",
    "posession": "possession", "rythm": "rhythm",
    "succesful": "successful", "tommorow": "tomorrow",
    "writen": "written", "accomodation": "accommodation",
    "existance": "existence", "independant": "independent",
    "tendancy": "tendency", "vaccum": "vacuum",
    "occured": "occurred", "occuring": "occurring",
    "begining": "beginning", "prefered": "preferred",
    "transfered": "transferred", "admiting": "admitting",
    "permiting": "permitting", "regreting": "regretting",
    "controling": "controlling", "equipement": "equipment",
    "changable": "changeable", "managable": "manageable",
    "lonelyness": "loneliness", "easyness": "easiness",
    "arguement": "argument", "thier": "their", "teh": "the", "medecine": "medicine",
    "journy": "journey", "vegitables": "vegetables",
    "clowds": "clouds",
    "practisedd": "practised",
    # Round 9: adverb/reflexive ESL forms, never correct.
    "fastly": "fast", "hisself": "himself",
    # Round 21: never-correct ESL forms.
    "congratulation": "congratulations",
    "shoeses": "shoes",
    "theirselves": "themselves", "ourself": "ourselves",
}
EN_PROPER = {
    "monday": "Monday", "tuesday": "Tuesday", "wednesday": "Wednesday",
    "thursday": "Thursday", "friday": "Friday", "saturday": "Saturday",
    "sunday": "Sunday", "january": "January", "february": "February",
    "april": "April", "june": "June", "july": "July",
    "september": "September", "october": "October",
    "november": "November", "december": "December",
    "english": "English", "bengali": "Bengali", "bangla": "Bangla",
    "hindi": "Hindi", "arabic": "Arabic", "bangladesh": "Bangladesh",
    "dhaka": "Dhaka", "india": "India",
}
# base -> 3rd person singular, common verbs only (false-positive guard)
EN_VERBS = {
    "go": "goes", "do": "does", "have": "has", "play": "plays",
    "work": "works", "live": "lives", "like": "likes",
    "want": "wants", "need": "needs", "know": "knows",
    "think": "thinks", "see": "sees", "come": "comes",
    "take": "takes", "make": "makes", "say": "says",
    "get": "gets", "give": "gives", "find": "finds",
    "tell": "tells", "call": "calls", "try": "tries",
    "ask": "asks", "feel": "feels", "leave": "leaves",
    "put": "puts", "mean": "means", "keep": "keeps",
    "let": "lets", "begin": "begins", "help": "helps",
    "talk": "talks", "turn": "turns", "start": "starts",
    "show": "shows", "hear": "hears", "run": "runs",
    "move": "moves", "believe": "believes", "bring": "brings",
    "write": "writes", "sit": "sits", "stand": "stands",
    "lose": "loses", "pay": "pays", "meet": "meets",
    "read": "reads", "speak": "speaks", "eat": "eats",
    "drink": "drinks", "sleep": "sleeps", "buy": "buys",
    "sell": "sells", "send": "sends", "learn": "learns",
    "watch": "watches", "teach": "teaches", "study": "studies",
    "love": "loves", "hate": "hates", "wish": "wishes",
    "hope": "hopes", "look": "looks", "seem": "seems",
    # Round 4: more common verbs for noun-subject agreement,
    # modal/to/did form checks and tense rules.
    "bark": "barks", "sing": "sings", "cook": "cooks",
    "explain": "explains", "cry": "cries", "rain": "rains",
    "shine": "shines", "grow": "grows", "fall": "falls",
    "rise": "rises", "happen": "happens", "belong": "belongs",
    "depend": "depends", "arrive": "arrives", "listen": "listens",
    "wait": "waits", "reach": "reaches", "enter": "enters",
    "prefer": "prefers", "agree": "agrees", "buy2": "buys",
    "learn2": "learns", "visit": "visits", "afford": "affords",
    "swim": "swims", "dance": "dances", "smile": "smiles",
    "laugh": "laughs", "open": "opens", "close": "closes",
    "finish": "finishes", "answer": "answers", "question": "questions",
    "follow": "follows", "cross": "crosses", "pass": "passes",
    "fail": "fails", "win": "wins", "draw": "draws",
    "paint": "paints", "build": "builds", "break": "breaks",
    "choose": "chooses", "drive": "drives", "forget": "forgets",
    "wear": "wears", "throw": "throws", "catch": "catches",
    "fly": "flies", "hide": "hides", "ride": "rides",
    "wake": "wakes", "freeze": "freezes", "steal": "steals",
    "shake": "shakes", "know2": "knows", "understand": "understands",
    "believe2": "believes", "own": "owns", "possess": "possesses",
    "consist": "consists", "contain": "contains",
    "include": "includes", "cost": "costs", "weigh": "weighs",
    "measure": "measures", "sound": "sounds", "smell": "smells",
    "taste": "tastes", "matter": "matters", "exist": "exists",
    "remain": "remains", "appear": "appears", "occur": "occurs",
    "wish2": "wishes", "hope2": "hopes", "plan": "plans",
    "decide": "decides", "promise": "promises", "offer": "offers",
    "refuse": "refuses", "manage": "manages", "prepare": "prepares",
    "remember": "remembers", "imagine": "imagines",
}
# Drop the disambiguation keys above (buy/learn/... already exist).
EN_VERBS = {k.rstrip("2"): v for k, v in EN_VERBS.items()}
EN_VERB_3SG = {v: k for k, v in EN_VERBS.items()}
EN_BE_FIX = {
    ("i", "is"): "am", ("i", "are"): "am",
    ("he", "are"): "is", ("she", "are"): "is", ("it", "are"): "is",
    ("they", "is"): "are", ("we", "is"): "are", ("you", "is"): "are",
    ("he", "don't"): "doesn't", ("she", "don't"): "doesn't",
    ("it", "don't"): "doesn't", ("they", "doesn't"): "don't",
    ("we", "doesn't"): "don't", ("you", "doesn't"): "don't",
    ("i", "doesn't"): "don't",
}
EN_PREP_FIX = {  # (word, wrong prep) -> right prep / "" = drop prep
    ("depend", "in"): "on", ("married", "with"): "to",
    ("discuss", "about"): "", ("discussed", "about"): "",
    ("comprise", "of"): "", ("comprises", "of"): "",
    ("depends", "in"): "on", ("depended", "in"): "on",
    ("interested", "for"): "in", ("afraid", "from"): "of",
    ("proud", "from"): "of", ("different", "with"): "from",
    ("depend", "of"): "on", ("depends", "of"): "on",
    ("suffer", "by"): "from", ("suffers", "by"): "from",
    # Round 4 ESL preposition pairs (guarded contexts in rules).
    ("consist", "from"): "of", ("consists", "from"): "of",
    ("senior", "than"): "to", ("junior", "than"): "to",
    ("superior", "than"): "to", ("inferior", "than"): "to",
    ("fond", "for"): "of", ("fond", "in"): "of",
    ("afraid", "with"): "of",
    ("proud", "for"): "of", ("interested", "with"): "in",
    ("married", "by"): "to", ("angry", "against"): "with",
    ("good", "in"): "at", ("bad", "in"): "at",
    ("weak", "in"): "at", ("strong", "in"): "at",
    ("clever", "in"): "at", ("poor", "in"): "at",
    # Round 9 ESL preposition collocations (warning level:
    # several have a defensible variant in some registers).
    ("accused", "for"): "of", ("accustomed", "with"): "to",
    ("addicted", "with"): "to", ("aware", "about"): "of",
    ("complain", "for"): "about", ("complains", "for"): "about",
    ("deprived", "from"): "of", ("engaged", "with"): "to",
    ("excellent", "in"): "at", ("innocent", "from"): "of",
    ("absent", "in"): "from", ("jealous", "from"): "of",
    ("rely", "in"): "on", ("relies", "in"): "on",
    ("scared", "from"): "of", ("worried", "for"): "about",
    ("keen", "for"): "on", ("similar", "with"): "to",
    ("responsible", "of"): "for",
    # Round 10 ESL preposition collocations (warning level).
    ("interested", "about"): "in", ("full", "with"): "of",
    ("describe", "about"): "", ("described", "about"): "",
    ("reach", "to"): "", ("reached", "to"): "",
    ("angry", "on"): "with", ("independent", "from"): "of",
    ("emphasise", "on"): "", ("emphasize", "on"): "",
    # Round 22 bulk verb/adjective/noun + preposition
    # collocations (authored ESL classes; warning level in
    # the handler for heads with a defensible variant).
    ("apologize", "with"): "to", ("apologise", "with"): "to",
    ("apologized", "with"): "to", ("apologised", "with"): "to",
    ("inform", "to"): "", ("informed", "to"): "",
    ("informs", "to"): "",
    ("await", "for"): "", ("awaits", "for"): "",
    ("awaited", "for"): "",
    ("resemble", "with"): "", ("resembles", "with"): "",
    ("resembled", "with"): "", ("resemble", "to"): "",
    ("search", "about"): "for", ("searching", "about"): "for",
    ("obey", "to"): "", ("obeys", "to"): "",
    ("obeyed", "to"): "",
    ("visited", "to"): "", ("visits", "to"): "",
    ("laugh", "on"): "at", ("laughs", "on"): "at",
    ("laughed", "on"): "at", ("laughing", "on"): "at",
    ("smile", "to"): "at", ("smiles", "to"): "at",
    ("smiled", "to"): "at",
    ("shout", "on"): "at", ("shouts", "on"): "at",
    ("shouted", "on"): "at", ("shouting", "on"): "at",
    ("mention", "about"): "", ("mentioned", "about"): "",
    ("mentions", "about"): "",
    ("focus", "in"): "on", ("focused", "in"): "on",
    ("concentrate", "in"): "on",
    ("concentrated", "in"): "on",
    ("specialize", "on"): "in", ("specialise", "on"): "in",
    ("specializes", "on"): "in", ("specialises", "on"): "in",
    ("focuses", "in"): "on", ("concentrates", "in"): "on",
    ("apologizes", "with"): "to",
    ("apologises", "with"): "to",
    ("specialized", "on"): "in", ("specialised", "on"): "in",
    ("major", "on"): "in", ("majored", "on"): "in",
    ("refer", "about"): "to", ("referred", "about"): "to",
    ("deal", "about"): "with", ("dealt", "about"): "with",
    ("rely", "of"): "on", ("relies", "of"): "on",
    ("reliance", "in"): "on",
    ("tired", "with"): "of", ("tired", "from"): "of",
    ("bored", "from"): "with",
    ("satisfied", "from"): "with",
    ("pleased", "from"): "with",
    ("disappointed", "from"): "with",
    ("surprised", "from"): "at", ("amazed", "from"): "at",
    ("shocked", "from"): "by", ("famous", "with"): "for",
    ("allergic", "with"): "to", ("related", "with"): "to",
    ("committed", "with"): "to", ("ashamed", "from"): "of",
    ("guilty", "from"): "of", ("annoyed", "from"): "with",
    ("involved", "to"): "in", ("attached", "with"): "to",
    ("addicted", "in"): "to", ("sensitive", "for"): "to",
    ("resistant", "for"): "to", ("dependent", "of"): "on",
    ("covered", "of"): "with", ("filled", "of"): "with",
    ("composed", "from"): "of", ("lack", "in"): "of",
    ("answer", "of"): "to", ("key", "of"): "to",
    ("reason", "of"): "for", ("solution", "of"): "to",
    ("access", "of"): "to", ("impact", "to"): "on",
    ("influence", "to"): "on",
    ("increase", "of"): "in", ("decrease", "of"): "in",
}
# --- English homophone / tense / ESL rules (deep probe v2) -------
# All guarded: only fire in contexts where the correction is safe.
EN_PAST = {  # base -> past, for yesterday/last-* sentences
    "go": "went", "come": "came", "see": "saw", "do": "did",
    "have": "had",
    "eat": "ate", "buy": "bought", "take": "took", "give": "gave",
    "write": "wrote", "read": "read", "speak": "spoke",
    "meet": "met", "send": "sent", "pay": "paid", "say": "said",
    "get": "got", "make": "made", "find": "found", "tell": "told",
    "leave": "left", "feel": "felt", "bring": "brought",
    "think": "thought", "teach": "taught", "catch": "caught",
    "run": "ran", "sit": "sat", "stand": "stood", "lose": "lost",
    "win": "won", "begin": "began", "drink": "drank",
    "sleep": "slept", "keep": "kept", "hear": "heard",
    # Round 8: more common irregulars for the -ed rule
    # (breaked/choosed/drived/falled/growed/knowed). Verbs
    # with a correct regular variant (learn/burn/spell)
    # are deliberately excluded.
    "break": "broke", "choose": "chose", "drive": "drove",
    "fall": "fell", "grow": "grew", "know": "knew",
    "throw": "threw", "wear": "wore", "tear": "tore",
    "steal": "stole", "wake": "woke", "freeze": "froze",
    "ride": "rode", "hide": "hid", "bite": "bit",
    "shake": "shook", "fly": "flew", "draw": "drew",
    "sing": "sang", "swim": "swam", "forget": "forgot",
    "forgive": "forgave", "understand": "understood",
    "become": "became", "sell": "sold", "build": "built",
    "spend": "spent", "lend": "lent", "bend": "bent",
    "fight": "fought", "seek": "sought", "shine": "shone",
    "shoot": "shot", "stick": "stuck", "strike": "struck",
    "sweep": "swept", "weep": "wept", "deal": "dealt",
    "mean": "meant", "hang": "hung", "slide": "slid",
    "hold": "held", 
}
EN_PARTICIPLE = {  # wrong after have/has/had -> participle
    "went": "gone", "came": "come", "saw": "seen", "did": "done",
    "ate": "eaten", "wrote": "written", "spoke": "spoken",
    "broke": "broken", "chose": "chosen", "drove": "driven",
    "forgot": "forgotten", "gave": "given", "took": "taken",
    "ran": "run", "sang": "sung", "began": "begun",
    "drank": "drunk", "swam": "swum", "wore": "worn",
    "tore": "torn", "grew": "grown", "knew": "known",
    "threw": "thrown", "flew": "flown", "drew": "drawn",
    "fell": "fallen", "hid": "hidden", "bit": "bitten",
    "rode": "ridden", "shook": "shaken", "stole": "stolen",
    "woke": "woken", "froze": "frozen", "beat": "beaten",
    "chose2": "chosen", "drove2": "driven",
}
EN_PARTICIPLE = {k.rstrip("2"): v for k, v in EN_PARTICIPLE.items()}
EN_UNCOUNTABLE = {  # wrong plural -> singular
    "informations": "information", "furnitures": "furniture",
    "advices": "advice", "equipments": "equipment", "luggages": "luggage", "homeworks": "homework",
    "knowledges": "knowledge", "traffics": "traffic",
    "childrens": "children",
    "mans": "men", "womans": "women", "mens": "men",
    "womens": "women", "foots": "feet",
    "tooths": "teeth", "mouses": "mice",
    # Round 4: common ESL uncountable / invariant plurals.
    "softwares": "software", "hardwares": "hardware",
    "feedbacks": "feedback", "sceneries": "scenery",
    "machineries": "machinery", "baggages": "baggage",
    "sheeps": "sheep", "deers": "deer", "aircrafts": "aircraft",
    "staffs": "staff", "trainings": "training",
    "jewelleries": "jewellery", "jewelries": "jewellery",
    "evidences": "evidence", "poetries": "poetry",
    "stationaries": "stationery", "furnitures2": "furniture",
    # Round 9: irregular / -f/-o plurals (wrong plural ->
    # standard plural; both-correct forms like mangos,
    # volcanoes, scarfs, dwarfs deliberately excluded).
    "oxes": "oxen", "geeses": "geese", "wifes": "wives",
    "knifes": "knives", "potatos": "potatoes",
    "tomatos": "tomatoes", "heros": "heroes",
    "echos": "echoes", "criterions": "criteria",
    "phenomenons": "phenomena", "datas": "data",
    "childs": "children", "leafs": "leaves",
    "louses": "lice", "shelfs": "shelves",
    "wolfs": "wolves", "thiefs": "thieves",
    "lifes": "lives", "calfs": "calves", "halfs": "halves",
    "selfs": "selves", "loafs": "loaves",
}
EN_UNCOUNTABLE = {k.rstrip("2"): v for k, v in EN_UNCOUNTABLE.items()}
# True uncountables only: children/men/feet/sheep are countable
# plurals, so "many children" must never be flagged (round 4 FP).
EN_UNCOUNTABLE_BASE = {
    "information", "furniture", "advice", "equipment", "luggage",
    "homework", "knowledge", "traffic", "software", "hardware",
    "feedback", "scenery", "machinery", "baggage", "jewellery",
    "jewelry", "poetry", "stationery", "money", "water", "rice",
    "sugar", "salt", "milk", "work", "weather", "music", "oil",
    "electricity", "bread", "butter", "tea", "coffee", "news",
    "progress", "research", "evidence", "violence", "patience",
    "courage", "happiness", "health", "wealth", "education",
}
EN_COMPARATIVES = {
    "better", "worse", "bigger", "smaller", "taller", "shorter",
    "faster", "slower", "easier", "harder", "happier", "older",
    "younger", "richer", "poorer", "stronger", "weaker",
    "longer", "higher", "lower", "greater", "less",
    # 2026-12-22 teaching round: more + comparative is always
    # wrong for regular -er adjectives too.
    "sweeter", "kinder", "nicer", "smarter", "brighter",
    "darker", "lighter", "heavier", "busier", "prettier",
    "funnier", "hotter", "colder", "warmer", "cooler", "softer",
    "louder", "quieter", "quicker", "nearer", "farther",
    "further", "cleaner", "dirtier", "safer", "braver", "wider",
    "narrower", "thicker", "thinner", "deeper", "cheaper",
    "fuller", "healthier", "luckier", "angrier", "hungrier",
    "sleepier", "lazier", "crazier", "simpler", "gentler",
    "prouder", "earlier", "later", "sooner", "fatter",
    "sadder", "gladder", "wetter", "drier", "dryer",
}
# it's + noun (possessive needed) vs it's + adjective/verb (correct)
EN_POSSESSIVE_NOUNS = {
    "tail", "name", "color", "colour", "size", "price", "cover",
    "owner", "capital", "population", "length", "height", "weight",
    "surface", "edge", "corner", "top", "bottom", "side", "end",
    "beginning", "purpose", "value", "quality", "shape", "taste",
}
EN_YOURE_ADJ = {
    "welcome", "right", "wrong", "late", "early", "ready", "sure",
    "tired", "free", "safe", "lucky",
}
# more + short adjective -> comparative (more wide -> wider);
# only flagged when "than" follows or the adjective ends the
# clause, so "more happy people" (more numerous) is left alone.
EN_MORE_ADJ = {
    "wide": "wider", "fast": "faster", "heavy": "heavier",
    "tall": "taller", "small": "smaller", "big": "bigger",
    "happy": "happier", "easy": "easier", "hard": "harder",
    "long": "longer", "short": "shorter", "young": "younger",
    "old": "older", "rich": "richer", "poor": "poorer",
    "strong": "stronger", "weak": "weaker", "high": "higher",
    "low": "lower", "slow": "slower", "hot": "hotter",
    "cold": "colder", "warm": "warmer", "cool": "cooler",
    "dark": "darker", "bright": "brighter", "clean": "cleaner",
    "dirty": "dirtier", "busy": "busier", "pretty": "prettier",
    "funny": "funnier", "early": "earlier", "late": "later",
    "great": "greater", "deep": "deeper", "thick": "thicker",
    "thin": "thinner", "fat": "fatter", "sad": "sadder",
    "glad": "gladder", "brave": "braver", "safe": "safer",
    "large": "larger", "nice": "nicer", "fine": "finer",
    "simple": "simpler", "gentle": "gentler", "narrow": "narrower",
    "clever": "cleverer", "quiet": "quieter", "proud": "prouder",
    "kind": "kinder", "sweet": "sweeter", "fresh": "fresher", "soft": "softer", "rough": "rougher", "smooth": "smoother",
    "sharp": "sharper", "cheap": "cheaper", "dear": "dearer",
    "near": "nearer", "far": "farther", "soon": "sooner",
    "often": "oftener",
}
EN_SUPERLATIVES = {
    "tallest", "biggest", "smallest", "happiest", "easiest",
    "fastest", "slowest", "hardest", "longest", "shortest",
    "youngest", "oldest", "richest", "poorest", "strongest",
    "weakest", "highest", "lowest", "greatest", "best",
    "worst", "busiest", "prettiest", "funniest", "earliest",
    "latest", "heaviest", "widest", "deepest", "thickest",
    "thinnest", "fattest", "saddest", "bravest", "safest",
    "largest", "nicest", "simplest", "kindest", "sweetest",
    "freshest", "softest", "roughest", "sharpest", "cheapest",
    "nearest", "farthest", "brightest", "darkest", "cleanest",
    "dirtiest", "hottest", "coldest", "warmest", "coolest",
    "cleverest", "quietest", "proudest",
}
# Stative verbs: progressive is an ESL error (is knowing -> knows).
EN_STATIVE_ING = {
    "knowing": "know", "understanding": "understand",
    "believing": "believe", "owning": "own",
    "belonging": "belong", "consisting": "consist",
    "containing": "contain", "depending": "depend",
    "mattering": "matter", "existing": "exist",
    "seeming": "seem", "possessing": "possess",
}
EN_PLURAL_WAS_GUARD = {  # ends in s but singular
    "news", "physics", "mathematics", "economics", "politics",
    "series", "species", "business", "class", "glass", "gas",
    "bus", "status", "analysis", "basis", "crisis",
}
# Bengali person-verb agreement (warning level): pronoun -> wrong
# future forms -> right form. Curated common verbs only.
# (আমি/আমরা, তুমি/সে/তারা, আপনি/আপনারা) future forms.
_BN_FUTURE_TRIPLES = [
    ("যাব", "যাবে", "যাবেন"), ("করব", "করবে", "করবেন"),
    ("খাব", "খাবে", "খাবেন"), ("আসব", "আসবে", "আসবেন"),
    ("দেব", "দেবে", "দেবেন"), ("নেব", "নেবে", "নেবেন"),
    ("পারব", "পারবে", "পারবেন"), ("বলব", "বলবে", "বলবেন"),
    ("দেখব", "দেখবে", "দেখবেন"), ("শুনব", "শুনবে", "শুনবেন"),
    ("পড়ব", "পড়বে", "পড়বেন"), ("লিখব", "লিখবে", "লিখবেন"),
    ("খেলব", "খেলবে", "খেলবেন"), ("থাকব", "থাকবে", "থাকবেন"),
    ("হব", "হবে", "হবেন"), ("পাব", "পাবে", "পাবেন"),
    ("চাইব", "চাইবে", "চাইবেন"), ("জানব", "জানবে", "জানবেন"),
    ("বুঝব", "বুঝবে", "বুঝবেন"), ("শিখব", "শিখবে", "শিখবেন"),
    # Round 6: more common future paradigms (গাইব/কাটব/ফিরব/
    # বসব/আঁকব class was missing from person agreement).
    ("গাইব", "গাইবে", "গাইবেন"), ("কাটব", "কাটবে", "কাটবেন"),
    ("ফিরব", "ফিরবে", "ফিরবেন"), ("বসব", "বসবে", "বসবেন"),
    ("আঁকব", "আঁকবে", "আঁকবেন"), ("চলব", "চলবে", "চলবেন"),
    ("উঠব", "উঠবে", "উঠবেন"), ("ঘুমাব", "ঘুমাবে", "ঘুমাবেন"),
    ("কিনব", "কিনবে", "কিনবেন"), ("ধরব", "ধরবে", "ধরবেন"),
    ("রাখব", "রাখবে", "রাখবেন"), ("হাঁটব", "হাঁটবে", "হাঁটবেন"),
    ("দৌড়াব", "দৌড়াবে", "দৌড়াবেন"),
("রাঁধব", "রাঁধবে", "রাঁধবেন"),
    ("ধুব", "ধুবে", "ধুবেন"), ("শুব", "শুবে", "শুবেন"),
    ("নাচব", "নাচবে", "নাচবেন"), ("কাঁদব", "কাঁদবে", "কাঁদবেন"),
    ("হাসব", "হাসবে", "হাসবেন"), ("নামব", "নামবে", "নামবেন"),
    ("ছাড়ব", "ছাড়বে", "ছাড়বেন"), ("মানব", "মানবে", "মানবেন"),
    ("ভাবব", "ভাববে", "ভাববেন"), ("ডাকব", "ডাকবে", "ডাকবেন"),
    ("খুঁজব", "খুঁজবে", "খুঁজবেন"), ("বানাব", "বানাবে", "বানাবেন"),
    ("শেখাব", "শেখাবে", "শেখাবেন"), ("দেখাব", "দেখাবে", "দেখাবেন"),
    ("বোঝাব", "বোঝাবে", "বোঝাবেন"), ("করাব", "করাবে", "করাবেন"),
    # Round 10: causative / more future paradigms.
    ("পাঠাব", "পাঠাবে", "পাঠাবেন"), ("জানাব", "জানাবে", "জানাবেন"),
    ("তুলব", "তুলবে", "তুলবেন"), ("ভাঙব", "ভাঙবে", "ভাঙবেন"),
    ("জিতব", "জিতবে", "জিতবেন"), ("বাঁচব", "বাঁচবে", "বাঁচবেন"),
    ("ফেলব", "ফেলবে", "ফেলবেন"), ("গড়ব", "গড়বে", "গড়বেন"),
    ("হারব", "হারবে", "হারবেন"), ("লড়ব", "লড়বে", "লড়বেন"),
    ("খাটব", "খাটবে", "খাটবেন"), ("মরব", "মরবে", "মরবেন"),
    ("হাসাব", "হাসাবে", "হাসাবেন"), ("কাঁদাব", "কাঁদাবে", "কাঁদাবেন"),
    ("নাচাব", "নাচাবে", "নাচাবেন"), ("বসাব", "বসাবে", "বসাবেন"),
    ("নামাব", "নামাবে", "নামাবেন"), ("ফেরাব", "ফেরাবে", "ফেরাবেন"),
]
BN_PERSON_VERB = {"আমি": {}, "আমরা": {}, "তুমি": {},
                  "সে": {}, "তারা": {}, "আপনি": {}, "আপনারা": {},
                  "তুই": {}, "তিনি": {}, "তাঁরা": {},
                  # Round 12: তোমরা (তুমি-forms), ওরা/এরা/যারা/
                  # ও/এ (সে-forms) were missing entirely.
                  "তোমরা": {}, "ওরা": {}, "এরা": {}, "যারা": {},
                  "ও": {}, "এ": {}}
for _f1, _f2, _f3 in _BN_FUTURE_TRIPLES:
    # আমি-form also spelled with ো (যাবো), তুই-form stem+বি
    # (যাবি), তিনি/তাঁরা take the আপনি-form (যাবেন).
    _f1o, _ftui = _f1 + "ো", _f1 + "ি"
    for _pron in ("আমি", "আমরা"):
        BN_PERSON_VERB[_pron][_f2] = _f1
        BN_PERSON_VERB[_pron][_f3] = _f1
        BN_PERSON_VERB[_pron][_ftui] = _f1
    for _pron in ("তুমি", "তোমরা", "সে", "তারা", "ওরা",
                  "এরা", "যারা", "ও", "এ"):
        BN_PERSON_VERB[_pron][_f1] = _f2
        BN_PERSON_VERB[_pron][_f1o] = _f2
        BN_PERSON_VERB[_pron][_f3] = _f2
        BN_PERSON_VERB[_pron][_ftui] = _f2
    for _pron in ("আপনি", "আপনারা", "তিনি", "তাঁরা"):
        BN_PERSON_VERB[_pron][_f1] = _f3
        BN_PERSON_VERB[_pron][_f1o] = _f3
        BN_PERSON_VERB[_pron][_f2] = _f3
        BN_PERSON_VERB[_pron][_ftui] = _f3
    for _wrong in (_f1, _f1o, _f2, _f3):
        BN_PERSON_VERB["তুই"][_wrong] = _ftui
# Present/past/continuous: (আমি/আমরা, তুমি, সে/তারা, আপনি/আপনারা)
_BN_VERB_QUADS = [
    ("যাই", "যাও", "যায়", "যান"), ("করি", "করো", "করে", "করেন"),
    ("পড়ি", "পড়ো", "পড়ে", "পড়েন"), ("খাই", "খাও", "খায়", "খান"),
    ("আসি", "আসো", "আসে", "আসেন"), ("বলি", "বলো", "বলে", "বলেন"),
    ("দেখি", "দেখো", "দেখে", "দেখেন"), ("শুনি", "শুনো", "শুনে", "শুনেন"),
    ("লিখি", "লেখো", "লেখে", "লেখেন"), ("খেলি", "খেলো", "খেলে", "খেলেন"),
    ("থাকি", "থাকো", "থাকে", "থাকেন"), ("জানি", "জানো", "জানে", "জানেন"),
    ("বুঝি", "বোঝো", "বোঝে", "বোঝেন"), ("শিখি", "শেখো", "শেখে", "শেখেন"),
    ("পারি", "পারো", "পারে", "পারেন"), ("চাই", "চাও", "চায়", "চান"),
    ("দিই", "দাও", "দেয়", "দেন"), ("নিই", "নাও", "নেয়", "নেন"),
    ("হই", "হও", "হয়", "হন"), ("আছি", "আছো", "আছে", "আছেন"),
    # Round 11 য়/ই verbs: পাওয়া/রওয়া present paradigms.
    ("পাই", "পাও", "পায়", "পান"), ("রই", "রও", "রয়", "রন"),
    # Round 12 য়-verbs: শোয়া/বওয়া/সওয়া/ধাওয়া. আপনি-form =
    # সে-form (colloquial-neutral; শোন is 'listen!', ধান is
    # 'paddy', বন is 'forest' — never suggested here).
    ("শুই", "শোও", "শোয়", "শোয়"), ("বই", "বও", "বয়", "বয়"),
    ("সই", "সও", "সয়", "সয়"), ("ধাই", "ধাও", "ধায়", "ধায়"),
    ("গেলাম", "গেলে", "গেল", "গেলেন"),
    ("করলাম", "করলে", "করল", "করলেন"),
    ("খেলাম", "খেলে", "খেল", "খেলেন"),
    ("আসলাম", "আসলে", "আসল", "আসলেন"),
    ("বললাম", "বললে", "বলল", "বললেন"),
    ("দেখলাম", "দেখলে", "দেখল", "দেখলেন"),
    ("করছি", "করছো", "করছে", "করছেন"),
    ("যাচ্ছি", "যাচ্ছো", "যাচ্ছে", "যাচ্ছেন"),
    ("আসছি", "আসছো", "আসছে", "আসছেন"),
    ("খাচ্ছি", "খাচ্ছো", "খাচ্ছে", "খাচ্ছেন"),
    ("পড়ছি", "পড়ছো", "পড়ছে", "পড়ছেন"),
    ("লিখছি", "লিখছো", "লিখছে", "লিখছেন"),
    ("করেছি", "করেছো", "করেছে", "করেছেন"),
    ("গিয়েছি", "গিয়েছো", "গিয়েছে", "গিয়েছেন"),
    ("খেয়েছি", "খেয়েছো", "খেয়েছে", "খেয়েছেন"),
    ("দেখেছি", "দেখেছো", "দেখেছে", "দেখেছেন"),
    ("শুনছি", "শুনছো", "শুনছে", "শুনছেন"),
    ("দেখছি", "দেখছো", "দেখছে", "দেখছেন"),
    ("খেলছি", "খেলছো", "খেলছে", "খেলছেন"),
    ("থাকছি", "থাকছো", "থাকছে", "থাকছেন"),
    ("বুঝছি", "বুঝছো", "বুঝছে", "বুঝছেন"),
    ("শিখছি", "শিখছো", "শিখছে", "শিখছেন"),
    ("বলছি", "বলছো", "বলছে", "বলছেন"),
    ("দিচ্ছি", "দিচ্ছো", "দিচ্ছে", "দিচ্ছেন"),
    ("নিচ্ছি", "নিচ্ছো", "নিচ্ছে", "নিচ্ছেন"),
    ("হচ্ছি", "হচ্ছো", "হচ্ছে", "হচ্ছেন"),
    # Round 9: more present/past paradigms (ঘুমানো/কেনা/
    # রাঁধা/নাচা/হাঁটা/গাওয়া; past কিনলাম/ঘুমালাম/ফিরলাম/
    # হাসলাম; ছিলাম paradigm).
    ("ঘুমাই", "ঘুমাও", "ঘুমায়", "ঘুমান"),
    ("কিনি", "কেনো", "কেনে", "কেনেন"),
    ("রাঁধি", "রাঁধো", "রাঁধে", "রাঁধেন"),
    ("নাচি", "নাচো", "নাচে", "নাচেন"),
    ("হাঁটি", "হাঁটো", "হাঁটে", "হাঁটেন"),
    ("গাই", "গাও", "গায়", "গান"),
    ("কিনলাম", "কিনলে", "কিনল", "কিনলেন"),
    ("ঘুমালাম", "ঘুমালে", "ঘুমাল", "ঘুমালেন"),
    ("ফিরলাম", "ফিরলে", "ফিরল", "ফিরলেন"),
    ("হাসলাম", "হাসলে", "হাসল", "হাসলেন"),
    ("ছিলাম", "ছিলে", "ছিল", "ছিলেন"),
    # Round 10 present paradigms (বসা/চলা/ওঠা/নামা/ফেরা/আঁকা/
    # ধরা/রাখা/ডাকা/কাঁদা/হাসা/কাটা/ছাড়া/মানা/ভাবা/খোঁজা).
    ("বসি", "বসো", "বসে", "বসেন"), ("চলি", "চলো", "চলে", "চলেন"),
    ("উঠি", "ওঠো", "ওঠে", "ওঠেন"), ("নামি", "নামো", "নামে", "নামেন"),
    ("ফিরি", "ফেরো", "ফেরে", "ফেরেন"), ("আঁকি", "আঁকো", "আঁকে", "আঁকেন"),
    ("ধরি", "ধরো", "ধরে", "ধরেন"), ("রাখি", "রাখো", "রাখে", "রাখেন"),
    ("ডাকি", "ডাকো", "ডাকে", "ডাকেন"), ("কাঁদি", "কাঁদো", "কাঁদে", "কাঁদেন"),
    ("হাসি", "হাসো", "হাসে", "হাসেন"), ("কাটি", "কাটো", "কাটে", "কাটেন"),
    ("ছাড়ি", "ছাড়ো", "ছাড়ে", "ছাড়েন"), ("মানি", "মানো", "মানে", "মানেন"),
    ("ভাবি", "ভাবো", "ভাবে", "ভাবেন"), ("খুঁজি", "খোঁজো", "খোঁজে", "খোঁজেন"),
    # Round 10 past paradigms.
    ("বসলাম", "বসলে", "বসল", "বসলেন"),
    ("উঠলাম", "উঠলে", "উঠল", "উঠলেন"),
    ("কাটলাম", "কাটলে", "কাটল", "কাটলেন"),
    ("ধরলাম", "ধরলে", "ধরল", "ধরলেন"),
    ("রাখলাম", "রাখলে", "রাখল", "রাখলেন"),
    ("ডাকলাম", "ডাকলে", "ডাকল", "ডাকলেন"),
    ("কাঁদলাম", "কাঁদলে", "কাঁদল", "কাঁদলেন"),
    ("নাচলাম", "নাচলে", "নাচল", "নাচলেন"),
    ("চললাম", "চললে", "চলল", "চললেন"),
    ("নামলাম", "নামলে", "নামল", "নামলেন"),
    ("ছাড়লাম", "ছাড়লে", "ছাড়ল", "ছাড়লেন"),
    ("ভাবলাম", "ভাবলে", "ভাবল", "ভাবলেন"),
    # Round 10 continuous paradigms.
    ("বসছি", "বসছো", "বসছে", "বসছেন"),
    ("চলছি", "চলছো", "চলছে", "চলছেন"),
    ("উঠছি", "উঠছো", "উঠছে", "উঠছেন"),
    ("নামছি", "নামছো", "নামছে", "নামছেন"),
    ("ধরছি", "ধরছো", "ধরছে", "ধরছেন"),
    ("রাখছি", "রাখছো", "রাখছে", "রাখছেন"),
    ("ডাকছি", "ডাকছো", "ডাকছে", "ডাকছেন"),
    ("কাঁদছি", "কাঁদছো", "কাঁদছে", "কাঁদছেন"),
    ("হাসছি", "হাসছো", "হাসছে", "হাসছেন"),
    ("নাচছি", "নাচছো", "নাচছে", "নাচছেন"),
    ("ঘুমাচ্ছি", "ঘুমাচ্ছো", "ঘুমাচ্ছে", "ঘুমাচ্ছেন"),
    ("কিনছি", "কিনছো", "কিনছে", "কিনছেন"),
    ("রাঁধছি", "রাঁধছো", "রাঁধছে", "রাঁধছেন"),
    ("গাইছি", "গাইছো", "গাইছে", "গাইছেন"),
    ("হাঁটছি", "হাঁটছো", "হাঁটছে", "হাঁটছেন"),
    ("ফিরছি", "ফিরছো", "ফিরছে", "ফিরছেন"),
    ("কাটছি", "কাটছো", "কাটছে", "কাটছেন"),
    ("আঁকছি", "আঁকছো", "আঁকছে", "আঁকছেন"),
    # Round 10 perfect paradigms.
    ("বসেছি", "বসেছো", "বসেছে", "বসেছেন"),
    ("উঠেছি", "উঠেছো", "উঠেছে", "উঠেছেন"),
    ("কিনেছি", "কিনেছো", "কিনেছে", "কিনেছেন"),
    ("এঁকেছি", "এঁকেছো", "এঁকেছে", "এঁকেছেন"),
    ("কেটেছি", "কেটেছো", "কেটেছে", "কেটেছেন"),
    ("ধরেছি", "ধরেছো", "ধরেছে", "ধরেছেন"),
    ("রেখেছি", "রেখেছো", "রেখেছে", "রেখেছেন"),
    ("ছেড়েছি", "ছেড়েছো", "ছেড়েছে", "ছেড়েছেন"),
    ("ডেকেছি", "ডেকেছো", "ডেকেছে", "ডেকেছেন"),
    ("কেঁদেছি", "কেঁদেছো", "কেঁদেছে", "কেঁদেছেন"),
    ("হেসেছি", "হেসেছো", "হেসেছে", "হেসেছেন"),
    ("নেচেছি", "নেচেছো", "নেচেছে", "নেচেছেন"),
    ("ফিরেছি", "ফিরেছো", "ফিরেছে", "ফিরেছেন"),
    ("ঘুমিয়েছি", "ঘুমিয়েছো", "ঘুমিয়েছে", "ঘুমিয়েছেন"),
    ("গেয়েছি", "গেয়েছো", "গেয়েছে", "গেয়েছেন"),
    ("হেঁটেছি", "হেঁটেছো", "হেঁটেছে", "হেঁটেছেন"),
    # Round 13 present paradigms.
    ("জিতি", "জেতো", "জেতে", "জেতেন"),
    ("দৌড়াই", "দৌড়াও", "দৌড়ায়", "দৌড়ান"),
    ("লাফাই", "লাফাও", "লাফায়", "লাফান"),
    ("ছুটি", "ছোটো", "ছোটে", "ছোটেন"),
    ("টানি", "টানো", "টানে", "টানেন"),
    ("বাজি", "বাজো", "বাজে", "বাজেন"),
    ("ঝুলি", "ঝুলো", "ঝোলে", "ঝোলেন"),
    # Round 22 bulk paradigms: চড়া/খোলা/ধোয়া/বাঁধা/মোছা/
    # বোনা/হারা/বাঁচা/মরা/জ্বলা/নেভা/ফোটা/ঝরা/পালা/চেনা/
    # মানা-class + continuous দৌড়ানো/লাফানো/চড়া/খোলা.
    ("চড়ি", "চড়ো", "চড়ে", "চড়েন"),
    ("খুলি", "খোলো", "খোলে", "খোলেন"),
    ("ধুই", "ধোও", "ধোয়", "ধোন"),
    ("বাঁধি", "বাঁধো", "বাঁধে", "বাঁধেন"),
    ("মুছি", "মোছো", "মোছে", "মোছেন"),
    ("বুনি", "বোনো", "বোনে", "বোনেন"),
    ("হারি", "হারো", "হারে", "হারেন"),
    ("বাঁচি", "বাঁচো", "বাঁচে", "বাঁচেন"),
    ("মরি", "মরো", "মরে", "মরেন"),
    ("জ্বলি", "জ্বলো", "জ্বলে", "জ্বলেন"),
    ("নিভি", "নেভো", "নেভে", "নেভেন"),
    ("ফুটি", "ফোটো", "ফোটে", "ফোটেন"),
    ("ঝরি", "ঝরো", "ঝরে", "ঝরেন"),
    ("পালি", "পালো", "পালে", "পালেন"),
    ("চিনি", "চেনো", "চেনে", "চেনেন"),
    ("সাজি", "সাজো", "সাজে", "সাজেন"),
    ("বাজাই", "বাজাও", "বাজায়", "বাজান"),
    ("থামি", "থামো", "থামে", "থামেন"),
    ("জাগি", "জাগো", "জাগে", "জাগেন"),
    ("ভিজি", "ভেজো", "ভেজে", "ভেজেন"),
    ("শুকাই", "শুকাও", "শুকায়", "শুকান"),
    ("পচি", "পচো", "পচে", "পচেন"),
    ("গলি", "গলো", "গলে", "গলেন"),
    ("দৌড়াচ্ছি", "দৌড়াচ্ছো", "দৌড়াচ্ছে", "দৌড়াচ্ছেন"),
    ("লাফাচ্ছি", "লাফাচ্ছো", "লাফাচ্ছে", "লাফাচ্ছেন"),
    ("চড়ছি", "চড়ছো", "চড়ছে", "চড়ছেন"),
    ("খুলছি", "খুলছো", "খুলছে", "খুলছেন"),
    ("ধুচ্ছি", "ধুচ্ছো", "ধুচ্ছে", "ধুচ্ছেন"),
    ("বাঁধছি", "বাঁধছো", "বাঁধছে", "বাঁধছেন"),
    ("হারছি", "হারছো", "হারছে", "হারছেন"),
    ("চড়লাম", "চড়লে", "চড়ল", "চড়লেন"),
    ("খুললাম", "খুললে", "খুলল", "খুললেন"),
    ("ধুলাম", "ধুলে", "ধুল", "ধুলেন"),
    ("বাঁধলাম", "বাঁধলে", "বাঁধল", "বাঁধলেন"),
    ("হারলাম", "হারলে", "হারল", "হারলেন"),
    ("থামলাম", "থামলে", "থামল", "থামলেন"),
    ("জাগলাম", "জাগলে", "জাগল", "জাগলেন"),
    ("সাজলাম", "সাজলে", "সাজল", "সাজলেন"),
    ("চিনলাম", "চিনলে", "চিনল", "চিনলেন"),
]
for _quad in _BN_VERB_QUADS:
    for _prons, _form in ((("আমি", "আমরা"), _quad[0]),
                          (("তুমি", "তোমরা"), _quad[1]),
                          (("সে", "তারা", "ওরা", "এরা", "যারা",
                            "ও", "এ"), _quad[2]),
                          (("আপনি", "আপনারা", "তিনি", "তাঁরা"),
                           _quad[3])):
        for _pron in _prons:
            for _wrong in _quad:
                if _wrong != _form:
                    BN_PERSON_VERB[_pron][_wrong] = _form
for _quad in _BN_VERB_QUADS:
    _tumi = _quad[1]
    if _tumi.endswith("ো") and (
            _tumi[:-1].endswith("ছ")
            or _tumi[:-1].endswith("েছ")):
        _variant = _tumi[:-1]
        for _prons, _form in (
                (("আমি", "আমরা"), _quad[0]),
                (("সে", "তারা", "ওরা", "এরা", "যারা",
                  "ও", "এ"), _quad[2]),
                (("আপনি", "আপনারা", "তিনি", "তাঁরা"),
                 _quad[3])):
            for _pron in _prons:
                BN_PERSON_VERB[_pron][
                    _norm_bn(_variant)] = _form
        # তুই continuous/perfect: যাচ্ছ -> যাচ্ছিস,
        # করেছ -> করেছিস.
        BN_PERSON_VERB["তুই"][_norm_bn(_variant)] = \
            _variant + "িস"
# গান is also the noun 'song' (সে গান গায়): never flag it as
# a wrong verb form.
for _pron in BN_PERSON_VERB:
    BN_PERSON_VERB[_pron].pop("গান", None)
    # হাসি is also the noun 'laughter' (সে হাসি মুখে এল):
    # never flag it as a wrong verb form.
    BN_PERSON_VERB[_pron].pop("হাসি", None)
    # পান is also the noun 'betel leaf' (সে পান খায়).
    BN_PERSON_VERB[_pron].pop("পান", None)
    # ধোন/বোন are also nouns (সে ধোন... rare; বোন 'sister'
    # সে বোন নিয়ে এল): never verb-flag them.
    BN_PERSON_VERB[_pron].pop("ধোন", None)
    BN_PERSON_VERB[_pron].pop("বোন", None)
    # চিনি is also 'sugar' (সে চিনি খায়), হারি/মরি rare.
    BN_PERSON_VERB[_pron].pop("চিনি", None)
    # গলি 'lane' / পালি 'Pali language' are nouns
    # (সে গলি নিয়ে কথা বলল, সে পালি পড়ে).
    BN_PERSON_VERB[_pron].pop("গলি", None)
    BN_PERSON_VERB[_pron].pop("পালি", None)
    # বই 'book' / সই 'signature' are nouns in most slots
    # (সে বই পড়ে, সে সই করল): only the slot rules below
    # (বোঝা বই, কষ্ট সই sentence-final) may flag them.
    BN_PERSON_VERB[_pron].pop("বই", None)
    BN_PERSON_VERB[_pron].pop("সই", None)
# হওয়া past: সে হলাম -> হলো, তিনি হলো -> হলেন. হলে is the
# conditional (আমি সফল হলে...), so it is never mapped.
for _pron, _wrong, _right in (
        ("সে", "হলাম", "হলো"), ("তারা", "হলাম", "হলো"),
        ("তিনি", "হলাম", "হলেন"), ("তিনি", "হলো", "হলেন"),
        ("তাঁরা", "হলো", "হলেন"), ("আপনি", "হলো", "হলেন"),
        ("আপনারা", "হলো", "হলেন"), ("আমি", "হলো", "হলাম"),
        ("আমরা", "হলো", "হলাম")):
    BN_PERSON_VERB[_pron][_wrong] = _right
# কিনে/চিনে in a finite slot (তুমি কী কিনে -> কেনো,
# আপনি বই কিনে -> কেনেন): কিনে is the conjunctive form,
# so it is not a quad member and needs its own map.
for _pron, _right in (("আমি", "কিনি"), ("আমরা", "কিনি"),
                      ("তুমি", "কেনো"), ("তোমরা", "কেনো"),
                      ("সে", "কেনে"), ("ওরা", "কেনে"),
                      ("এরা", "কেনে"), ("ও", "কেনে"),
                      ("তারা", "কেনে"), ("আপনি", "কেনেন"),
                      ("আপনারা", "কেনেন"),
                      ("তিনি", "কেনেন"), ("তাঁরা", "কেনেন")):
    BN_PERSON_VERB[_pron]["কিনে"] = _right
# Round 11: দেই is the colloquial আমি-form of দেওয়া; after
# সে/তুমি/আপনি it must be দেয়/দাও/দেন (সে টাকা দেই -> দেয়).
for _pron, _right in (("তুমি", "দাও"), ("তোমরা", "দাও"),
                      ("সে", "দেয়"), ("ওরা", "দেয়"),
                      ("এরা", "দেয়"), ("ও", "দেয়"),
                      ("তারা", "দেয়"), ("আপনি", "দেন"),
                      ("আপনারা", "দেন"), ("তিনি", "দেন"),
                      ("তাঁরা", "দেন")):
    BN_PERSON_VERB[_pron]["দেই"] = _right
# Round 10 আপনি/তিনি imperative: আপনি বসো -> বসুন,
# আপনি বলো -> বলুন (তুমি-form after আপনি/তিনি is wrong).
for _wrong, _right in (
        ("বসো", "বসুন"), ("বলো", "বলুন"), ("পড়ো", "পড়ুন"),
        ("আসো", "আসুন"), ("শুনো", "শুনুন"), ("দেখো", "দেখুন"),
        ("লেখো", "লিখুন"), ("চলো", "চলুন"), ("দাঁড়াও", "দাঁড়ান"),
        ("হাসো", "হাসুন"), ("ডাকো", "ডাকুন"), ("কাঁদো", "কাঁদুন"),
        ("ধরো", "ধরুন"), ("রাখো", "রাখুন"), ("ছাড়ো", "ছাড়ুন"),
        ("কাটো", "কাটুন"), ("আঁকো", "আঁকুন"), ("ফেরো", "ফিরুন"),
        ("ওঠো", "উঠুন"), ("নামো", "নামুন"), ("মানো", "মানুন"),
        ("ভাবো", "ভাবুন"), ("খোঁজো", "খুঁজুন"), ("শেখাও", "শেখান"),
        ("দেখাও", "দেখান"), ("পাঠাও", "পাঠান"), ("জানাও", "জানান"),
        ("তোলো", "তুলুন"), ("ফেলো", "ফেলুন"), ("ভাঙো", "ভাঙুন"),
        ("জেতো", "জিতুন"), ("খেলো", "খেলুন"), ("থাকো", "থাকুন"),
        ("জানো", "জানুন"), ("বোঝো", "বুঝুন"), ("শেখো", "শিখুন"),
        ("রাঁধো", "রাঁধুন"), ("নাচো", "নাচুন"), ("হাঁটো", "হাঁটুন"),
        ("করো", "করুন"), ("দাও", "দিন"), ("নাও", "নিন")):
    for _pron in ("আপনি", "আপনারা", "তিনি", "তাঁরা"):
        BN_PERSON_VERB[_pron][_wrong] = _right
# তুই imperative (তুই যাও -> যা, তুই করো -> কর): warning only.
for _wrong, _right in (
        ("যাও", "যা"), ("করো", "কর"), ("খাও", "খা"),
        ("আসো", "আয়"), ("বলো", "বল"), ("দেখো", "দেখ"),
        ("শুনো", "শোন"), ("পড়ো", "পড়"), ("লেখো", "লেখ"),
        ("খেলো", "খেল"), ("থাকো", "থাক"), ("জানো", "জান"),
        ("বোঝো", "বোঝ"), ("শেখো", "শেখ"), ("পারো", "পার"),
        ("দাও", "দে"), ("নাও", "নে"), ("হও", "হ"),
        ("ঘুমাও", "ঘুমা"), ("কেনো", "কেন"), ("রাঁধো", "রাঁধ"),
        ("নাচো", "নাচ"), ("হাঁটো", "হাঁট"), ("গাও", "গা"),
        ("বসো", "বস"), ("চলো", "চল"), ("ওঠো", "ওঠ"),
        ("নামো", "নাম"), ("কাটো", "কাট"), ("ধরো", "ধর"),
        ("রাখো", "রাখ"), ("ডাকো", "ডাক"), ("কাঁদো", "কাঁদ"),
        ("হাসো", "হাস"), ("ছাড়ো", "ছাড়"), ("আঁকো", "আঁক"),
        ("ফেরো", "ফের"), ("মানো", "মান"), ("ভাবো", "ভাব"),
        ("খোঁজো", "খোঁজ"), ("দাঁড়াও", "দাঁড়া"),
        ("পাঠাও", "পাঠা"), ("জানাও", "জানা"), ("তোলো", "তোল"),
        ("ফেলো", "ফেল"), ("ভাঙো", "ভাঙ"), ("জেতো", "জেত"),
        ("শেখাও", "শেখা"), ("দেখাও", "দেখা")):
    BN_PERSON_VERB["তুই"][_wrong] = _right
# ওঠি/ওঠলাম spelling variant of উঠি/উঠলাম paradigm.
for _pron, _right in (("তুমি", "ওঠো"), ("সে", "ওঠে"),
                      ("তারা", "ওঠে"), ("আপনি", "ওঠেন"),
                      ("আপনারা", "ওঠেন"), ("তিনি", "ওঠেন"),
                      ("তাঁরা", "ওঠেন")):
    BN_PERSON_VERB[_pron]["ওঠি"] = _right
BN_PERSON_VERB = {
    _norm_bn(k): {_norm_bn(a): _norm_bn(b) for a, b in v.items()}
    for k, v in BN_PERSON_VERB.items()}
# Round 13 collision cleanup (see above): drop any mapping
# whose "wrong" form is a correct form for that pronoun group
# in some paradigm. Correct spelling is never flagged.
_BN_CORRECT_FORMS = {
    "আমি": set(), "আমরা": set(), "তুমি": set(), "তোমরা": set(),
    "সে": set(), "তারা": set(), "ওরা": set(), "এরা": set(),
    "যারা": set(), "ও": set(), "এ": set(), "আপনি": set(),
    "আপনারা": set(), "তিনি": set(), "তাঁরা": set(), "তুই": set()}
for _q in _BN_VERB_QUADS:
    for _prons, _form in ((("আমি", "আমরা"), _q[0]),
                          (("তুমি", "তোমরা"), _q[1]),
                          (("সে", "তারা", "ওরা", "এরা", "যারা",
                            "ও", "এ"), _q[2]),
                          (("আপনি", "আপনারা", "তিনি", "তাঁরা"),
                           _q[3])):
        for _pron in _prons:
            _BN_CORRECT_FORMS[_pron].add(_norm_bn(_form))
for _f1, _f2, _f3 in _BN_FUTURE_TRIPLES:
    for _prons, _forms in ((("আমি", "আমরা"), (_f1, _f1 + "ো")),
                           (("তুমি", "তোমরা", "সে", "তারা",
                             "ওরা", "এরা", "যারা", "ও", "এ"),
                            (_f2,)),
                           (("আপনি", "আপনারা", "তিনি", "তাঁরা"),
                            (_f3,))):
        for _pron in _prons:
            _BN_CORRECT_FORMS[_pron].update(
                _norm_bn(_f) for _f in _forms)
for _pron, _forms in _BN_CORRECT_FORMS.items():
    _map = BN_PERSON_VERB.get(_norm_bn(_pron), {})
    for _form in _forms:
        _map.pop(_form, None)
# Round 12 bare-subject agreement: আমি/তুমি verb forms after a
# bare name/noun subject (রহিম যাই, বাবা যাই, শিক্ষক আসি).
# সে-form after a bare subject is never flagged (রহিম যায় /
# রহিম যান are both acceptable); honorific subjects take the
# আপনি-form as the suggested fix.
_BN_QUAD_BY_FORM = {}
for _q in _BN_VERB_QUADS:
    for _f in (_q[0], _q[1]):
        _BN_QUAD_BY_FORM.setdefault(_norm_bn(_f), _q)
_BN_FUTURE_BY_FORM = {}
for _t in _BN_FUTURE_TRIPLES:
    for _f in (_t[0], _t[1]):
        _BN_FUTURE_BY_FORM.setdefault(_norm_bn(_f), _t)
_BN_BARE_HON = {_norm_bn(x) for x in (
    "বাবা", "দাদা", "দাদি", "নানা", "নানি", "শিক্ষক", "আপা",
    "ভাইয়া", "স্যার", "ম্যাডাম", "চাচা", "চাচি", "মামা", "মামি",
    "খালা", "ফুফু", "ডাক্তার", "অধ্যাপক", "প্রধানশিক্ষক",
    # Round 13: respectful plural heads (মহিলারা বসেন).
    "মহিলা", "নারী", "ভদ্রলোক", "অতিথি")}
_BN_BARE_SUBJECTS = _BN_BARE_HON | {_norm_bn(x) for x in (
    "মা", "রহিম", "করিম", "আরিফ", "তানভীর", "ইমরান", "হাসান",
    "মাহমুদ", "রফিক", "শরীফ", "জামাল", "কামাল", "সেলিম",
    "নাসির", "মনির", "সুমন", "রুবেল", "শাকিল", "সাকিব",
    "তামিম", "লিটন", "মুশফিক", "মাশরাফি", "ফাতেমা", "শারমিন",
    "নুসরাত", "ফারজানা", "রোকেয়া", "শাহানা", "আয়েশা",
    "মরিয়ম", "খাদিজা", "ছাত্র", "ছাত্রী", "কৃষক", "শ্রমিক",
    "লোক", "মহিলা", "পুরুষ", "বন্ধু", "ভাই", "বোন", "শিশু",
    "ছেলে", "মেয়ে", "মানুষ", "গায়ক", "লেখক", "কবি", "নারী",
    "অতিথি", "রোগী", "যাত্রী", "কর্মী", "সদস্য", "নাগরিক",
    "বৃদ্ধ", "রাজা", "রানী", "জেলে", "দোকানদার", "চালক",
    "পুলিশ", "সৈনিক", "খেলোয়াড়", "অভিনেতা", "শিল্পী",
    "প্রকৌশলী", "নার্স", "রাঁধুনি", "কামার", "কুমার", "তাঁতি",
    "মাঝি", "রাখাল", "পিয়ন", "দারোয়ান", "মালি", "ধোপা",
    "নাপিত", "মুচি", "কসাই", "কুকুর", "বিড়াল", "পাখি",
    "গরু", "ছাগল", "মুরগি", "হাঁস", "ঘোড়া", "বাঘ", "সিংহ",
    "হাতি", "মাছ", "দল", "টিম")}
# Noun readings of আমি/তুমি forms: never verb-flag these.
_BN_BARE_EXCLUDE = {_norm_bn(x) for x in (
    "হাসি", "গান", "পান", "বই", "সই", "বলি", "মানব", "দেব")}
# Every future paradigm form counts as a future verb for the
# না-order and tense rules (খেলব was missing: না খেলব unflagged).
BN_FUTURE_VERBS |= {_norm_bn(f) for _t in _BN_FUTURE_TRIPLES
                    for f in _t}
# Continuous/past/future forms only: conjunctive -ে forms
# (পড়ে/করে) must not block the subject scan, and locative
# nouns ending ছে (গাছে) are not verb forms at all.
_BN_VERB_FORM_SET = {
    _norm_bn(f) for _q in _BN_VERB_QUADS for f in _q
    if _norm_bn(f).endswith(tuple(
        _norm_bn(x) for x in ("ছি", "ছে", "ছেন", "ছো",
                              "লাম", "লে", "লেন")))} \
    | BN_FUTURE_VERBS

# ---------------------------------------------------------------------
# Grammar-book rules (2026-12-21). Rules/facts learned from Bengali
# grammar sources (see features/data/GRAMMAR-SOURCES.md for the
# source + license list); implemented in own code/wording, no book
# text copied. Uncertain cases are warning-level.
# ---------------------------------------------------------------------

# সন্ধি / যুক্তাক্ষর / প্রমিত রূপ: common wrong forms whose correct
# form follows a grammar rule (বিসর্গসন্ধি, ব্যঞ্জনসন্ধি, দুঃ উপসর্গ).
BN_GRAMMAR_FIXES = {
    # বিসর্গসন্ধি: নিঃ/দুঃ/বহিঃ + ক/খ/প/ফ -> ষ; নিঃ + র -> নী
    "নিস্কাম": "নিষ্কাম", "নিস্কর": "নিষ্কর", "দুস্কর": "দুষ্কর",
    "বহিস্কার": "বহিষ্কার", "নিস্পাপ": "নিষ্পাপ",
    "নিস্ফল": "নিষ্ফল", "নিরব": "নীরব", "নিরস": "নীরস",
    "নিরোগ": "নীরোগ", "মনযোগ": "মনোযোগ", "মনকষ্ট": "মনঃকষ্ট",
    # দুঃ উপসর্গে হ্রস্ব উ (দূর = দূরত্ব, আলাদা শব্দ)
    "দূরবস্থা": "দুরবস্থা", "দূর্নীতি": "দুর্নীতি",
    "দূর্দশা": "দুর্দশা", "দূর্বল": "দুর্বল", "দূর্গম": "দুর্গম",
    "দূর্গতি": "দুর্গতি",
    # ব্যঞ্জনসন্ধি / যুক্তাক্ষর বাদ পড়া
    "উচ্ছাস": "উচ্ছ্বাস", "উজ্জল": "উজ্জ্বল", "দ্বন্দ": "দ্বন্দ্ব",
    "ধংস": "ধ্বংস", "সান্তনা": "সান্ত্বনা", "বিদ্যান": "বিদ্বান",
    # ণত্ব/ষত্ব প্রচলিত ভুল (অভিধানেও কিছু আছে)
    "বানিজ্য": "বাণিজ্য", "জ্যোতিস্ক": "জ্যোতিষ্ক",
    "মাষ্টার": "মাস্টার", "ষ্টেশন": "স্টেশন", "পোষ্ট": "পোস্ট",
    # ঙ/ং: ক্ষ-এর আগে ঙ
    "আকাংখা": "আকাঙ্ক্ষা", "আকাংক্ষা": "আকাঙ্ক্ষা",
    "শংকা": "শঙ্কা",
    # ি/ী, ু/ূ প্রমিত ভুল
    "কৌতুহল": "কৌতূহল", "মুহুর্ত": "মুহূর্ত",
    "নিরিক্ষণ": "নিরীক্ষণ", "উৎকর্ষতা": "উৎকর্ষ",
    "দারিদ্রতা": "দারিদ্র্য",
    # উপসর্গ/প্রত্যয়/সমাসের প্রচলিত ভুল (2026-12-21, আরো শেখা)
    "অনূদিত": "অনুদিত", "দুরাবস্থা": "দুরবস্থা",
    "অপরাহ্ন": "অপরাহ্ণ", "পূর্বাহ্ন": "পূর্বাহ্ণ",
    "উর্ধ্ব": "ঊর্ধ্ব", "উর্দ্ধ": "ঊর্ধ্ব", "আয়ত্ব": "আয়ত্ত",
    "মহত্ব": "মহত্ত্ব", "সত্বা": "সত্তা", "তত্ব": "তত্ত্ব",
    "সন্মান": "সম্মান", "অত্যাধিক": "অত্যধিক",
    "ব্যাতিক্রম": "ব্যতিক্রম", "ব্যাবধান": "ব্যবধান",
    "ব্যাবসা": "ব্যবসা", "দৈন্যতা": "দৈন্য",
    "সৌন্দর্যতা": "সৌন্দর্য", "ঐক্যতা": "ঐক্য",
    "পৌরহিত্য": "পৌরোহিত্য", "নির্দোষী": "নির্দোষ",
    "নিরপরাধী": "নিরপরাধ", "শারিরীক": "শারীরিক",
"অধ্যায়ন": "অধ্যয়ন",
"ব্যাতীত": "ব্যতীত",
    "সমীচিন": "সমীচীন", "অর্বাচিন": "অর্বাচীন",
    "প্রাচিন": "প্রাচীন", "নবিন": "নবীন",
    # Round 4 ণত্ব curated (ণ হয় যেখানে র/ষ-এর প্রভাব বা
    # তৎসম রূপ; কন্যা/ধন্য/মান্য-তে ন-ই থাকে, তাই তালিকা-ভিত্তিক,
    # সাধারণ ন্য->ণ্য নিয়ম নয় — নাম/তদ্ভব শব্দ বাঁচাতে).
    "স্বর্ন": "স্বর্ণ", "গননা": "গণনা", "পুন্য": "পুণ্য", "অরন্য": "অরণ্য", "চরন": "চরণ", "কিরন": "কিরণ", "স্মরন": "স্মরণ", "বর্ন": "বর্ণ", "মরন": "মরণ",
    "হরন": "হরণ", "বরন": "বরণ", "শরন": "শরণ", "অত্যান্ত": "অত্যন্ত", "আশির্বাদ": "আশীর্বাদ",
    "মানষিক": "মানসিক", "ব্যতিত": "ব্যতীত",
    # Round 20 ণত্ব known-word traps (গুনী/বানী/প্রান).
    "গুনী": "গুণী", "বানী": "বাণী", "প্রান": "প্রাণ",
    "ক্ষন": "ক্ষণ", "পন্য": "পণ্য",
    # Round 6: কী-পরিবার প্রমিত রূপ.
    "কিসের": "কীসের", "কিজন্য": "কীজন্য", "কিরূপ": "কীরূপ",
    "কিসে": "কীসে",
}
BN_GRAMMAR_FIXES = {_norm_bn(k): _norm_bn(v)
                    for k, v in BN_GRAMMAR_FIXES.items()}

# প্রমিত বানান (Bangla Academy): অ-তৎসম শব্দে ঈ নয়, ই।
# Warning-level in normal mode (very common forms), accept-only.
BN_PROMITO_FIXES = {
    # Round 6: dictionary-only archaic ি/ী, ণ/ন, শ/ষ variants
    # whose standard form is the common one (warning only, so
    # poetic/archaic use is never red-flagged).
    "নদি": "নদী", "বিজ": "বীজ", "নিতি": "নীতি", "তির": "তীর",
    "যতন": "যত্ন", "বিশয়": "বিষয়", "গনিত": "গণিত",
    "বেরা": "বেড়া", "ছারা": "ছাড়া", "দুর": "দূর",
    "সখি": "সখী", "বধু": "বধূ", "নারি": "নারী",
    "সরকারী": "সরকারি", "লাইব্রেরী": "লাইব্রেরি",
    "কেরানী": "কেরানি", "ইংরেজী": "ইংরেজি",
    "বাঙালী": "বাঙালি", "জানুয়ারী": "জানুয়ারি",
    "ফেব্রুয়ারী": "ফেব্রুয়ারি", "আরবী": "আরবি",
    "ফারসী": "ফারসি", "হিন্দী": "হিন্দি",
    "সহযোগীতা": "সহযোগিতা", "প্রতিযোগীতা": "প্রতিযোগিতা",
    # Frequent older/colloquial spellings (bn_freq top-6000,
    # 2026-12-21): warning only, accept-only, never an error.
    "ঠাণ্ডা": "ঠান্ডা", "ব্যাঙ্ক": "ব্যাংক", "ডিগ্রী": "ডিগ্রি",
    "মুরগী": "মুরগি", "চাকুরী": "চাকরি", "ইহুদী": "ইহুদি",
    "খুনী": "খুনি", "বাকী": "বাকি", "ডাইনী": "ডাইনি",
    "কিভাবে": "কীভাবে", "ভালবাসা": "ভালোবাসা",
    "ভালবাসি": "ভালোবাসি", "ভালবাসে": "ভালোবাসে",
    "ভালবাসো": "ভালোবাসো", "ভালবাসার": "ভালোবাসার",
    "ভালবাসেন": "ভালোবাসেন", "গরীব": "গরিব",
    "এক্ষুণি": "এক্ষুনি", "প্লীজ": "প্লিজ",
    # Round 4 প্রমিত/চলিত রূপ (warning only).
    "ইদ": "ঈদ", "কেনো": "কেন",
    # Round 9 প্রমিত ঈ -> ই (অ-তৎসম দৈনন্দিন শব্দ).
    # বাড়ী/গাড়ী/পাখী stay strict-only BN_VARIANTS
    # (accepted older spellings, measured in raw text).
    "হাতী": "হাতি", "ঘড়ী": "ঘড়ি", "চাবী": "চাবি",
    "দাদী": "দাদি", "নানী": "নানি",
    "তাইলে": "তাহলে", "যেনো": "যেন",
    # Round 21 প্রমিত ঈ -> ই everyday words.
    "তৈরী": "তৈরি", "জরুরী": "জরুরি", "দরকারী": "দরকারি",
}
BN_PROMITO_FIXES = {_norm_bn(k): _norm_bn(v)
                    for k, v in BN_PROMITO_FIXES.items()}
# সহযোগীতা moved out of strict-only variants: প্রমিত রূপ সহযোগিতা
# is the taught standard, so warn in normal mode too.
BN_VARIANTS.pop(_norm_bn("সহযোগীতা"), None)

# শব্দের শেষে বিসর্গ থাকে না (কার্যত, মূলত...) — curated stems.
BN_FINAL_VISARGA = {
    "কার্যতঃ": "কার্যত", "মূলতঃ": "মূলত", "প্রধানতঃ": "প্রধানত",
    "প্রথমতঃ": "প্রথমত", "বস্তুতঃ": "বস্তুত", "ক্রমশঃ": "ক্রমশ",
    "প্রায়শঃ": "প্রায়শ", "ফলতঃ": "ফলত", "অতঃপর": "অতঃপর",
}
BN_FINAL_VISARGA = {_norm_bn(k): _norm_bn(v)
                    for k, v in BN_FINAL_VISARGA.items()
                    if _norm_bn(k) != _norm_bn(v)}

# ইন্-প্রত্যয়ান্ত শব্দ (মন্ত্রী, প্রাণী...) সমাস/প্রত্যয়ে ঈ -> ি।
BN_IN_STEMS = ("মন্ত্রী", "প্রাণী", "সহযোগী", "প্রতিযোগী", "দায়ী",
               "স্থায়ী", "কৃতী", "গুণী", "যোগী", "রোগী", "বিজয়ী",
               "অধিকারী", "উপকারী", "সহপাঠী")
BN_IN_SUFFIXES = ("সভা", "পরিষদ", "বিদ্যা", "বাচক", "জন", "তা",
                  "ত্ব", "গণ", "বৃন্দ", "সমাজ")

# ণত্ব ব্যতিক্রম: র/ষ থাকলেও ন-ই থাকে (তদ্ভব/প্রচলিত রূপ)।
BN_NATWA_EXCEPTIONS = {
    "ঝরনা", "রানী", "রানি", "দুর্নীতি", "দুর্নাম", "ত্রিনয়ন",
    "সর্বনাম", "দর্শন", "অর্চনা", "বর্জন", "রান্না", "রতন",
    "রসুন", "রজনী", "ভবন", "রঙিন", "প্রেরণা",
    # Foreign স্ত clusters keep স (round 3): খ্রিস্ট, ইস্ট,
    # পোস্ট — ষত্ব does not apply to loanwords.
    "খ্রিস্ট", "খ্রিস্টীয়", "খ্রিস্টধর্ম", "খ্রিস্টপূর্ব",
    "খ্রিস্টাব্দ", "ইস্ট", "পোস্ট", "টেস্ট", "লিস্ট",
    # Round 6: স্ট loanwords (পোস্টার was "corrected" to the
    # non-standard পোষ্টার by the ষত্ব rule).
    "পোস্টার", "মাস্টার", "স্টেশন", "স্টুডিও", "স্টেডিয়াম",
    "স্টাইল", "স্ট্যান্ড", "স্টাফ", "স্টোর", "স্ট্রিট",
    "স্টার্ট", "স্টপ", "স্টক", "স্টার", "স্টেট", "স্টেজ",
    "স্টিল", "স্টিমার", "স্টিকার", "স্ট্রাইক", "স্ট্রেচার",
    "কাস্টমার", "কাস্টমস", "রেজিস্টার", "রেজিস্ট্রি",
    "সিস্টেম", "কোস্ট", "হোস্টেল", "হোস্ট",
}
BN_NATWA_EXCEPTIONS = {_norm_bn(w) for w in BN_NATWA_EXCEPTIONS}
# ণত্ব: ঋ/র/ষ-এর পর ন -> ণ; মাঝে এই বর্ণ এলে নিয়ম খাটে না।
_BN_NATWA_BLOCKERS = set("চছজঝঞটঠডঢণতথদধনলশস")
_BN_NATWA_TRIGGERS = set("ঋরষৃ")

# কি/কী: হ্যাঁ-না প্রশ্নে কি, সর্বনাম/বিস্ময়ে কী (guarded phrases).
# কি + noun/adjective (সর্বনাম/বিশেষণ) -> কী; নাম + কি -> কী।
# এটা কি তোমার বই? is a correct yes/no question — never flagged.
BN_KI_NEXT_NOUNS = {"করে", "নাম", "খবর", "জিনিস", "কাজ", "কথা",
                    "সমস্যা", "ব্যাপার", "কারণ", "হলো", "হবে2"}
BN_KI_NEXT_ADJ = {"সুন্দর", "ভালো", "বড়", "ছোট", "মজা",
                  "আনন্দ", "কষ্ট", "চমৎকার", "অদ্ভুত"}
BN_KI_NEXT_NOUNS = {_norm_bn(w.rstrip("2"))
                    for w in BN_KI_NEXT_NOUNS} - {_norm_bn("হবে")}
BN_KI_NEXT_ADJ = {_norm_bn(w) for w in BN_KI_NEXT_ADJ}
_BN_YESNO_SUBJECTS = {"আমি", "তুমি", "আপনি", "সে", "তারা",
                      "তোমরা", "আপনারা", "আমরা", "তিনি"}
_BN_YESNO_SUBJECTS = {_norm_bn(w) for w in _BN_YESNO_SUBJECTS}
# Intransitive only: with a transitive verb কী is the object
# (তুমি কী চাও = what do you want), so কী must never be
# "corrected" to কি there (round 6 false warning).
_BN_YESNO_VERBS = {"যাবে", "যাবেন", "আসবে", "আসবেন",
                   "থাকবে", "থাকবেন", "হবে", "যাও", "যান",
                   "আসো", "আসেন", "থাকো", "থাকেন",
                   "ঘুমাবে", "ঘুমাবেন", "উঠবে", "উঠবেন"}
_BN_YESNO_VERBS = {_norm_bn(w) for w in _BN_YESNO_VERBS}

# Wordiness: phrase -> shorter (warning level, accept-only)
WORDINESS = {
    "in order to": "to",
    "due to the fact that": "because",
    "at this point in time": "now",
    "in the event that": "if",
    "has the ability to": "can",
    "is able to": "can",
    "are able to": "can",
    "in spite of the fact that": "although",
    "a large number of": "many",
    "return back": "return",
    "repeat again": "repeat",
    "free gift": "gift",
    "past history": "history",
    "end result": "result",
    "আবার পুনরায়": "আবার",
    "খুবই বেশি": "খুব",
    "সবাই মিলে একসাথে": "সবাই মিলে",
    "করার উদ্দেশ্যে": "করতে",
    "কেবলমাত্র": "কেবল",
}
BN_SYNONYMS_RAW = {
    "ভালো": ["উত্তম", "চমৎকার"], "বড়": ["বিশাল", "বৃহৎ"],
    "ছোট": ["ক্ষুদ্র", "সামান্য"], "সুন্দর": ["মনোরম", "আকর্ষণীয়"],
    "কঠিন": ["দুর্বোধ্য", "জটিল"], "সহজ": ["সরল", "অনায়াস"],
    "দ্রুত": ["তাড়াতাড়ি", "শীঘ্র"], "অনেক": ["প্রচুর", "বহু"],
    "কাজ": ["কর্ম", "দায়িত্ব"], "বই": ["গ্রন্থ", "পুস্তক"],
    "বাড়ি": ["বাসা", "গৃহ"], "রাস্তা": ["পথ", "সড়ক"],
    "খুশি": ["আনন্দিত", "সন্তুষ্ট"], "দুঃখ": ["কষ্ট", "বেদনা"],
    "গুরুত্বপূর্ণ": ["জরুরি", "তাৎপর্যপূর্ণ"],
    "ব্যবহার": ["প্রয়োগ", "চালনা"], "শুরু": ["আরম্ভ", "সূচনা"],
    "শেষ": ["সমাপ্তি", "অন্ত"],
}
BN_SYNONYMS = {_norm_bn(k): v for k, v in BN_SYNONYMS_RAW.items()}
EN_SYNONYMS = {
    "good": ["great", "excellent"], "big": ["large", "huge"],
    "small": ["tiny", "little"], "fast": ["quick", "rapid"],
    "happy": ["glad", "pleased"], "sad": ["unhappy", "sorry"],
    "important": ["key", "vital"], "use": ["apply", "utilize"],
    "help": ["assist", "support"], "buy": ["purchase", "get"],
    "show": ["display", "present"], "start": ["begin", "launch"],
    "end": ["finish", "complete"], "hard": ["difficult", "tough"],
    "easy": ["simple", "effortless"], "beautiful": ["lovely", "pretty"],
}


def _tokens(text: str):
    masked = re.sub(
        r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.[\w.]+",
        lambda m: " " * len(m.group()), text)
    out = []
    for m in TOKEN_RE.finditer(masked):
        w = m.group()
        lang = ("bn" if BN_WORD_RE.fullmatch(w)
                else "hi" if HI_WORD_RE.fullmatch(w)
                else "ur" if UR_WORD_RE.fullmatch(w) else "en")
        out.append((w, m.start(), m.end(), lang))
    return out


_BN_SIGNS = "ািীুূৃেৈোৌ"
_BN_INDEP = "অআইঈউঊঋএঐওঔ"
_BN_DECOMP_REPAIR = {  # IME-decomposed forms -> composed letter
    "অা": "আ", "অি": "ই", "অী": "ঈ", "অু": "উ", "অূ": "ঊ",
    "অে": "এ", "অৈ": "ঐ", "অো": "ও", "অৌ": "ঔ",
    "ো": "ো", "ৌ": "ৌ",
}


def _bn_orthographic(nw: str) -> tuple[bool, str | None]:
    """(impossible?, deterministic repair or None).

    Standard Bengali orthography never has two dependent vowel
    signs in a row (একসঙ্গেে, কিন্তুু), a sign after an independent
    vowel (অামি, এার), a sign/virama at word start, virama before
    a vowel/sign, or a final virama (শক্ — interjections like
    আল্লাহ্/বাহ্ are taught in bn_extra and exempted by caller).
    IME-decomposed ে+া for ো (তোমার) and অ+া for আ (অামি) are
    repaired deterministically. Measured 2026-12-21: these were
    passing as "known" via the suffix heuristic.
    """
    if not nw:
        return False, None
    if nw[0] in _BN_SIGNS + "্ংঃঁ":
        return True, None
    for a, b in _BN_DECOMP_REPAIR.items():
        if a in nw:
            return True, nw.replace(a, b, 1)
    for x, y in zip(nw, nw[1:]):
        if x in _BN_SIGNS and y in _BN_SIGNS:
            # Duplicate sign (ছাা) may be an extra sign OR a
            # missing consonant (ছাতা): flag, let ranking decide.
            return True, None
        if x in _BN_INDEP and y in _BN_SIGNS:
            return True, None
        if x == "্" and (y in _BN_SIGNS or y in _BN_INDEP
                         or y == "্"):
            return True, None
    if nw.endswith("্"):
        return True, None
    return False, None


def _grammar_word_fix(nw: str, bn_checker) -> tuple[str, str] | None:
    """Grammar-book rule fixes for one Bengali word.

    Returns (fix, explanation) or None. Context rules (ণত্ব/ষত্ব)
    only fire when the corrected form is a known dictionary word,
    so correct তদ্ভব/বিদেশি words are not flagged.
    """
    if nw in BN_GRAMMAR_FIXES:
        return BN_GRAMMAR_FIXES[nw], \
            "সন্ধি/যুক্তাক্ষরের নিয়মে এই রূপটি শুদ্ধ নয়।"
    if nw in BN_GRAMMAR_FIXES.values() or \
            nw in BN_PROMITO_FIXES.values():
        return None  # already the standard form (হয়তো, ঈদ...)
    # Inflected form of a grammar fix: বানিজ্যে -> বাণিজ্যে,
    # সরকারীর -> সরকারির (stem fix + বিভক্তি reattached).
    for table in (BN_GRAMMAR_FIXES, BN_PROMITO_FIXES):
        for wrong, right in table.items():
            if nw.startswith(wrong) and len(nw) > len(wrong):
                rest = nw[len(wrong):]
                if rest in BN_SUFFIXES or rest in (
                        "র", "এর", "তে", "কে", "য়", "ে", "রা",
                        "দের", "গুলো", "টা", "টি"):
                    return right + rest, \
                        "ব্যাকরণ/প্রমিত বানানের নিয়মে মূল শব্দের" \
                        " এই রূপটি শুদ্ধ নয়।"
    if nw in BN_FINAL_VISARGA:
        return BN_FINAL_VISARGA[nw], \
            "প্রমিত বানানে শব্দের শেষে বিসর্গ (ঃ) থাকে না।"
    # রেফের পর ব্যঞ্জনদ্বিত্ব নয়: কার্য্য -> কার্য, ধর্ম্ম -> ধর্ম
    m = re.search(r"র্([কখগঘঙচছজঝঞটঠডঢতথদধনপফবভমযরলশষসহ])্\1", nw)
    if m:
        fix = nw[:m.start()] + "র্" + m.group(1) + nw[m.end():]
        return fix, "রেফের (র্) পর ব্যঞ্জনবর্ণের দ্বিত্ব হয় না।"
    # এ্যা নয়, অ্যা: এ্যাকাউন্ট -> অ্যাকাউন্ট
    if nw.startswith("এ্যা"):
        return nw.replace("এ্যা", "অ্যা", 1), \
            "বিদেশি শব্দের শুরুতে ‘এ্যা’ নয়, ‘অ্যা’ লিখতে হয়।"
    # ইন্-প্রত্যয়: মন্ত্রীসভা -> মন্ত্রিসভা, প্রাণীবিদ্যা -> প্রাণিবিদ্যা
    for stem in BN_IN_STEMS:
        if nw.startswith(stem) and len(nw) > len(stem):
            rest = nw[len(stem):]
            if any(rest.startswith(s) for s in BN_IN_SUFFIXES):
                return stem[:-1] + "ি" + rest, \
                    "সমাস/প্রত্যয়ে ঈ-কার হ্রস্ব (ি) হয়ে যায়।"
    if bn_checker is None or nw in BN_NATWA_EXCEPTIONS or any(
            nw.startswith(_e) and nw[len(_e):] in (
                "র", "এর", "ের", "তে", "কে", "য়", "ে", "রা", "দের",
                "গুলো", "টা", "টি", "ধর্ম", "ধর্মের")
            for _e in BN_NATWA_EXCEPTIONS):
        # Inflected exception: খ্রিস্টপূর্বে, খ্রিস্টের.
        return None
    # Curated taught forms are correct by definition: করুন (verb
    # paradigm in bn_extra) must not become করুণ via ণত্ব, even
    # though করুণ is a dictionary word. Explicit fix tables
    # above still win; only context rules are exempted.
    if nw in bn_checker.extra or nw in BN_COMMON \
            or nw in BN_VARIANTS or any(
                nw.startswith(_v) and nw[len(_v):] in (
                    "র", "এর", "ের", "তে", "কে", "য়", "ে",
                    "রা", "দের", "গুলো", "গুলি", "টা", "টি")
                for _v in BN_VARIANTS):
        # প্রচলিত variant (চিত্রায়ন/সহধর্মিনী): strict-mode
        # warning via BN_VARIANTS, never a grammar error.
        return None
    known = bn_checker._root_known
    # ট-বর্গের আগে ণ/ষ: ঘন্টা -> ঘণ্টা, পুস্টি -> পুষ্টি
    for pat, repl, why in (
            (r"ন্([টঠডঢ])", r"ণ্\1",
             "ট-বর্গের আগে দন্ত্য-ন নয়, মূর্ধন্য-ণ হয় (ণত্ব বিধান)।"),
            (r"স্([টঠ])", r"ষ্\1",
             "ট-বর্গের আগে দন্ত্য-স নয়, মূর্ধন্য-ষ হয় (ষত্ব বিধান)।")):
        m = re.search(pat, nw)
        if m:
            fix = re.sub(pat, repl, nw, count=1)
            if fix != nw and known(fix):
                return fix, why
    # ণত্ব: ঋ/র/ষ-এর পর ন -> ণ (মাঝে বাধক বর্ণ থাকলে নয়)
    for i, ch in enumerate(nw):
        if ch != "ন" or i == 0:
            continue
        before = nw[:i]
        trig = max((before.rfind(t) for t in _BN_NATWA_TRIGGERS),
                   default=-1)
        if trig < 0:
            continue
        between = before[trig + 1:]
        if any(c in _BN_NATWA_BLOCKERS for c in between):
            continue
        if nw[i:i + 3] == "ন্ন":
            fix = nw[:i] + "ণ্ণ" + nw[i + 3:]
        else:
            fix = nw[:i] + "ণ" + nw[i + 1:]
        if known(fix):
            return fix, "ঋ/র/ষ-এর পর দন্ত্য-ন নয়, মূর্ধন্য-ণ হয়" \
                        " (ণত্ব বিধান)।"
    # ষত্ব: ঋ/ৃ-এর পর স -> ষ; ই/উ-কারান্ত উপসর্গের পর স -> ষ
    for i, ch in enumerate(nw):
        if ch != "স" or i == 0:
            continue
        prev = nw[i - 1]
        prefix = nw[:i]
        if prev in "ঋৃ" or prefix in (
                "অভি", "অনু", "নি", "বি", "সু", "প্রতি", "পরি"):
            fix = nw[:i] + "ষ" + nw[i + 1:]
            if known(fix):
                return fix, "এই জায়গায় দন্ত্য-স নয়, মূর্ধন্য-ষ হয়" \
                            " (ষত্ব বিধান)।"
    return None


def _en_ing(base: str) -> str:
    """Regular -ing form (go->going, write->writing, run->running)."""
    if base.endswith("ie"):
        return base[:-2] + "ying"
    if base.endswith("e") and not base.endswith(("ee", "ye", "oe")):
        return base[:-1] + "ing"
    if (len(base) >= 3 and base[-1] not in "aeiouwxy"
            and base[-2] in "aeiou" and base[-3] not in "aeiou"
            and base not in ("open", "listen", "visit", "answer",
                             "follow", "happen", "offer", "enter",
                             "remember", "imagine", "prepare")):
        return base + base[-1] + "ing"
    return base + "ing"


def _en_past_of(base: str) -> str | None:
    if base in EN_PAST:
        return EN_PAST[base]
    if base not in EN_VERBS:
        return None
    if base.endswith("e"):
        return base + "d"
    if base.endswith("y") and base[-2:-1] not in "aeiou":
        return base[:-1] + "ied"
    if (len(base) >= 3 and base[-1] not in "aeiouwxy"
            and base[-2] in "aeiou" and base[-3] not in "aeiou"):
        return base + base[-1] + "ed"
    return base + "ed"


_EN_PAST_TO_BASE = {}
for _b, _past in EN_PAST.items():
    _EN_PAST_TO_BASE.setdefault(_past, _b)
for _b in EN_VERBS:
    _past = _en_past_of(_b)
    if _past and _past != _b:
        _EN_PAST_TO_BASE.setdefault(_past, _b)
# past == base (read/put/cut): modal/did + read is correct,
# never flag it as a past form (round 23 FP).
for _b, _past in list(EN_PAST.items()):
    if _past == _b:
        _EN_PAST_TO_BASE.pop(_past, None)


# --- Round 7: English orthographic pattern repairs ---------------
# General spelling rules (doubling, e-drop, y->i, -ful/-ally,
# -able/-ible, ie/ei, silent letters, -ant/-ent, -er/-or,
# -tion/-sion, -ment) applied to the typed word; a repair only
# counts when the repaired form is a known standard word and the
# typed form is not itself a taught/dictionary/attested correct
# form (travelled, ageing, hoping, collectable, sailer... are
# never flagged). This generalises beyond the authored
# misspelling table: runing/carryed/makeing/acceptible/beleive
# are caught by rule, not by listing each word.
_EN_E_VERB_AMBIG = {
    # CVC+e verbs whose e-drop -ing/-ed looks like a missing
    # double consonant (planing = plane+ing, siting = site+ing,
    # hoping = hope+ing): both readings exist, never flag.
    "plane", "site", "tape", "hope", "robe", "mope", "cope",
    "slope", "scrape", "stripe", "gripe", "pine", "wine",
    "dine", "whine", "cane", "rate", "mate", "cape", "gape",
    "pipe", "cube", "tube", "bite", "kite", "hate", "date",
    "fate", "gate", "file", "pile", "tile", "line", "mine",
    "shine", "phone", "tone", "zone", "bone", "tune", "prune",
    "base", "case", "face", "race", "place", "chase", "phase",
    "tease", "please", "praise", "raise", "rise", "lose",
    "close", "chose", "use", "love", "move", "prove", "serve",
    "leave", "live", "give", "drive", "ride", "hide", "slide",
    "glide", "write", "come", "smile", "dance", "chance",
    "change", "page", "cage", "wage", "age", "note", "vote",
    "quote", "state", "skate", "plate", "name", "game",
    "tame", "shame", "blame", "frame", "share", "care",
    "dare", "stare", "prepare", "compare", "declare", "bore",
    "score", "store", "ignore", "explore", "restore", "cure",
    "pure", "sure", "figure", "measure", "please", "release",
    "increase", "decrease", "advise", "devise", "exercise",
    "surprise", "promise", "practise", "organise", "recognise",
}
_EN_PATTERN_EXCEPT = {
    "ageing", "singeing", "dyeing", "eyeing", "whingeing",
    "bingeing", "canoeing", "shoeing", "hoeing", "toeing",
    "flyer", "dryer", "shyer", "slyly", "dryly", "wryly",
    "collectable", "sailer", "dependant", "discussable",
    "likeable", "judgement", "acknowledgement", "overfull",
    "anomaly", "italy", "family", "apply", "reply", "supply",
    "really", "finally", "usually", "actually", "generally",
    "especially", "naturally", "basically", "specifically",
}


def _en_repair_ok(cand, checker, max_freq=30000):
    if not cand or len(cand) < 3:
        return False
    if cand in checker.words or cand in checker.extra \
            or cand in EN_COMMON:
        return True
    return checker.freq_rank.get(cand, 99999) < max_freq \
        and checker.known(cand)


def _en_pattern_repairs(low, checker, flagging=True):
    """Standard-spelling repairs of *low* by orthographic rule.

    Returns ranked repairs (best first); empty when *low* is a
    correct taught/dictionary/attested form or no rule applies.
    """
    if checker is None or len(low) < 4 or not low.isalpha():
        return []
    if low in _EN_PATTERN_EXCEPT or low in checker.extra \
            or low in EN_COMMON \
            or checker.freq_rank.get(low, 99999) < 20000:
        return []
    _dic_listed = low in checker.words
    out = []

    def add(cand, max_freq=30000):
        if cand and cand != low and cand not in out \
                and _en_repair_ok(cand, checker, max_freq):
            if _dic_listed and checker.freq_rank.get(
                    cand, 99999) >= 8000:
                return  # dic-listed typed form: common repair
                # only (directer->director; censer stays)
            out.append(cand)

    # y -> i before suffix: carryed/carryes/happyly/happyness
    m = re.match(r"^(.+[^aeiou])y(ed|es|ly|ness|er|est)$", low)
    if m:
        add(m.group(1) + "i" + m.group(2))
    # ie + ing -> ying: dieing/lieing/tieing -> dying/lying
    # (dyeing/eyeing are correct and excepted above).
    if low.endswith("ieing") and len(low) > 5:
        add(low[:-5] + "ying")
    # sibilant + s -> es: wishs/watchs/fixs -> wishes/watches
    if re.search(r"(ch|sh|s|x|z)s$", low) and len(low) > 4:
        add(low[:-1] + "es")
    # e kept before -ing: makeing/danceing/hopeing -> making...
    if low.endswith("eing") and len(low) > 6 \
            and low[-5] not in "aeiouy":
        add(low[:-4] + "ing")
    # doubling missing: runing/stoped/equiped/prefering
    m = re.match(r"^(.+?)(ing|ed|er|est)$", low)
    if m:
        stem, suf = m.group(1), m.group(2)
        if len(stem) >= 3 and stem[-1] not in "aeiouwxy" \
                and stem[-2] in "aeiou" \
                and (stem[-3] not in "aeiou"
                     or stem[-4:-2] == "qu") \
                and (stem + "e") not in _EN_E_VERB_AMBIG \
                and (stem in checker.words
                     or stem in checker.extra
                     or stem in EN_COMMON
                     or checker.freq_rank.get(stem, 99999) < 20000):
            add(stem + stem[-1] + suf)
    # doubling wrong: comming/writting/hidding -> coming...
    m = re.match(r"^(.+)(.)\2(ing|ed)$", low)
    if m and m.group(2) != "l":
        stem = m.group(1) + m.group(2)
        if (stem + "e") in checker.words \
                or (stem + "e") in checker.extra \
                or checker.freq_rank.get(stem + "e", 99999) < 15000:
            add(stem + m.group(3))
    # -full -> -ful: carefull/beautifull/succesfull
    if low.endswith("full") and len(low) > 6:
        add(low[:-1])
        add(low[:-5] + "sful")
    # -aly/-icly -> -ally/-ically, missing l before -ly
    if low.endswith("icly"):
        add(low[:-4] + "ically")
    if low.endswith("ly") and len(low) > 5:
        add(low[:-2] + "lly")
    # -able/-ible swap + missing e: acceptible/chargable.
    # Repair must be common: collectable/collectible are both
    # correct and neither is common enough to override.
    for a, b in (("ible", "able"), ("able", "ible")):
        if low.endswith(a) and len(low) >= len(a) + 3:
            add(low[:-len(a)] + b, max_freq=15000)
    if low.endswith("able") and len(low) > 7:
        add(low[:-4] + "eable", max_freq=15000)
    # ie/ei swap: beleive/peice/wierd/foriegn
    for a, b in (("ie", "ei"), ("ei", "ie")):
        start = 0
        while True:
            i = low.find(a, start)
            if i < 0:
                break
            add(low[:i] + b + low[i + 2:])
            start = i + 1
    # -gth -> -ght: heigth/strenght
    if low.endswith("gth"):
        add(low[:-3] + "ght")
    # silent letters: wich/riting/rong/nife/lisen/ofen/climing
    if low.startswith("w") and len(low) > 3 \
            and low[1] in "aeiou":
        add("wh" + low[1:])
    if low.startswith("r"):
        add("w" + low)
    if low.startswith("n"):
        add("k" + low)
    if low.endswith("sen") or low.endswith("fen"):
        add(low[:-2] + "ten")
    if low.endswith("ming") or low.endswith("med"):
        add(low[:-4] + "mb" + low[-3:])
    if low.endswith("m") and len(low) >= 3:
        add(low + "b")
    # -ant/-ent, -ance/-ence, -ancy/-ency swap
    for a, b in (("ant", "ent"), ("ent", "ant"),
                 ("ance", "ence"), ("ence", "ance"),
                 ("ancy", "ency"), ("ency", "ancy")):
        if low.endswith(a) and len(low) > len(a) + 3:
            add(low[:-len(a)] + b, max_freq=20000)
    # -er/-or/-ar/-ur ending swap: docter/teachor/visitur
    for a in ("er", "or", "ar", "ur", "ir"):
        if low.endswith(a) and len(low) >= 5:
            for b in ("er", "or", "ar"):
                if b != a:
                    add(low[:-2] + b, max_freq=20000)
    # -tion/-sion, single s before -ion, c/s before -ion
    for a, b in (("sion", "tion"), ("tion", "sion")):
        if low.endswith(a) and len(low) > len(a) + 3:
            add(low[:-len(a)] + b)
    if re.search(r"[^s]sion$", low):
        add(low[:-4] + "ssion")
    if low.endswith("sision"):
        add(low[:-6] + "cision")
    if low.endswith("oin"):
        add(low[:-3] + "ion")
    # -ment: developement -> development, managment -> management
    if low.endswith("ement") and len(low) > 8:
        add(low[:-5] + "ment")
    if low.endswith("ment") and len(low) >= 7:
        # managment/agrement/movment -> management/agreement/
        # movement; repair-known guard keeps cement/moment/
        # element/argument safe (their e-insertions are not
        # words).
        add(low[:-4] + "ement")
    # -ous spelled -us: dangerus/famus/serius/concious
    # (campus/status/virus repairs are not words, and attested
    # typed forms already returned above).
    if low.endswith("us") and len(low) > 5:
        add(low[:-2] + "ous", max_freq=25000)
    # ph spelled f: foto/fone/paragraf/elefant (farm->pharm is
    # blocked by the attested-typed guard above); -ik -> -ic.
    if "f" in low:
        add(low.replace("f", "ph", 1), max_freq=25000)
    if low.endswith("ik") and len(low) > 4:
        add(low[:-2] + "ic", max_freq=25000)
        add(low[:-2].replace("f", "ph", 1) + "ic",
            max_freq=25000)
    # hard c spelled k, sch spelled sk: kame/kat/skool
    if low.startswith("k"):
        add("c" + low[1:], max_freq=25000)
    if low.startswith("sk"):
        add("sch" + low[2:], max_freq=25000)
    if flagging:
        # Double/undouble repairs below are suggestion-ranking
        # only: planing/siting/taping are correct e-drop forms
        # whose doubled twin (planning/sitting/tapping) is also
        # a word, so they must never create a flag by themselves.
        return out
    # undouble / double a consonant, vowel insertion:
    # untill/wellcome/allready/harrass; accomodate/embarass/
    # questionaire/millenium; restarant/definate (suggestion
    # ranking only in practice: these are already flagged).
    for i in range(len(low) - 1):
        if low[i] == low[i + 1] and low[i] not in "aeiou":
            add(low[:i] + low[i + 1:])
    for i, ch in enumerate(low):
        if ch not in "aeiou" and (i == 0 or low[i - 1] != ch) \
                and (i + 1 >= len(low) or low[i + 1] != ch):
            cand = low[:i + 1] + ch + low[i + 1:]
            if checker.freq_rank.get(cand, 99999) < 12000:
                add(cand)
    return out


# Joined-word ESL forms (general list): alot -> a lot etc.
EN_JOINED_WORDS = {
    "alot": "a lot", "incase": "in case", "infact": "in fact",
    "aswell": "as well", "eachother": "each other",
    "atleast": "at least", "infront": "in front",
    "ofcourse": "of course", "thankyou": "thank you",
    "inspite": "in spite", "inspiteof": "in spite of",
}


# --- Round 7: Bengali orthographic pattern repairs --------------
# General grapheme rules applied to the typed word; repair must
# be a known standard word and (when the typed form is itself
# dictionary-listed, as bn_BD.dic lists শকতি/বিগ্যান/রিতু) the
# typed form must be unattested in the frequency corpus while
# the repair is common. Correct look-alikes (ক্রিমি cream,
# ব্যাকরণ, গ্যালন) survive because their repair is not a known
# common word or the typed form is attested/taught.
def _bn_pattern_repairs(nw, checker):
    if checker is None or len(nw) < 2:
        return []
    if nw in checker.extra or nw in BN_COMMON or nw in BN_VARIANTS:
        return []
    if any(nw.startswith(_e) and nw[len(_e):] in (
            "এর", "ের", "কে", "য়", "ে", "রা",
            "দের", "গুলো", "গুলি", "টা", "টি")
            or (nw.startswith(_e) and nw[len(_e):] == "র"
                and _e.endswith(("া", "ি", "ী", "ো", "ু",
                                 "ূ", "ে", "য়")))
            for _e in checker.extra if len(_e) >= 2):
        # Possessive র needs a vowel-final stem (বাবার);
        # হওর/মন্দর are typos, not হও/মন্দ + র.
        return []  # inflected taught word: কূলে, শুকরের
    if any(nw.startswith(_v) and nw[len(_v):] in (
            "র", "এর", "ের", "তে", "কে", "য়", "ে", "রা",
            "দের", "গুলো", "গুলি", "টা", "টি")
            for _v in BN_VARIANTS):
        return []  # inflected প্রচলিত variant: যাদুঘরে
    # Round 20: dictionary stem + real বিভক্তি is a correct
    # inflected form (ছাত্র+কে), never a pattern repair.
    for _suf20 in ("গুলোকে", "দেরকে", "গুলো", "গুলি", "দের",
                   "টাকে", "টিকে", "কে", "এর", "ের", "তে",
                   "টা", "টি", "রা"):
        _suf20 = _norm_bn(_suf20)
        if nw.endswith(_suf20) and len(nw) > len(_suf20) + 1:
            _stem20 = nw[:-len(_suf20)]
            if _suf20 == _norm_bn("তে") and not _stem20 \
                    .endswith(tuple("ািীুূেোয়")):
                continue  # স্কুলতে is a typo, not স্কুল+তে
            if (_stem20 in checker.words
                    or _stem20 in checker.extra
                    or _stem20 in BN_COMMON) and \
                    checker.freq_rank.get(_stem20, 99999) < 20000:
                return []
    typed_freq = checker.freq_rank.get(nw, 99999)
    if typed_freq < 3000:
        return []  # attested common form (তুলতে): never repair
    out = []

    def add(cand, force=False, strict=False):
        cand = _norm_bn(cand)
        if not cand or cand == nw or cand in out:
            return
        if not (cand in checker.words or cand in checker.extra
                or cand in BN_COMMON or checker.known(cand)):
            return
        if strict and not (checker.freq_rank.get(cand, 99999)
                           < 30000 or (cand not in checker.words
                                       and any(
                               cand[:len(cand) - len(suf)]
                               in checker.words
                               or cand[:len(cand) - len(suf)]
                               in checker.extra
                               for suf in ("ের", "র", "ে", "তে",
                                           "কে", "য়", "গুলো")
                               if cand.endswith(suf)
                               and len(cand) > len(suf) + 2))):
            # Suffix-heuristic-only repair (বেঁড়েছে,
            # সভ্যতাঁর, জাঁতিয়): not a real standard word.
            return
        if strict and typed_freq < 25000 and \
                checker.freq_rank.get(cand, 99999) * 2 \
                >= typed_freq:
            # Attested correct form (পাড়ে/রোদে/হাটে):
            # chandrabindu repair must be far commoner
            # (কাচের->কাঁচের passes, পাড়ে->পাঁড়ে does not).
            return
        if force:
            out.append(cand)
            return
        cand_freq = checker.freq_rank.get(cand, 99999)
        # Dictionary-listed / attested typed form: only override
        # when the typed form is corpus-unattested and repair is
        # common (শকতি->শক্তি, বিগ্যান->বিজ্ঞান; ক্রিমি stays),
        # or the repair is at least twice as common as the typed
        # form (নিশ্বাস->নিঃশ্বাস, কাচের->কাঁচের; হাটতে
        # 'to the market' stays, হাঁটতে is barely commoner).
        if nw in checker.words and not (
                (typed_freq >= 25000 and cand_freq < 20000)
                or cand_freq * 2 < typed_freq):
            return
        if typed_freq < 8000 and cand_freq * 2 >= typed_freq:
            # Attested typed form (হাটতে 'to the market'):
            # repair must be at least twice as common.
            return
        out.append(cand)

    # --- Round 10 cluster classes (repair-known guarded) ---
    # Aspirated conjunct written unaspirated: বন্দু->বন্ধু,
    # মুগ্দ->মুগ্ধ, উপলব্দি->উপলব্ধি, আরম্ব->আরম্ভ, যুদ্দ->যুদ্ধ
    # (আনন্দ/ছন্দ/কম্বল/উদ্দেশ্য/শব্দ repairs are not words;
    # attested typed forms need a far commoner repair).
    _asp = {"ক": "খ", "গ": "ঘ", "চ": "ছ", "জ": "ঝ", "ট": "ঠ",
            "ড": "ঢ", "ত": "থ", "দ": "ধ", "প": "ফ", "ব": "ভ"}
    for i in range(1, len(nw) - 1):
        if nw[i] == "্" and nw[i + 1] in _asp:
            add(nw[:i + 1] + _asp[nw[i + 1]] + nw[i + 2:])
    # হ্ম/হ্ন/হ্ল written ম্ম/ন্‌হ/ল্ল: ব্রাম্মণ->ব্রাহ্মণ,
    # চিন্হ->চিহ্ন, আল্লাদ->আহ্লাদ (আম্মা/সম্মান repairs no).
    for _a, _b in (("ম্ম", "হ্ম"), ("ন্হ", "হ্ন"), ("ল্ল", "হ্ল"),
                   ("চ্ছ", "শ্চ"), ("চ্চ", "শ্চ")):
        if _a in nw:
            add(nw.replace(_a, _b, 1))
    # ক্ষ্ম written ক্ষ: লক্ষী->লক্ষ্মী, সূক্ষ->সূক্ষ্ম,
    # যক্ষা->যক্ষ্মা (রক্ষা/শিক্ষা repairs are not words).
    if "ক্ষ" in nw and "ক্ষ্ম" not in nw:
        add(nw.replace("ক্ষ", "ক্ষ্ম", 1))
    # য-ফলা as doubled consonant, incl. aspirated/ভ variants:
    # উদ্দান->উদ্যান, অদ্ধায়->অধ্যায়, কন্না->কন্যা,
    # মুল্ল->মূল্য (ু->ূ too), সব্ব->সভ্য, অভ্ভাস->অভ্যাস.
    for i in range(1, len(nw) - 1):
        if nw[i] != "্":
            continue
        _c1, _c2 = nw[i - 1], nw[i + 1]
        if _c1 == _c2 and _c1 in "কগচজটডণতদনপবমরলশষসহ":
            _cand = nw[:i] + "্য" + nw[i + 2:]
            _cands = [_cand, _cand.replace("ু", "ূ", 1),
                      nw[:i] + "্ম" + nw[i + 2:],
                      nw[:i] + "্ব" + nw[i + 2:]]
            if _c1 == "ব":
                # সব্ব -> সভ্য (not সব্য): ভ্য form first.
                _cands.insert(0, nw[:i - 1] + "ভ্য" + nw[i + 2:])
            # Double repair: ব্যাক্তিত্ত -> ব্যক্তিত্ব
            # (ব্যা->ব্য plus ত্ত->ত্ব in one candidate).
            _cands += [c.replace("ব্যা", "ব্য", 1)
                       for c in list(_cands) if "ব্যা" in c]
            for _cand in sorted(
                    set(_cands),
                    key=lambda c: checker.freq_rank.get(
                        _norm_bn(c), 99999)):
                add(_cand)
        elif (_c1, _c2) in (("দ", "ধ"), ("ভ", "ভ"),
                            ("শ", "শ"), ("স", "স"), ("হ", "হ")):
            add(nw[:i - 1] + _c2 + "্য" + nw[i + 2:])
    # সং- prefix written স: সস্কার->সংস্কার, সকল্প->সংকল্প,
    # সগঠন->সংগঠন, সস্থা->সংস্থা (সকাল/সরকার repairs no).
    if nw.startswith("স") and len(nw) > 3 and nw[1] not in \
            "ািীুূৃেৈোৌ্ংঃঁ":
        add("সং" + nw[1:])
    # ূ written for ু: ভূল->ভুল, ফূল->ফুল (মূল/কূল/ধূপ
    # attested typed forms are guarded by add()).
    if "ূ" in nw:
        add(nw.replace("ূ", "ু", 1))
    # গ written for ঘ: গুমাচ্ছে->ঘুমাচ্ছে (গোল/গরম/গাছ
    # repairs are not common words or attested-guarded).
    for i, ch in enumerate(nw):
        if ch == "গ":
            _cand = nw[:i] + "ঘ" + nw[i + 1:]
            if checker.freq_rank.get(_norm_bn(_cand),
                                     99999) < 12000:
                add(_cand)
    # ঋ spelled রি/্রি: ক্রিষি->কৃষি, ব্রিষ্টি->বৃষ্টি,
    # ক্রিপা->কৃপা, রিতু->ঋতু, রিন->ঋণ (ণত্ব applied after)
    for a, b in (("ক্রি", "কৃ"), ("ব্রি", "বৃ"), ("দ্রি", "দৃ"),
                 ("স্রি", "সৃ"), ("প্রি", "পৃ"), ("ত্রি", "তৃ")):
        if a in nw and nw not in checker.words:
            # ক্রিমি (cream) is a correct loanword; only
            # non-dictionary ঋ-spellings are repaired.
            add(nw.replace(a, b, 1))
    if nw.startswith("রি") and nw not in checker.words:
        # রিতি -> রীতি (ি->ী), not ঋতি: when the long-ী
        # variant is a known commoner word, it wins.
        _alt = nw.replace("ি", "ী", 1)
        _rep = "ঋ" + nw[2:]
        if not ((_alt in checker.words
                 or _alt in checker.extra)
                and checker.freq_rank.get(_alt, 99999)
                < checker.freq_rank.get(_rep, 99999)):
            add(_rep)
            add(_rep.replace("ন", "ণ"))
    # সূর্য spelled সুর্জ: র্জ -> র্য with ু -> ূ
    if "ুর্জ" in nw:
        add(nw.replace("ুর্জ", "ূর্য", 1))
    if "র্জ" in nw:
        add(nw.replace("র্জ", "র্য", 1))
    # জ্ঞ spelled গ্যা: গ্যান->জ্ঞান, বিগ্যান->বিজ্ঞান
    if "গ্যা" in nw:
        add(nw.replace("গ্যা", "জ্ঞা", 1))
    # Round 9 cluster classes (repair must be a known word,
    # attested typed forms need a far commoner repair):
    # জ্ঞ spelled গগ: বিগগান->বিজ্ঞান, অগগ->অজ্ঞ
    if "গগা" in nw:
        add(nw.replace("গগা", "জ্ঞা", 1))
    if "গগ" in nw:
        add(nw.replace("গগ", "জ্ঞ", 1))
    # ক্ষ spelled খ: খমা->ক্ষমা, লখ্য->লক্ষ্য, পরিখা->পরীক্ষা
    # (খানা/খেলা/মুখ repairs ক্ষানা/ক্ষেলা/মুক্ষ are not words)
    if "খ" in nw and "ক্ষ" not in nw:
        _cand = nw.replace("খ", "ক্ষ", 1)
        for _c in (_cand, _cand.replace("ন", "ণ", 1),
                   nw.replace("িখা", "ীক্ষা", 1)
                   if "িখা" in nw else ""):
            # Direct-known repair only: খামে (envelope)
            # must not become ক্ষামে via suffix heuristic.
            if _c and (_norm_bn(_c) in checker.words
                       or _norm_bn(_c) in checker.extra
                       or _norm_bn(_c) in BN_COMMON
                       or checker.freq_rank.get(
                           _norm_bn(_c), 99999) < 20000):
                add(_c)
    # স্থ spelled স্ত: সুস্ত->সুস্থ, অস্তির->অস্থির
    # (স্তর/বস্তু/ব্যস্ত repairs are not known words)
    if "স্ত" in nw:
        add(nw.replace("স্ত", "স্থ", 1))
    # ষ্ক/ষ্প/ষ্ণ spelled স্ক/স্প/স্ন: আবিস্কার->আবিষ্কার,
    # পরিস্কার->পরিষ্কার, পুস্প->পুষ্প, বাস্প->বাষ্প,
    # উস্ন->উষ্ণ, বিস্নু->বিষ্ণু (স্কুল/স্পষ্ট/স্নান repairs
    # ষ্কুল/ষ্পষ্ট/ষ্ণান are not words; পুরস্কার is attested
    # and its repair is not far commoner, so it stays)
    for _a, _b in (("স্ক", "ষ্ক"), ("স্প", "ষ্প"),
                   ("স্ন", "ষ্ণ")):
        if _a in nw:
            add(nw.replace(_a, _b, 1))
    # ণ্ণ spelled ন্ন: বিষন্ন->বিষণ্ণ (অন্ন/ভিন্ন repairs
    # অণ্ণ/ভিণ্ণ are not words)
    if "ন্ন" in nw:
        add(nw.replace("ন্ন", "ণ্ণ", 1))
    # ু spelled for ূ: পুজা->পূজা, শুন্য->শূন্য (পুকুর/পুত্র
    # repairs are not words; attested typed forms guarded)
    if "ু" in nw:
        add(nw.replace("ু", "ূ", 1))
    # চ্ছ spelled ছ: ইছা->ইচ্ছা, আছা->আচ্ছা, স্বছ->স্বচ্ছ
    for i, ch in enumerate(nw):
        if ch == "ছ" and (i == 0 or nw[i - 1] != "্"):
            add(nw[:i] + "চ্" + nw[i:])
    # ক্ষ spelled ক্খ: রক্খা->রক্ষা, অপেক্খা->অপেক্ষা
    if "ক্খ" in nw:
        add(nw.replace("ক্খ", "ক্ষ", 1))
    # যুক্তাক্ষর virama dropped: শকতি->শক্তি, মুকতি->মুক্তি,
    # কতৃপক্ষ->কর্তৃপক্ষ (র্ before তৃ)
    if "কতি" in nw:
        add(nw.replace("কতি", "ক্তি", 1))
    if "কতৃ" in nw:
        add(nw.replace("কতৃ", "কর্তৃ", 1))
    if "গতি" in nw:
        add(nw.replace("গতি", "গতি", 1))
    # ব্য spelled ব্যা: ব্যাবসা->ব্যবসা, ব্যাবহার->ব্যবহার,
    # ব্যাথা->ব্যথা (ব্যাকরণ/ব্যাংক repairs are not known)
    if "ব্যা" in nw:
        add(nw.replace("ব্যা", "ব্য", 1))
    # ং/ঙ and যুক্তাক্ষর: সংখা->সংখ্যা, অংক->অঙ্ক
    if nw.endswith("ংখা"):
        add(nw[:-3] + "ংখ্যা")
    if "ংক" in nw:
        add(nw.replace("ংক", "ঙ্ক", 1))
    if "ংগ" in nw:
        add(nw.replace("ংগ", "ঙ্গ", 1))
    # বিসর্গ dropped: দুখ->দুঃখ
    if nw.startswith("দুখ"):
        add("দুঃখ" + nw[3:])
    # ঐ spelled অই: অইতিহাসিক->ঐতিহাসিক
    if nw.startswith("অই"):
        add("ঐ" + nw[2:])
    # ঔ spelled ওউ / vowel sign dropped: ওষধ->ওষুধ
    if nw.startswith("ওষধ"):
        add("ওষুধ" + nw[3:])
    # চ/ছ, জ/য, ব/ভ single-letter confusions with known repair
    for a, b in (("চ", "ছ"), ("য", "জ"), ("ব", "ভ")):
        start = 0
        while True:
            i = nw.find(a, start)
            if i < 0:
                break
            cand = nw[:i] + b + nw[i + 1:]
            if checker.freq_rank.get(cand, 99999) < 12000:
                add(cand)
            start = i + 1
    # অসুস্থ্য -> অসুস্থ: stray য-ফলা after স্থ
    if nw.endswith("স্থ্য"):
        add(nw[:-1])
    # কি -> কী before ভাবে/ভাবে-class: কিভাবে->কীভাবে
    if nw.startswith("কিভা"):
        add("কী" + nw[2:])
    # ণত্ব after র্: পুর্ন->পূর্ণ, বর্ন->বর্ণ, অরন্য->অরণ্য
    if "ুর্ন" in nw:
        add(nw.replace("ুর্ন", "ূর্ণ", 1))
    if "র্ন" in nw:
        add(nw.replace("র্ন", "র্ণ", 1))
    if "র্" in nw and "ন" in nw:
        add(nw.replace("ন", "ণ", 1))
    # --- Round 8 grapheme classes (repair-known guarded) ---
    # রেফ written র + consonant: করম->কর্ম, ধরম->ধর্ম,
    # বরষা->বর্ষা, কারয->কার্য, পরবতের->পর্বতের. The repair
    # must be a known word, so correct র+consonant words
    # (করমচা?/বরফ/সরস) survive: বর্ফ is not a word.
    for i in range(len(nw) - 1):
        if nw[i] == "র" and nw[i + 1] in \
                "কখগঘঙচছজঝটঠডঢণতথদধনপফবভমযরলশষসহ" and \
                (i == 0 or nw[i - 1] != "্"):
            _cand = nw[:i] + "র্" + nw[i + 1:]
            if checker.freq_rank.get(_norm_bn(_cand),
                                     99999) < 25000:
                add(_cand)
    # য/ব/ম-ফলা simplified to a doubled consonant written
    # without virama: বিদদা->বিদ্যা, সত্ত->সত্য,
    # গুরুত্ত->গুরুত্ব, আত্তা->আত্মা, পদ্দ->পদ্ম, ধন্ন->ধন্য.
    # Candidates are frequency-ordered (সত্য before সত্ত্ব).
    _dbl = []
    for i in range(len(nw) - 1):
        if nw[i] == nw[i + 1] and nw[i] in \
                "কগচজটডণতদনপবমরলশষসহ":
            for _ph in ("্য", "্ব", "্ম"):
                _cand = _norm_bn(nw[:i + 1] + _ph + nw[i + 2:])
                if _cand in checker.words or \
                        _cand in checker.extra or \
                        checker.known(_cand):
                    _dbl.append(_cand)
        # C+virama+C (ত্ত/দ্দ/ন্ন) -> C+য/ব/ম-ফলা
        if i + 2 < len(nw) and nw[i + 1] == "্" and \
                nw[i] == nw[i + 2] and nw[i] in \
                "কগচজটডণতদনপবমরলশষসহ":
            for _ph in ("য", "ব", "ম"):
                _cand = _norm_bn(nw[:i + 2] + _ph + nw[i + 3:])
                if _cand in checker.words or \
                        _cand in checker.extra or \
                        checker.known(_cand):
                    _dbl.append(_cand)
    if nw not in checker.words:
        _dbl += [_norm_bn(c.replace("ব্যা", "ব্য", 1))
                 for c in list(_dbl) if "ব্যা" in c]
        for _cand in sorted(set(_dbl), key=lambda c:
                            checker.freq_rank.get(c, 99999)):
            add(_cand)
    if "ন্য" in nw:
        add(nw.replace("ন্য", "ণ্য", 1))
    # র-ফলা virama dropped: শুকরবারে->শুক্রবারে, পতর->পত্র,
    # মিতর->মিত্র, সমুদর->সমুদ্র, পরেম->প্রেম, গরাম->গ্রাম
    # (করলাম/গরম/সরল repairs are not common words;
    # শুকর 'pig' is taught in bn_extra and exempt above).
    for i in range(len(nw) - 1):
        if nw[i + 1] == "র" and nw[i] in \
                "কখগঘচছজঝটঠডঢতথদধপফবভমশষসহ" and \
                (i == 0 or nw[i - 1] != "্"):
            _cand = nw[:i + 1] + "্" + nw[i + 1:]
            if checker.freq_rank.get(_norm_bn(_cand),
                                     99999) < 20000:
                add(_cand)
                add(_cand.replace("ন", "ণ", 1))
                add(_cand.replace("ু", "ূ", 1))
    # ব-ফলা dropped: সাধীন->স্বাধীন, সাগত->স্বাগত,
    # সপ্ন->স্বপ্ন, বিস্ব->বিশ্ব, বাস্ত->ব্যস্ত (বাস্তব safe:
    # ব্যস্তব is not a word).
    if nw.startswith("সা"):
        add("স্বা" + nw[2:])
    if nw.startswith("স") and len(nw) > 3 and nw[2] == "্":
        add("স্ব" + nw[1:])
    if "স্ব" in nw:
        add(nw.replace("স্ব", "শ্ব", 1))
    if nw.startswith("বা") and "স্ত" in nw:
        add("ব্য" + nw[2:])
    # ঞ্চ/ম্প/ণ্ড/ষ্ট/ষ্ঠ written নচ/মপ/ন্ড/স্ট/স্ঠ:
    # অনচল->অঞ্চল, সমপদ->সম্পদ, খন্ড->খণ্ড, কস্টের->কষ্টের,
    # শ্রেস্ঠ->শ্রেষ্ঠ, ষস্ঠ->ষষ্ঠ
    for a, b in (("নচ", "ঞ্চ"), ("মপ", "ম্প"), ("ন্ড", "ণ্ড"),
                 ("স্ট", "ষ্ট"), ("স্ঠ", "ষ্ঠ"), ("নজ", "ঞ্জ")):
        if a in nw and not nw.startswith(
                _norm_bn("খ্রিস্ট")):
            add(nw.replace(a, b, 1))
    # ঈয় written িয়: জাতিয়->জাতীয়, দেশিয়->দেশীয়
    # (প্রিয়/দিয়ে repairs are not words); িয়->িক:
    # আঞ্চলিয়->আঞ্চলিক
    _iya = _norm_bn("িয়")
    if nw.endswith(_iya):
        add(nw[:-len(_iya)] + _norm_bn("ীয়"))
        add(nw[:-len(_iya)] + "িক")
    # বিসর্গ dropped after নি/দু/অন্ত/প্রাত/স্বত:
    # নিশ্বাস->নিঃশ্বাস, দুসাহস->দুঃসাহস,
    # নিসন্দেহে->নিঃসন্দেহে, অন্তকরণ->অন্তঃকরণ,
    # প্রাতরাশ->প্রাতঃরাশ, সতস্ফূর্ত->স্বতঃস্ফূর্ত
    for pre, nxts in (("নিঃ", "শস"), ("দুঃ", "শসখ"),
                      ("অন্তঃ", "ক"), ("প্রাতঃ", "র"),
                      ("স্বতঃ", "স"), ("বহিঃ", "কশস"),
                      ("অধঃ", "প")):
        bare = pre.replace("ঃ", "")
        if nw.startswith(bare) and len(nw) > len(bare) \
                and nw[len(bare)] in nxts:
            add(pre + nw[len(bare):], force=True)
    if nw.startswith("সত") and "স্ফূর্ত" in nw:
        add("স্বতঃ" + nw[2:], force=True)
    # ড়/ঢ় nukta dropped: বড->বড়, পডছে->পড়ছে, গাঢ->গাঢ়,
    # গাডি->গাড়ি (ডাক/ঢাকা repairs are not common words)
    for a, b in (("ড", "ড়"), ("ঢ", "ঢ়")):
        start = 0
        while True:
            i = nw.find(a, start)
            if i < 0:
                break
            cand = nw[:i] + b + nw[i + 1:]
            if checker.freq_rank.get(_norm_bn(cand),
                                     99999) < 30000:
                add(cand)
            start = i + 1
    # Geminate dropped: উলেখ->উল্লেখ, সমেলন->সম্মেলন,
    # সমতি->সম্মতি, উনতি->উন্নতি, সন্যাস->সন্ন্যাস.
    # Only when typed form is not a dictionary word.
    if nw not in checker.words:
        for i, ch in enumerate(nw):
            if ch in "কগচজটডণতদনপবমরলশষসহ" and \
                    (i == 0 or nw[i - 1] != "্"):
                add(nw[:i] + ch + "্" + nw[i:], strict=True)
    # চন্দ্রবিন্দু dropped: কাচের->কাঁচের, বাশের->বাঁশের,
    # আচলে->আঁচলে, ফাদ->ফাঁদ, কাটা slot is contextual.
    # Insert ঁ after the first vowel sign / initial vowel;
    # attested typed forms need a twice-as-common repair
    # (add() guard), so কাদা 'mud' / বাধা 'obstacle' stay.
    for i, ch in enumerate(nw):
        if ch in "ািীুূৃেৈোৌ" or (i == 0 and ch in "আইউএও"):
            add(nw[:i + 1] + "ঁ" + nw[i + 1:], strict=True)
            break
    # Word-final ৎ written ত: মহত->মহৎ, শরত->শরৎ,
    # বিপত->বিপৎ (করত/বলত verb forms: repair not a word)
    if nw.endswith("ত") and len(nw) >= 3:
        add(nw[:-1] + "ৎ")
        add(nw[:-1] + "ৎ" + "")
    # Initial ণ is never standard (ণত্ব is a grammar term:
    # its repair নত্ব is not a word): ণারী->নারী, ণাম->নাম
    if nw.startswith("ণ"):
        add("ন" + nw[1:])
    if "ুরয" in nw:
        add(nw.replace("ুরয", "ূর্য", 1))
    if "রয" in nw:
        add(nw.replace("রয", "র্য", 1))
        add(nw.replace("ধরয", "ধৈর্য", 1))
    if "দারথ" in nw:
        add(nw.replace("দারথ", "দ্যার্থ", 1))
    if "রথী" in nw:
        add(nw.replace("রথী", "র্থী", 1))
    # Colloquial গুলা -> গুলো: ছেলেগুলা->ছেলেগুলো
    if nw.endswith("গুলা"):
        add(nw[:-4] + "গুলো")
    # Locative তে on consonant stem -> ে: স্কুলতে->স্কুলে,
    # বাজারতে->বাজারে, ঘরতে->ঘরে; াতে -> ায়: ঢাকাতে->
    # ঢাকায় (হাতে/সাথে/রাতে repairs হায়/সায়/রায় are not
    # known common words; verb infinitives করতে are attested
    # and their repair করে is blocked by the freq guard).
    if nw.endswith("াতে") and len(nw) >= 5:
        add(nw[:-3] + "ায়")
    elif nw.endswith("তে") and len(nw) >= 4 and \
            nw[-3] not in "ািীুূৃেৈোৌ":
        # Consonant stem only: স্কুলতে->স্কুলে, but
        # নথিতে/বৃষ্টিতে/লাইব্রেরিতে are correct as-is.
        add(nw[:-2] + "ে", strict=True)
    # Truncated classifier stem (round 19): খাতট->খাতাটি,
    # দরজট->দরজাটি (missing া before ট), নদিট->নদীটি
    # (stem ি for ী before ট). Repair = known stem + টি;
    # outside the `if not out` insertion block below, which
    # earlier repairs (দরজা) would otherwise suppress.
    if nw.endswith("ট") and len(nw) >= 3 and typed_freq >= 25000:
        _stem19 = nw[:-1]
        # stem+া must be the common noun (খাতা/দরজা), not a
        # rare look-alike (কলমা/গাছা/ফুলা) when the bare stem
        # is itself the common noun (কলমট->কলমটি).
        if checker.freq_rank.get(_stem19 + "া", 99999) < 20000 \
                and checker.freq_rank.get(_stem19, 99999) \
                > checker.freq_rank.get(_stem19 + "া", 99999):
            add(_stem19 + "াটি", force=True)
        if _stem19.endswith("ি") and (
                _stem19[:-1] + "ী" in checker.words
                or _stem19[:-1] + "ী" in checker.extra
                or _stem19[:-1] + "ী" in BN_COMMON):
            add(_stem19[:-1] + "ীটি", force=True)
    # Round 18: missing vowel sign / chandrabindu / virama
    # (ঢাকয়->ঢাকায়, হারয়ে->হারিয়ে, নির্বচনে->নির্বাচনে,
    # বিমনবন্দর->বিমানবন্দর, মন্দর->মন্দির, পেনসিল->পেন্সিল,
    # বেধেছে->বেঁধেছে). Typed form must be corpus-unattested
    # and the repair a frequent attested word, so correct
    # rare words are not pulled to a common neighbour.
    _typed_stem18 = nw
    for _suf18 in ("য়", "ে", "তে", "কে", "এর", "টি",
                   "টা", "গুলো", "গুলি", "দের"):
        _s18 = _norm_bn(_suf18)
        if nw.endswith(_s18) and len(nw) > len(_s18) + 1:
            _cand_stem18 = nw[:-len(_s18)]
            # য় locative needs a vowel-final stem (খরা+য়,
            # ঢাকা+য়); ঢাক+য় is the typo, not an inflection.
            if _suf18 == "য়" and not _cand_stem18.endswith(
                    ("া", "ি", "ী", "ো", "ু", "ূ", "ে")):
                continue
            _typed_stem18 = _cand_stem18
            break
    if not out and typed_freq >= 25000 and not nw.endswith(
            _norm_bn("ত্ব")) \
            and nw not in BN_COMMON \
            and nw not in checker.extra and not (
            nw.endswith(tuple(_norm_bn(x) for x in (
                "লাম", "লেন", "ছি", "ছে", "ছেন", "ছো",
                "বো", "বে", "বেন", "তাম", "তেন")))) and not (
            _typed_stem18 != nw and (
                _typed_stem18 in checker.extra
                or _typed_stem18 in BN_COMMON
                or checker.freq_rank.get(_typed_stem18, 99999)
                < 25000)):
        # Correct inflected form (খরায়=খরা+য়, সংসদে,
        # ভবনটি) never gets an insertion repair.
        for _i18 in range(1, len(nw)):
            for _ins18 in ("া", "ি", "ী", "ু", "ূ", "ে",
                           "ো", "ঁ", "্", "ৃ"):
                _cand18 = nw[:_i18] + _ins18 + nw[_i18:]
                _stem18 = _cand18
                for _suf18 in ("য়", "ে", "তে", "কে", "এর",
                               "র", "ছি", "ছে", "ছেন", "ছো",
                               "লাম", "লেন", "গুলো", "গুলি",
                               "টি", "টা"):
                    _s18 = _norm_bn(_suf18)
                    if _cand18.endswith(_s18) and \
                            len(_cand18) > len(_s18) + 1:
                        _stem18 = _cand18[:-len(_s18)]
                        break
                if _ins18 in ("ঁ", "্") and not (
                        checker.freq_rank.get(_cand18, 99999)
                        < 20000 or _cand18 in checker.extra
                        or _cand18 in BN_COMMON):
                    continue
                if checker.freq_rank.get(_cand18, 99999) \
                        < 20000 or (
                        (_cand18 in checker.words
                         or _cand18 in checker.extra
                         or _cand18 in BN_COMMON
                         or _stem18 in checker.extra
                         or _stem18 in BN_COMMON
                         or checker.freq_rank.get(
                             _stem18, 99999) < 25000)
                        and checker.known(_cand18)):
                    add(_cand18, force=True)
        if nw.startswith("খ") and len(nw) >= 3:
            _cand18 = "ক্ষ" + nw[1:]
            if checker.freq_rank.get(_cand18, 99999) < 5000:
                add(_cand18, force=True)
        # double confusable swap: প্রানি->প্রাণী (ন->ণ + ি->ী)
        if "ন" in nw and "ি" in nw:
            add(nw.replace("ন", "ণ", 1).replace("ি", "ী", 1),
                force=True)
        if "স" in nw and "ি" in nw:
            add(nw.replace("স", "ষ", 1).replace("ি", "ী", 1),
                force=True)
    return out


def _rule_issues(text: str, tokens, strict: bool,
                 long_sentence_words: int,
                 bn_checker=None, en_checker=None) -> list[Issue]:
    issues: list[Issue] = []
    words = [t[0] for t in tokens]
    bn_words = [_norm_bn(w) for w, _s, _e, lang in tokens
                if lang == "bn"]


    # --- Round 11 BN confusables (warning, slot-guarded) -----
    # চন্দ্রবিন্দু homographs + নেই/নেয়: the correct member in
    # its own semantic slot is never flagged.
    _bn_all = {_norm_bn(t[0]) for t in tokens if t[3] == "bn"}
    for _i, (_w, _st, _en, _lang) in enumerate(tokens):
        if _lang != "bn":
            continue
        _nw = _norm_bn(_w)
        _prev = _norm_bn(tokens[_i - 1][0]) if _i else ""
        _next = (_norm_bn(tokens[_i + 1][0])
                 if _i + 1 < len(tokens) else "")
        _fix = None
        if _nw == _norm_bn("বাঁশে") and (
                _next == _norm_bn("করে")
                or _bn_all & {_norm_bn(x) for x in (
                    "অফিস", "স্কুলে", "বাজারে", "ঢাকা", "যাত্রী",
                    "স্টেশন", "চড়ে", "উঠে")}):
            _fix = "বাসে"
        elif _nw == _norm_bn("বাঁস") and _bn_all & {
                _norm_bn(x) for x in (
                    "ছাড়লে", "যাত্রী", "স্টেশন", "চলবে",
                    "থামবে", "আসবে")}:
            _fix = "বাস"
        elif _nw in (_norm_bn("হাস"), _norm_bn("হাসের")) and (
                _next in {_norm_bn(x) for x in (
                    "পুকুরে", "নদীতে", "ডিম", "সাঁতার",
                    "মাংস", "পালক")}
                or _bn_all & {_norm_bn(x) for x in (
                    "পুকুরে", "সাঁতার", "ডিম")}):
            _fix = "হাঁস" if _nw == _norm_bn("হাস") else "হাঁসের"
        elif _nw == _norm_bn("শাখা") and _bn_all & {
                _norm_bn(x) for x in (
                    "পরে", "হাতে", "পরেছে", "সাজল", "নববধূ",
                    "মেয়েটি", "বধূ")}:
            _fix = "শাঁখা"
        elif _nw in (_norm_bn("শাঁখা"), _norm_bn("শাঁখায়")) and (
                _prev == _norm_bn("গাছের")
                or _bn_all & {_norm_bn(x) for x in (
                    "গাছের", "গাছে", "ডালে")}):
            _fix = ("শাখা" if _nw == _norm_bn("শাঁখা")
                    else "শাখায়")
        elif _nw in (_norm_bn("আধার"), _norm_bn("আধারে")) and (
                _next in {_norm_bn(x) for x in (
                    "রাতে", "ঘন", "কিছুই", "দেখা")}
                or _bn_all & {_norm_bn(x) for x in (
                    "রাতে", "অন্ধকার", "কিছুই")}):
            _fix = ("আঁধার" if _nw == _norm_bn("আধার")
                    else "আঁধারে")
        elif _nw == _norm_bn("গায়ের") and _next in {
                _norm_bn(x) for x in (
                    "মানুষ", "লোক", "পথ", "রাস্তা", "বাড়ি",
                    "মাঠ", "স্কুল", "হাট", "বাজার", "ছেলে",
                    "মেয়ে", "মানুষের")}:
            _fix = "গাঁয়ের"
        elif _nw in (_norm_bn("তাত"), _norm_bn("তাতের")) and (
                _next in {_norm_bn(x) for x in (
                    "বুনে", "শাড়ি", "কাপড়", "বোনা")}
                or _bn_all & {_norm_bn(x) for x in (
                    "বুনে", "শাড়ি", "কাপড়")}):
            _fix = "তাঁত" if _nw == _norm_bn("তাত") else "তাঁতের"
        elif _nw.startswith(_norm_bn("হাঁস")) and _nw[
                len(_norm_bn("হাঁস")):] in {
                _norm_bn(x) for x in (
                    "তে", "ছি", "ছে", "ছেন", "ছো", "ল",
                    "লাম", "লেন", "বে", "ব", "তাম")}:
            # হাঁসতে/হাঁসছে: duck + verb suffix is not a word;
            # laughing is হাসতে/হাসছে.
            _fix = _norm_bn("হাস") + _nw[len(_norm_bn("হাঁস")):]
        elif _nw == _norm_bn("নেয়") and (
                _bn_all & {_norm_bn(x) for x in ("কেউ", "কিছু")}
                or _norm_bn("কাছে") in _bn_all
                # Round 12 existential frame: possessive/
                # locative opening + inanimate noun + নেয়
                # (আমার পকেটে টাকা নেয়, এখানে জায়গা নেয়).
                # A name/pronoun subject opening (রহিম পকেটে
                # টাকা নেয় = taking) never matches.
                or (tokens and _norm_bn(tokens[0][0]) in {
                    _norm_bn(x) for x in (
                        "আমার", "তোমার", "তার", "আপনার",
                        "তাদের", "আমাদের", "এখানে", "সেখানে",
                        "ঘরে", "বাড়িতে", "টেবিলে", "ব্যাগে",
                        "পকেটে")}
                    and _prev in {_norm_bn(x) for x in (
                        "টাকা", "জায়গা", "বই", "কলম", "খাবার",
                        "পানি", "চাল", "সময়", "সুযোগ", "আসন",
                        "সিট", "কিছু", "কেউ")})) and not (
                _bn_all & {_norm_bn(x) for x in (
                    "সে", "তিনি", "তারা", "তুমি", "আপনি",
                    "আমি", "আমরা", "তোমরা", "ওরা", "এরা",
                    "তাঁরা")}):
            # Existential slot: ঘরে কেউ নেয় / আমার কাছে টাকা
            # নেয় -> নেই (সে আমার কাছে বই নেয় stays correct).
            _fix = "নেই"
        elif _nw == _norm_bn("নেই"):
            _subj = next(
                (_norm_bn(t[0]) for t in tokens[:_i]
                 if t[3] == "bn" and _norm_bn(t[0]) in {
                     _norm_bn(x) for x in (
                         "সে", "তিনি", "তারা", "তুমি",
                         "আপনি", "আপনারা", "তাঁরা",
                         # Round 12: আমি/আমরা/তোমরা/ওরা/এরা
                         # taking slots (আমি বইটা নেই -> নিই).
                         "আমি", "আমরা", "তোমরা", "ওরা",
                         "এরা", "যারা", "ও", "এ")}), None)
            if _subj and _prev and not any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "কিন্তু", "তবে", "অথচ")}
                    for t in tokens[:_i]) and _prev not in {
                    _norm_bn(x) for x in (
                        "এখন", "আজ", "কাল", "আর", "ভালো",
                        "ঠিক", "সুস্থ", "ব্যস্ত", "রাজি", "খুশি",
                        "সেখানে", "এখানে", "কোথাও", "বাড়িতে",
                        "অফিসে", "স্কুলে")} \
                    and not _prev.endswith(
                    tuple(_norm_bn(x) for x in (
                        "তে", "য়ে", "য়", "খানে"))) and _prev not in {
                    _norm_bn(x) for x in ("কেউ", "কিছু")}:
                # সে বইটা নেই -> নেয় (taking); সে বাড়িতে নেই
                # (locative before নেই) stays correct.
                _fix = {
                    _norm_bn("সে"): "নেয়",
                    _norm_bn("তারা"): "নেয়",
                    _norm_bn("ওরা"): "নেয়",
                    _norm_bn("এরা"): "নেয়",
                    _norm_bn("যারা"): "নেয়",
                    _norm_bn("ও"): "নেয়",
                    _norm_bn("এ"): "নেয়",
                    _norm_bn("তুমি"): "নাও",
                    _norm_bn("তোমরা"): "নাও",
                    _norm_bn("আমি"): "নিই",
                    _norm_bn("আমরা"): "নিই",
                }.get(_subj, "নেন")
        if _fix is None:
            # --- Round 12 BN slots (warning, slot-guarded) ---
            _final = _i == len(tokens) - 1
            _ctx = _bn_all
            def _has(*ws):
                return bool(_ctx & {_norm_bn(x) for x in ws})
            if _nw == _norm_bn("বই") and _final and _has(
                    "বোঝা", "ভার", "মাল") and _has(
                    "সে", "তারা", "ওরা", "এরা", "তিনি", "তাঁরা"):
                _fix = "বয়"  # সে বোঝা বই -> বয় (বওয়া)
            elif _nw == _norm_bn("সই") and _final and _prev in {
                    _norm_bn(x) for x in (
                        "কষ্ট", "ব্যথা", "যন্ত্রণা")} and _has(
                    "সে", "তারা", "ওরা", "এরা", "তিনি", "তাঁরা"):
                _fix = "সয়"  # সে কষ্ট সই -> সয় (সওয়া)
            elif _nw == _norm_bn("তারা") and _has(
                    "এলেন", "গেলেন", "বললেন", "করলেন", "আসেন",
                    "যান", "বলেন", "করেন", "দেন", "নেন", "খান",
                    "পড়েন", "লেখেন", "শোনেন", "দেখেন", "থাকেন",
                    "হবেন", "যাবেন", "আসবেন", "করবেন", "খাবেন",
                    "বলবেন", "দেবেন", "নেবেন"):
                _fix = "তাঁরা"  # তারা এলেন -> তাঁরা এলেন
            elif _nw == _norm_bn("তাঁরা") and _has(
                    "এলো", "গেল", "বলল", "করল", "আসে", "যায়",
                    "বলে", "করে", "দেয়", "নেয়", "খায়", "পড়ে"):
                _fix = "তারা"
            elif _nw == _norm_bn("হাঁটে") and (
                    _next in {_norm_bn(x) for x in (
                        "সপ্তাহে", "কাল", "আজ", "সকালে")}
                    or _has("বসবে", "বসে", "মেলা")) and not _has(
                    "সে", "আমি", "তুমি", "আপনি", "তারা", "ওরা"):
                _fix = "হাটে"  # হাঁটে বাজার বসে -> হাটে
            elif _nw == _norm_bn("হাটা") and _has(
                    "সকালে", "রোজ", "প্রতিদিন", "ব্যায়াম",
                    "করে", "করি", "করো"):
                _fix = "হাঁটা"
            elif _nw == _norm_bn("কাঁদা") and _has(
                    "মাঠে", "রাস্তায়", "জমে", "জমেছে", "মাটি",
                    "পায়ে", "কাদা"):
                _fix = "কাদা"
            elif _nw.startswith(_norm_bn("কাদ")) and _nw[
                    len(_norm_bn("কাদ")):] in {
                    _norm_bn(x) for x in (
                        "তে", "ছে", "ছি", "ছেন", "ল", "লাম",
                        "লেন", "বে", "ব")} and (
                    _has("শিশু", "শিশুটি", "বাচ্চা", "বাচ্চাটা",
                         "মেয়ে", "ছেলে", "কাঁদতে")
                    or _next == _nw or _prev == _nw):
                _fix = _norm_bn("কাঁদ") + _nw[len(_norm_bn("কাদ")):]
            elif _nw == _norm_bn("বাঁধা") and _has(
                    "পথে", "পেয়ে", "এলে", "আসে", "দিল",
                    "দেওয়া", "বিপদ", "বাধা"):
                _fix = "বাধা"
            elif _nw == _norm_bn("বাধা") and _has(
                    "গরু", "গরুটা", "ছাগল", "গাছে", "গাছের",
                    "খুঁটি", "দড়ি", "নৌকা", "বোঝা"):
                _fix = "বাঁধা"
            elif _nw == _norm_bn("চাপা") and _has(
                    "ফুল", "ফুলের", "গাছে", "ফুটেছে", "গন্ধ"):
                _fix = "চাঁপা"
            elif _nw == _norm_bn("চাঁপা") and _has(
                    "পড়ে", "পড়ল", "কথা", "কথাটা", "গেল",
                    "দিয়ে", "রাখা"):
                _fix = "চাপা"
            elif _nw == _norm_bn("দাঁড়ি") and _has(
                    "মুখে", "মুখের", "রেখেছেন", "রাখে", "সাদা",
                    "পাকা", "গোঁফ"):
                _fix = "দাড়ি"
            elif _nw == _norm_bn("দাড়ি") and _has(
                    "বাক্যের", "বাক্য", "শেষে", "দাও", "চিহ্ন",
                    "যতি"):
                _fix = "দাঁড়ি"
            elif _nw == _norm_bn("বাসি") and _has(
                    "বাজিয়ে", "বাজায়", "বাজানো", "সুর"):
                _fix = "বাঁশি"
            elif _nw == _norm_bn("বাঁশি") and _next in {
                    _norm_bn(x) for x in (
                        "ভাত", "খাবার", "রুটি", "তরকারি")}:
                _fix = "বাসি"
            elif _nw == _norm_bn("কাটা") and _has(
                    "গাছে", "গাছের", "সাবধানে", "লাগবে",
                    "বিঁধে", "পায়ে"):
                _fix = "কাঁটা"
            elif _nw == _norm_bn("গাথা") and _has(
                    "মালা", "মালাটা", "ফুল", "সুতা", "সুঁই"):
                _fix = "গাঁথা"
            elif _nw == _norm_bn("পাক") and _has(
                    "কাদা", "কাদায়", "মাটি", "আটকে", "পাঁক"):
                _fix = "পাঁক"
            elif _nw == _norm_bn("পাঁক") and _has(
                    "ভাত", "আম", "ফল", "রান্না", "হচ্ছে",
                    "ধরেছে", "কাঁঠাল"):
                _fix = "পাক"
            else:
                # Inflected চন্দ্রবিন্দু stems: typed stem +
                # suffix, semantic context decides.
                for _stem, _fstem, _sufs, _words in (
                        ("কাচ", "কাঁচ",
                         ("", "ের", "টা", "ে", "গুলো", "া"),
                         ("জানালা", "জানালার", "গ্লাস", "বোতল",
                          "ভেঙে", "ভেঙেছে", "আয়না", "আম",
                          "মরিচ", "সবজি")),
                        ("বাক", "বাঁক", ("", "টা", "ে", "ের"),
                         ("নদী", "নদীর", "রাস্তা", "পথ", "ঘুরে",
                          "মোড়", "গেছে")),
                        ("হাস", "হাঁস",
                         ("গুলো", "গুলোর", "গুলোকে", "েরা"),
                         ("পুকুরে", "ডিম", "সাঁতার", "পাড়ে",
                          "নদীতে")),
                        ("শাখা", "শাঁখা", ("গুলো", "গুলোর"),
                         ("পরে", "পরেছে", "হাতে", "সাজল",
                          "মেয়েটি", "বধূ")),
                        ("বাসঝাড়", "বাঁশঝাড়", ("", "ে", "ের"),
                         ("পাখি", "ডাকে", "গাছ", "বাগান")),
                        ("বাসবাগান", "বাঁশবাগান", ("", "ে", "ের"),
                         ("পাখি", "ডাকে", "গাছ")),
                        ("চাদ", "চাঁদ", ("টা", "ের", "ে"),
                         ("আকাশে", "উঠেছে", "মেঘে", "আলো",
                          "ঢাকা", "রাত")),
                        ("ফাক", "ফাঁক", ("টা", "গুলো", "ে"),
                         ("দিয়ে", "আলো", "বাতাস", "ঢোকে",
                          "আসে")),
                        ("বাধ", "বাঁধ", ("টা", "ের", "ে"),
                         ("ভেঙে", "পানি", "নদী", "ঢুকল",
                          "ভেঙেছে")),
                        ("হাড়ি", "হাঁড়ি",
                         ("গুলোতে", "টা", "তে", "র", "গুলো"),
                         ("ভাত", "রান্না", "দুধ", "পানি",
                          "চুলা", "হচ্ছে")),
                        ("তাতি", "তাঁতি", ("", "রা", "র", "দের"),
                         ("কাপড়", "বোনে", "শাড়ি", "তাঁত",
                          "বুনে"))):
                    _ns, _nf = _norm_bn(_stem), _norm_bn(_fstem)
                    if _nw.startswith(_ns) and _nw[len(_ns):] in {
                            _norm_bn(x) for x in _sufs} and _has(
                            *_words):
                        _fix = _nf + _nw[len(_ns):]
                        break
        if _fix:
            issues.append(_issue(
                _st, _en, _w, "confusable", "bn", [_fix],
                severity="warning",
                explanation="এই জায়গায় অন্য শব্দটা বসে — "
                            "বানান কাছাকাছি হলেও অর্থ আলাদা।"))

    for idx, (w, start, end, lang) in enumerate(tokens):
        low = w.lower()
        prev = tokens[idx - 1] if idx else None
        nxt = tokens[idx + 1] if idx + 1 < len(tokens) else None

        if lang == "bn":
            nw = _norm_bn(w)
            # Strict প্রমিত variant
            if nw in BN_VARIANTS and strict:
                issues.append(_issue(
                    start, end, w, "variant", "bn",
                    [BN_VARIANTS[nw]], severity="warning"))
            # Misspellings present in the .dic itself.
            # Joined-না forms defer to the person-aware joined-না
            # rule below (তিনি আসবেনা -> আসবেন না, not আসবে না).
            if nw in BN_KNOWN_MISSPELLINGS and not (
                    nw.endswith(_norm_bn("না"))
                    and nw[:-2].endswith(tuple(_norm_bn(x) for x in (
                        "বেন", "বে", "বো", "ব", "ছেন", "ছে",
                        "ছি", "লেন", "লে", "লাম", "তেন", "তে",
                        "তাম")))):
                issues.append(_issue(
                    start, end, w, "spelling", "bn",
                    [BN_KNOWN_MISSPELLINGS[nw]]))
            # Grammar-book rules (ণত্ব/ষত্ব/সন্ধি/রেফ/প্রমিত...)
            gfix = _grammar_word_fix(nw, bn_checker)
            if gfix and not any(i.start == start for i in issues):
                # Both forms dictionary-known = প্রচলিত variant
                # choice (পুরানো/চিত্রায়ন/সহধর্মিনী), warning
                # only — correct text is never red-flagged.
                _sev = "warning" if (
                    nw in BN_PROMITO_FIXES
                    or nw in BN_FINAL_VISARGA
                    or (bn_checker is not None
                        and bn_checker._root_known(nw))
                    or (bn_checker is not None
                        and _norm_bn(gfix[0])
                        not in bn_checker.freq_rank
                        and _norm_bn(gfix[0])
                        not in bn_checker.extra
                        and _norm_bn(gfix[0])
                        not in BN_COMMON)) else "error"
                issues.append(_issue(
                    start, end, w, "grammar", "bn", [gfix[0]],
                    severity=_sev, explanation=gfix[1]))
            _bn_reps = _bn_pattern_repairs(nw, bn_checker) \
                if bn_checker is not None else []
            if nw == _norm_bn("পরিখা") and {
                    _norm_bn(t[0]) for t in tokens
                    if t[3] == "bn"} & {_norm_bn(x) for x in (
                        "খনন", "দুর্গের", "দুর্গ", "চারপাশে",
                        "খন্দক", "গভীর")}:
                _bn_reps = []  # পরিখা = ditch, correct here
            if _bn_reps and not any(i.start == start
                                    for i in issues):
                # Merge repair candidates into the ranked
                # suggestion list (নদি: repair নাদি must not
                # hide নদী; গভির: গভীর ranks first).
                _merged18 = bn_checker.suggest(
                    nw,
                    prev_word=prev[0] if prev else None,
                    next_word=nxt[0] if nxt else None)
                for _r18 in _bn_reps:
                    if _r18 not in _merged18:
                        _merged18.append(_r18)
                issues.append(_issue(
                    start, end, w, "spelling", "bn",
                    _merged18[:5],
                    severity="warning" if bn_checker.known(nw)
                    else "error",
                    explanation="বানানের নিয়ম অনুযায়ী এই রূপটি "
                                "শুদ্ধ নয়।"))
            elif nw in BN_PROMITO_FIXES and not any(
                    i.start == start for i in issues) and not (
                    nw == _norm_bn("কেনো") and prev is not None
                    and _norm_bn(prev[0]) in (
                        _norm_bn("কী"), _norm_bn("কি"))):
                issues.append(_issue(
                    start, end, w, "variant", "bn",
                    [BN_PROMITO_FIXES[nw]], severity="warning",
                    explanation="প্রমিত বানানে অ-তৎসম শব্দে ঈ নয়,"
                                " ই হয়।"))
            # কি/কী (guarded): হ্যাঁ-না প্রশ্নে কি, সর্বনামে কী।
            # এটা কি তোমার বই? (yes/no) is correct, never flagged.
            _time_after_verb = idx + 2 < len(tokens) and \
                _norm_bn(tokens[idx + 2][0]) in {
                    _norm_bn(x) for x in (
                        "কাল", "আজ", "সকালে", "বিকেলে", "রাতে",
                        "এখন", "আগামীকাল", "দুপুরে", "সন্ধ্যায়",
                        "তখন", "কখন")}
            if nw == _norm_bn("কী") and nxt is not None and (
                    (prev is not None and _norm_bn(prev[0]) in
                     {_norm_bn(x) for x in ("এটা", "ওটা", "সেটা")}
                     and _norm_bn(nxt[0]) in
                     {_norm_bn(x) for x in (
                         "তোমার", "আমার", "তার", "আপনার",
                         "তাদের", "আমাদের")})
                    or (prev is not None
                     and _norm_bn(prev[0]) in _BN_YESNO_SUBJECTS
                     and _norm_bn(nxt[0]) in _BN_YESNO_VERBS)
                    or (prev is None
                        and _norm_bn(nxt[0]) in _BN_YESNO_SUBJECTS)):
                issues.append(_issue(
                    start, end, w, "grammar", "bn", ["কি"],
                    severity="warning",
                    explanation="হ্যাঁ/না উত্তরের প্রশ্নে ‘কি’ হয়,"
                                " ‘কী’ নয়।"))
            elif nw == _norm_bn("কি") and (
                    (nxt is not None and _norm_bn(nxt[0]) in
                     BN_KI_NEXT_NOUNS | BN_KI_NEXT_ADJ)
                    or (nxt is not None and _norm_bn(nxt[0]) in
                        {_norm_bn(x) for x in (
                            "জন্য", "চাও", "চান", "বলল", "বলবে",
                            "খাবে", "খেল", "করবে", "দেখবে",
                            "শুনবে", "পড়বে", "লিখবে", "জানো",
                            "জানেন", "দেবে", "নেবে", "কিনবে",
                            "পাবে", "হয়েছে", "হলো", "করল",
                            "দিল", "নিল", "পেল")}
                        and ((idx + 2 < len(tokens)
                              and not _time_after_verb)
                             or _norm_bn(nxt[0])
                             == _norm_bn("জন্য")))
                    or (prev is not None
                        and _norm_bn(prev[0]) in
                        {_norm_bn(x) for x in (
                            "নাম", "বয়স", "ঠিকানা", "পেশা",
                            "বাড়ি", "ধর্ম")})):
                issues.append(_issue(
                    start, end, w, "grammar", "bn", ["কী"],
                    severity="warning",
                    explanation="সর্বনাম/বিশেষণ হিসেবে ‘কী’ হয়,"
                                " ‘কি’ নয়।"))
            # --- Round 18 bn: pronoun case, agreement, joins,
            # সাধু perfect generalisation, semantic confusables.
            # Slot-guarded, warning unless certain.
            def _r18bn(fix, kind="grammar", sev="warning"):
                if any(i.start == start and i.kind not in (
                        "spelling",) for i in issues):
                    return
                issues[:] = [i for i in issues
                             if not (i.start == start
                                     and i.kind == "spelling")]
                issues.append(_issue(start, end, w, kind, "bn",
                                     [_norm_bn(fix)],
                                     severity=sev))
            _pw = _norm_bn(prev[0]) if prev else ""
            _nw2 = _norm_bn(nxt[0]) if nxt else ""
            _bn_sent = {_norm_bn(t[0]) for t in tokens
                        if t[3] == "bn"}
            # কী in yes/no slot: subject + কী + time/locative
            if nw == _norm_bn("কী") and _pw in {
                    _norm_bn(x) for x in (
                        "তুমি", "সে", "তিনি", "আপনি", "তারা",
                        "আমরা", "আমি", "তুই")} and _nw2 in {
                    _norm_bn(x) for x in (
                        "আজ", "কাল", "এখন", "বাজারে", "স্কুলে",
                        "বাড়িতে", "অফিসে", "গ্রামে", "শহরে",
                        "ঢাকায়", "মাঠে", "দোকানে", "হাসপাতালে",
                        "আসবে", "যাবে",
                        "গেছে", "এসেছে")}:
                _r18bn("কি")
            # pronoun case: আমি/তুমি/তিনি/আমরা + noun slot
            _CASE18 = {
                "আমি": "আমার", "তুমি": "তোমার",
                "তিনি": "তাঁর", "আমরা": "আমাদের",
                "সে": "তার", "আপনি": "আপনার",
                "তারা": "তাদের", "তুই": "তোর"}
            if w in _CASE18 and _nw2 in {
                    _norm_bn(x) for x in (
                        "নাম", "বাড়ি", "বয়স", "ঠিকানা", "পেশা",
                        "বইটি", "বই", "স্কুল", "গ্রাম", "দেশ",
                        "কাজ", "মা", "বাবা", "ভাই", "বোন",
                        "ছেলে", "মেয়ে", "বন্ধু", "গাড়ি",
                        "মোবাইল", "কলম", "খাতা", "জামা",
                        "হাত", "মাথা", "চোখ", "মন", "কথা")} \
                    and _bn_sent & {_norm_bn(x) for x in (
                        "আছে", "ছিল", "অবস্থিত", "বড়", "ছোট",
                        "কী", "কোথায়", "ভালো", "সুন্দর",
                        "টেবিলে", "একটি")}:
                _r18bn(_CASE18[w])
            # সে as object after subject pronoun -> তাকে
            if nw == _norm_bn("সে") and _pw in {
                    _norm_bn(x) for x in (
                        "আমি", "আমরা", "তুমি", "আপনি",
                        "তারা")} and _nw2 in {
                    _norm_bn(x) for x in (
                        "চিনি", "চেনো", "চেনেন", "জানি",
                        "জানো", "জানেন", "ডেকে", "বললাম",
                        "দেখেছি", "দেখলাম", "খুঁজছি",
                        "চাই", "বলো", "বলুন", "ডাকো",
                        "ডাকুন", "আনো", "আনুন")}:
                _r18bn("তাকে")
            if nw == _norm_bn("সে") and _nw2 in {
                    _norm_bn(x) for x in (
                        "ডেকে", "খবর")} and _bn_sent & {
                    _norm_bn(x) for x in (
                        "আনো", "আনুন", "দাও", "দিন")}:
                _r18bn("তাকে")
            # agreement: আমরা/আমি + 3rd-person present
            _AGR18 = {
                "খেলে": "খেলি", "পড়ে": "পড়ি",
                "গায়": "গাই", "যায়": "যাই",
                "খায়": "খাই", "দেখে": "দেখি",
                "শোনে": "শুনি", "লেখে": "লিখি",
                "বলে": "বলি", "আসে": "আসি",
                "থাকে": "থাকি", "হাঁটে": "হাঁটি",
                "দৌড়ায়": "দৌড়াই", "নাচে": "নাচি",
                "হাসে": "হাসি", "কাঁদে": "কাঁদি"}
            _subj18 = None
            for _t18 in reversed(tokens[max(0, idx - 4):idx]):
                if _t18[3] != "bn":
                    break
                if _norm_bn(_t18[0]) in {
                        _norm_bn(x) for x in (
                            "আমি", "আমরা", "তুমি", "আপনি",
                            "তিনি", "সে", "তারা", "তুই")}:
                    _subj18 = _norm_bn(_t18[0])
                    break
            if w in _AGR18 and _subj18 in (
                    _norm_bn("আমি"), _norm_bn("আমরা")) and (
                    not _nw2 or _nw2 in {
                        _norm_bn(x) for x in (
                            "বিকালে", "সকালে", "রাতে", "দুপুরে",
                            "সন্ধ্যায়", "প্রতিদিন", "রোজ",
                            "আজ", "কাল", "এখন", "ভালো",
                            "মাঠে", "বাড়িতে", "স্কুলে")}):
                # পড়ে ঘুমাব = conjunctive, never flag.
                _r18bn(_AGR18[w], "subject-verb")
            # আমি + -েছিল -> -েছিলাম; তিনি/আপনি -> -েছিলেন
            if nw.endswith(_norm_bn("েছিল")) and _subj18 == \
                    _norm_bn("আমি"):
                _r18bn(w + "াম", "subject-verb")
            if nw.endswith(_norm_bn("েছিল")) and _subj18 in (
                    _norm_bn("তিনি"), _norm_bn("আপনি")):
                _r18bn(w + "েন", "subject-verb")
            # তুমি + আপনি-imperative -> তুমি-imperative
            _IMP18 = {"বসুন": "বসো", "করুন": "করো",
                      "যান": "যাও", "খান": "খাও",
                      "দিন": "দাও", "নিন": "নাও",
                      "বলুন": "বলো", "শুনুন": "শোনো",
                      "দেখুন": "দেখো", "আসুন": "এসো",
                      "পড়ুন": "পড়ো", "লিখুন": "লেখো"}
            if w in _IMP18 and _subj18 == _norm_bn("তুমি"):
                _r18bn(_IMP18[w], "subject-verb")
            _IMP18B = {"বসো": "বসুন", "করো": "করুন",
                       "যাও": "যান", "খাও": "খান",
                       "দাও": "দিন", "নাও": "নিন",
                       "বলো": "বলুন", "শোনো": "শুনুন",
                       "দেখো": "দেখুন", "পড়ো": "পড়ুন",
                       "লেখো": "লিখুন"}
            if w in _IMP18B and _subj18 == _norm_bn("আপনি"):
                _r18bn(_IMP18B[w], "subject-verb")
            # তুই + তুমি-form -> তুই-form (round 19: full
            # present paradigm; যাও/খাও only in question/
            # habitual context, else imperative যা/খা stands)
            _TUI18 = {"করো": "করিস", "বসো": "বসিস",
                      "বলো": "বলিস", "দেখো": "দেখিস",
                      "আসো": "আসিস", "পড়ো": "পড়িস",
                      "লেখো": "লিখিস", "শোনো": "শুনিস",
                      "খেলো": "খেলিস", "থাকো": "থাকিস",
                      "জানো": "জানিস", "বোঝো": "বুঝিস",
                      "শেখো": "শিখিস", "পারো": "পারিস",
                      "ঘুমাও": "ঘুমাস", "কেনো": "কিনিস",
                      "নাচো": "নাচিস", "হাঁটো": "হাঁটিস",
                      "আছো": "আছিস", "হও": "হোস"}
            _TUI19Q = {"যাও": "যাস", "খাও": "খাস",
                       "চাও": "চাস", "দাও": "দিস",
                       "নাও": "নিস", "পাও": "পাস"}
            if w in _TUI18 and _subj18 == _norm_bn("তুই"):
                _r18bn(_TUI18[w], "subject-verb")
            if w in _TUI19Q and _subj18 == _norm_bn("তুই") \
                    and _bn_sent & {_norm_bn(x) for x in (
                        "কোথায়", "কখন", "কেন", "কী", "কি",
                        "প্রতিদিন", "রোজ", "কবে", "কেমন")}:
                # এখন/আজ/কাল excluded: তুই এখন বাড়ি যাও is
                # imperative (যা), not present (যাস).
                _r18bn(_TUI19Q[w], "subject-verb")
            # আপনি/তুমি + তুই-form -> আপনি/তুমি-form
            _TUI19A = {"যাস": "যান", "খাস": "খান",
                       "করিস": "করেন", "বসিস": "বসেন",
                       "বলিস": "বলেন", "দেখিস": "দেখেন",
                       "আসিস": "আসেন", "পড়িস": "পড়েন",
                       "খেলিস": "খেলেন", "থাকিস": "থাকেন",
                       "জানিস": "জানেন", "চাস": "চান",
                       "দিস": "দেন", "নিস": "নেন",
                       "আছিস": "আছেন", "হোস": "হন"}
            _TUI19T = {"যাস": "যাও", "খাস": "খাও",
                       "করিস": "করো", "বসিস": "বসো",
                       "বলিস": "বলো", "দেখিস": "দেখো",
                       "আসিস": "আসো", "পড়িস": "পড়ো",
                       "খেলিস": "খেলো", "থাকিস": "থাকো",
                       "জানিস": "জানো", "চাস": "চাও",
                       "দিস": "দাও", "নিস": "নাও",
                       "আছিস": "আছো", "হোস": "হও"}
            if w in _TUI19A and _subj18 == _norm_bn("আপনি"):
                _r18bn(_TUI19A[w], "subject-verb")
            if w in _TUI19T and _subj18 == _norm_bn("তুমি"):
                _r18bn(_TUI19T[w], "subject-verb")
            # joined words: verb-তে + পারি/চায়, কেমন/ভালো+আছি,
            # ধন্যবাদ+তোমাকে (function-word second half)
            _JOIN2 = ("পারি", "পারে", "পারো", "পারেন", "চাই",
                      "চায়", "চাও", "চান", "আছি", "আছো",
                      "আছেন", "আছে", "তোমাকে", "আপনাকে",
                      "আমাকে", "তাকে", "হবে", "না", "নেই")
            for _suf18 in _JOIN2:
                _s18 = _norm_bn(_suf18)
                if nw.endswith(_s18) and len(nw) > len(_s18) + 2:
                    _pre18 = nw[:-len(_s18)]
                    if bn_checker is not None and (
                            _pre18 in bn_checker.words
                            or _pre18 in bn_checker.extra
                            or _pre18 in BN_COMMON) and not (
                            bn_checker._root_known(nw)
                            or nw in bn_checker.extra):
                        if _pre18.endswith(_norm_bn("বো")):
                            _pre18 = _pre18[:-1]
                        # Person-aware joined-না: সে করবনা ->
                        # করবে না, আপনি করবনা -> করবেন না.
                        if _suf18 == "না" and _pre18.endswith(
                                _norm_bn("বে")) and _subj18 in (
                                _norm_bn("তিনি"),
                                _norm_bn("আপনি"),
                                _norm_bn("আপনারা")):
                            _pre18 = _pre18 + "ন"
                        if _suf18 == "না" and _pre18.endswith("ব"):
                            if _subj18 in (
                                    _norm_bn("সে"),
                                    _norm_bn("তিনি"),
                                    _norm_bn("তারা"),
                                    _norm_bn("তুমি")):
                                _pre18 = _pre18 + _norm_bn("ে")
                            elif _subj18 in (
                                    _norm_bn("আপনি"),
                                    _norm_bn("আপনারা")):
                                _pre18 = _pre18 + _norm_bn("েন")
                        if not any(i.start == start
                                   for i in issues):
                            issues.append(_issue(
                                start, end, w, "spelling", "bn",
                                [_pre18 + " " + _s18],
                                severity="error" if _suf18 in (
                                    "না", "নেই") else "warning",
                                explanation="শব্দ দুটি আলাদা "
                                            "লিখতে হয়।"))
                        break
            # সাধু perfect generalisation: -য়াছে/-য়াছি/-য়াছেন/
            # -য়াছো/-য়াছিল -> চলিত -েছে class (warning)
            _SADHU18 = {"খাইয়া": "খেয়ে", "পাইয়া": "পেয়ে",
                        "চাইয়া": "চেয়ে", "গাইয়া": "গেয়ে"}
            for _ss18, _cs18 in (
                    ("িয়াছেন", "েছেন"), ("িয়াছিল", "েছিল"),
                    ("িয়াছে", "েছে"), ("িয়াছি", "েছি"),
                    ("িয়াছো", "েছো"),
                    ("য়াছেন", "য়েছেন"), ("য়াছিল", "য়েছিল"),
                    ("য়াছে", "য়েছে"), ("য়াছি", "য়েছি"),
                    ("য়াছো", "য়েছো")):
                if nw.endswith(_norm_bn(_ss18)):
                    _stem18 = nw[:-len(_norm_bn(_ss18))]
                    _fix18 = None
                    for _a18, _b18 in _SADHU18.items():
                        if (_stem18 + _norm_bn("য়া")) == \
                                _norm_bn(_a18):
                            _fix18 = _norm_bn(_b18) + \
                                _norm_bn(_cs18)[2:]
                            break
                    if _fix18 is None and len(_stem18) >= 2:
                        _fix18 = _stem18 + _norm_bn(_cs18)
                    if _fix18:
                        _r18bn(_fix18, "sadhu-cholito")
                        break
                    continue
            # পরতে (wear) vs পড়তে (read) by subject/object
            if nw == _norm_bn("পরতে") and _pw in {
                    _norm_bn(x) for x in (
                        "ছেলে", "মেয়ে", "সে", "আমি", "তুমি",
                        "তিনি", "তারা", "আমরা", "শিক্ষার্থী",
                        "ছাত্র", "ছাত্রী")} and _nw2 in {
                    _norm_bn(x) for x in (
                        "বসেছে", "গেছে", "চায়", "চাই", "হবে",
                        "ভালোবাসে", "ভালোবাসি", "পারে")}:
                _r18bn("পড়তে", "homophone")
            if nw == _norm_bn("বারি") and _nw2 in {
                    _norm_bn(x) for x in (
                        "ফিরব", "যাব", "আসব", "ফিরবে",
                        "যাবে", "আসবে", "ফিরছি", "যাচ্ছি")}:
                _r18bn("বাড়ি", "homophone")
            if nw.startswith(_norm_bn("পরাশোনা")):
                _r18bn("পড়াশোনা" + w[len("পরাশোনা"):],
                       "spelling")
            if nw.startswith(_norm_bn("পরালেখা")):
                _r18bn("পড়ালেখা" + w[len("পরালেখা"):],
                       "spelling")
            # semantic confusables (valid word, wrong field)
            if nw == _norm_bn("অনু") and _bn_sent & {
                    _norm_bn(x) for x in (
                        "কণা", "পরমাণু", "অণু", "বিজ্ঞান",
                        "পদার্থ")}:
                _r18bn("অণু", "confusable")
            if nw == _norm_bn("বিশ") and _bn_sent & {
                    _norm_bn(x) for x in (
                        "খেয়ে", "খেলে", "পান", "সাপ",
                        "অসুস্থ", "মারা", "ওষুধ")}:
                _r18bn("বিষ", "confusable")
            if nw == _norm_bn("ভাসা") and _bn_sent & {
                    _norm_bn(x) for x in (
                        "পরিচয়", "বাংলা", "মাতৃ", "ভাষা",
                        "শেখা", "বহন")}:
                _r18bn("ভাষা", "confusable")
            if nw == _norm_bn("বির") and _bn_sent & {
                    _norm_bn(x) for x in (
                        "সৈনিক", "যোদ্ধা", "মুক্তিযোদ্ধা",
                        "যুদ্ধ", "শহীদ")}:
                _r18bn("বীর", "confusable")
            if nw == _norm_bn("জাই") and _pw in {
                    _norm_bn(x) for x in (
                        "আমি", "আমরা")}:
                _r18bn("যাই", "spelling")

            # Round 18b: truncated common nouns (missing final
            # vowel sign) in object/locative slots. Authored
            # bulk table, slot-guarded: the typed form is a
            # real word elsewhere (জাম fruit, তাল palm, বল
            # ball), so only the guarded slot flags, warning.
            _TRUNC18 = (
                ("জাম", "জামা", ("কিনেছি", "কিনলাম", "পরেছে",
                                  "পরেছি", "নতুন"), ()),
                ("ছাত", "ছাতা", ("নিয়ে", "ধরে", "কিনেছি",
                                  "খুলে", "খুব"), ()),
                ("চশম", "চশমা", ("ছাড়া", "পরে", "কিনেছি",
                                  "নিয়ে", "খুব"), ()),
                ("তাল", "তালা", ("লাগিয়ে", "লাগাও", "খুলে",
                                  "দিয়ে", "মেরে"), ()),
                ("জুত", "জুতো", ("জোড়া", "কিনেছি", "পরে",
                                  "নিয়ে", "খুঁজছেন"), ()),
                ("পাড়", "পাড়া", ("দেখতে", "গেলাম", "নিয়ে"), ()),
                ("খাত", "খাতা", ("নিয়ে", "কিনেছি", "লিখি",
                                  "খুলে"), ()),
                ("টুপ", "টুপি", ("নিয়ে", "পরে", "কিনেছি"), ()),
                ("কল", "কলম", ("দেখতে", "নিয়ে", "কিনেছি",
                                "দাও", "খুঁজছেন"), ()),
                ("গল", "গলি", ("নিয়ে", "দিয়ে", "ঢুকে"), ()),
                ("থান", "থানা", ("গেলাম", "গেছে", "নিয়ে",
                                  "খুঁজছেন", "খুব"), ()),
                ("নদ", "নদী", ("খুঁজছেন", "ধারে", "পাড়ে",
                                "দেখতে"), ()),
                ("মঠ", "মাঠ", ("খুঁজছেন", "গেলাম", "খেলতে"), ()),
                ("খল", "খাল", ("খুঁজছেন", "ধারে", "দেখতে"), ()),
                ("পাত", "পাতা", ("খেতে", "খায়", "ঝরে",
                                  "পড়ে", "নিয়ে"), ()),
                ("শক্ত", "শক্তি", ("বাড়ে", "বাড়বে", "দরকার",
                                   "নেই", "আছে"), ()),
                ("কমল", "কমলা", ("লেবুর", "রস", "ফল",
                                  "খেলাম", "কিনেছি"), ()),
                ("জানলা", "জানালা", ("দিয়ে", "খুলে", "বন্ধ",
                                      "খোলা"), ()),
                ("আকাশ", "আকাশে", ("মেঘ", "তারা", "চাঁদ",
                                    "সূর্য", "পাখি"), ()),
                ("সংসদ", "সংসদে", ("আইন", "বিল", "সভা",
                                    "আলোচনা"), ()),
                ("আদালত", "আদালতে", ("মামলা", "বিচার",
                                      "শুনানি"), ()),
                ("বসন্ত", "বসন্তে", ("ফুল", "কোকিল", "হাওয়া"), ()),
                ("প্রয়", "প্রিয়", ("ফল", "বই", "গান", "বিষয়",
                                   "বন্ধু", "খাবার", "রং",
                                   "জায়গা", "মানুষ"), ()),
                ("জেল", "জেলে", ("নদীতে", "মাছ", "নৌকায়"), ()),
                ("জেল", "জেলা", ("নিয়ে", "শহর", "প্রশাসন"), ()),
                ("বল", "বিল", ("খুঁজছেন", "ধারে", "মাছ"), ()),
                ("ঘড়", "ঘড়ি", ("খুঁজছেন", "নিয়ে", "কিনেছি",
                                 "দেখে"), ()),
                ("ঘোড়", "ঘোড়া", ("দ্রুত", "দৌড়াতে", "নিয়ে"), ()),
                ("স্কল", "স্কুল", ("নিয়ে", "গেলাম", "দেখতে",
                                  "পড়ি"), ()),
            )
            for _tw18, _fx18, _nx18, _pv18 in _TRUNC18:
                if nw == _norm_bn(_tw18) and (
                        not _nx18 or _nw2 in {
                            _norm_bn(x) for x in _nx18}):
                    _r18bn(_fx18, "spelling")
                    break
            # --- Round 19 bn rules ---
            # Truncated plural রা in subject slot with plural
            # marker (ছাত্রর মাঠে খেলছে সবাই, শিক্ষকর সভায়
            # বসেছেন, দর্শকর হাততালি দিল সবাই): typed র-final
            # noun, repair appends া. Genitive ছাত্রর বই has
            # no plural marker and is never flagged.
            if nw.endswith("র") and len(nw) >= 3 \
                    and nw not in {_norm_bn(x) for x in (
                        "তার", "আমার", "তোমার", "আপনার",
                        "তাদের", "আমাদের", "তাঁর", "তোর",
                        "তোমাদের", "আপনাদের", "যার", "কার",
                        "এর", "ওর")} \
                    and bn_checker is not None \
                    and bn_checker.known(nw + "া") \
                    and nw[:-1] in bn_checker.words \
                    and idx <= 1 and _bn_sent & {
                        _norm_bn(x) for x in (
                            "সবাই", "বসেছেন", "এসেছেন",
                            "গেছেন", "খেলছেন", "করছেন",
                            "দিলেন", "বললেন", "তারা",
                            "সকলে", "একসঙ্গে")}:
                _r18bn(w + "া", "spelling")
            # Truncated classifier ট (আমট পাকা ছিল): stem is a
            # known noun, typed form unattested, stem+টি real.
            if nw.endswith("ট") and len(nw) >= 3 \
                    and bn_checker is not None \
                    and nw not in bn_checker.extra \
                    and nw not in BN_COMMON \
                    and bn_checker.freq_rank.get(nw, 99999) \
                    >= 25000 \
                    and bn_checker.known(nw + _norm_bn("ি")):
                _stem19 = nw[:-1]
                if bn_checker.freq_rank.get(
                        _stem19 + "া", 99999) < 20000 \
                        and bn_checker.freq_rank.get(
                            _stem19, 99999) > bn_checker \
                        .freq_rank.get(_stem19 + "া", 99999):
                    _r18bn(_stem19 + "াটি", "spelling")
                elif _stem19.endswith("ি") and (
                        _stem19[:-1] + "ী" in bn_checker.words
                        or _stem19[:-1] + "ী"
                        in bn_checker.extra):
                    _r18bn(_stem19[:-1] + "ীটি", "spelling")
                elif nw[:-1] in bn_checker.words \
                        and bn_checker.freq_rank.get(
                            nw[:-1], 99999) < 10000:
                    _r18bn(w + "ি", "spelling")
            # বেঁধে (tie) vs বেধে (pierce): tie-object in
            # sentence decides; কাঁটা বেধেছে পায়ে never flags.
            _BEDH19 = {"বেধে": "বেঁধে", "বেধেছে": "বেঁধেছে",
                       "বেধেছেন": "বেঁধেছেন",
                       "বেধেছি": "বেঁধেছি",
                       "বেধেছো": "বেঁধেছো",
                       "বেধে।": "বেঁধে"}
            if w in _BEDH19 and _bn_sent & {
                    _norm_bn(x) for x in (
                        "বাসা", "দড়ি", "নৌকা", "গরু",
                        "ছাগল", "চুল", "গাঁট", "বোঝা",
                        "খুঁটি", "বেড়া", "পুঁটলি")}:
                _r18bn(_BEDH19[w], "spelling")
            # পড়া (read/fall) vs পরা (wear): object field.
            _POR19 = {"পড়ে": "পরে", "পড়ি": "পরি",
                      "পড়ো": "পরো", "পড়েন": "পরেন",
                      "পড়ছি": "পরছি", "পড়েছে": "পরেছে"}
            _POR19B = {"পরে": "পড়ে", "পরি": "পড়ি",
                       "পরো": "পড়ো", "পরেন": "পড়েন",
                       "পরছি": "পড়ছি", "পরেছে": "পড়েছে"}
            if w in _POR19 and _bn_sent & {
                    _norm_bn(x) for x in (
                        "জামা", "শাড়ি", "পাঞ্জাবি", "টুপি",
                        "চশমা", "জুতা", "জুতো", "পোশাক",
                        "কাপড়", "ঘড়ি", "আংটি", "হার")}:
                _r18bn(_POR19[w], "confusable")
            if w in _POR19B and _bn_sent & {
                    _norm_bn(x) for x in (
                        "বই", "পত্রিকা", "গল্প", "উপন্যাস",
                        "কবিতা", "চিঠি", "কাগজ", "প্রবন্ধ",
                        "নাটক", "পাঠ")}:
                _r18bn(_POR19B[w], "confusable")
            # সাধু infinitive stem+ত before motion/modal verb:
            # খেলত গেলাম -> খেলতে, গাইত পারে -> গাইতে.
            if nw.endswith("ত") and len(nw) >= 4 and not \
                    nw.endswith(tuple(_norm_bn(x) for x in (
                        "স্ত", "িত", "ীত"))) and _nw2 in {
                    _norm_bn(x) for x in (
                        "গেলাম", "গেল", "গেছে", "পারে", "পারি",
                        "পারো", "চাই", "চায়", "ভালোবাসি",
                        "ভালোবাসে", "হবে", "যাব", "যাবে",
                        "এসেছি", "বসেছে")} and bn_checker \
                    is not None and bn_checker.known(
                        nw + _norm_bn("ে")):
                _r18bn(w + "ে", "sadhu-cholito")
            # --- Round 20 bn: ditransitive recipient -কে ---
            # আমি চিঠিটি মা পাঠালাম / শিক্ষক ছাত্র বইটি দিলেন:
            # recipient noun without কে next to a ditransitive
            # verb (দেওয়া/পাঠানো/জানানো/বলা/শেখানো/দেখানো/
            # খাওয়ানো/পড়ানো), with subject + object present.
            # বইটি মা দিলেন (মা = subject, no earlier subject)
            # never flags; কে/দের-marked recipients never flag.
            _DITR20 = tuple(_norm_bn(x) for x in (
                "দিল", "দিয়", "দেব", "দিব", "দেন", "দাও",
                "পাঠা", "জানাল", "জানাব", "জানান", "বলল",
                "বলব", "বলেন", "শেখাল", "শেখাব", "শেখান",
                "দেখাল", "দেখাব", "দেখান", "খাওয়াল",
                "খাওয়াব", "খাওয়ান", "পড়াল", "পড়াব",
                "পড়ান", "শোনাল", "শোনাব", "বোঝাল",
                "বোঝাব", "পাঠিয়", "জানিয়", "শিখিয়",
                "দেখিয়", "খাইয়", "পড়িয়", "শুনিয়",
                "বুঝিয়", "বলেছ"))
            _bn_toks20 = [(t[0], _norm_bn(t[0]))
                          for t in tokens if t[3] == "bn"]
            _pos20 = next((i for i, t in enumerate(tokens)
                           if t[1] == start), None)
            _bpos20 = sum(1 for t in tokens[:_pos20]
                          if t[3] == "bn") if _pos20 is not None \
                else -1
            _SUBJ20 = {_norm_bn(x) for x in (
                "আমি", "আমরা", "তুমি", "তোমরা", "আপনি",
                "আপনারা", "সে", "তারা", "তিনি", "তুই")}
            _TIME20 = {_norm_bn(x) for x in (
                "কাল", "আজ", "এখন", "সকালে", "বিকেলে",
                "রাতে", "আগামীকাল", "গতকাল", "তখন",
                "সন্ধ্যায়", "দুপুরে", "প্রতিদিন", "রোজ")}
            if bn_checker is not None and _bpos20 >= 1 and \
                    nw not in _SUBJ20 and nw not in _TIME20 \
                    and nw not in {_norm_bn(x) for x in (
                        "আর", "এবং", "ও", "কিন্তু", "তাই",
                        "তারপর", "দিয়ে", "জন্য", "থেকে",
                        "সঙ্গে", "সাথে", "প্রতি", "মধ্যে",
                        "করে", "হয়ে", "বলে", "নিয়ে",
                        "কি", "কী", "কে", "কাকে", "কোন",
                        "কীসের", "এটা", "ওটা", "সেটা",
                        "এখানে", "ওখানে", "সেখানে",
                        "কোথায়", "কখন", "কেন", "কীভাবে")} \
                    and not nw.endswith(tuple(
                        _norm_bn(x) for x in (
                            "কে", "দের", "এর", "ের", "তে",
                            "য়", "গুলো", "গুলি", "টি", "টা",
                            "খানা", "খানি", "রা", "ে"))) \
                    and (nw in bn_checker.words
                         or nw in bn_checker.extra
                         or nw in BN_COMMON):
                _prev20 = _bn_toks20[_bpos20 - 1][1]
                _next20 = (_bn_toks20[_bpos20 + 1][1]
                           if _bpos20 + 1 < len(_bn_toks20)
                           else "")
                _next2_20 = (_bn_toks20[_bpos20 + 2][1]
                             if _bpos20 + 2 < len(_bn_toks20)
                             else "")
                _earlier20 = [t[1] for t in
                              _bn_toks20[:_bpos20]]
                _ANIM20 = {_norm_bn(x) for x in (
                    "মা", "বাবা", "ভাই", "বোন", "বন্ধু",
                    "ছাত্র", "ছাত্রী", "শিক্ষক", "শিশু",
                    "ছেলে", "মেয়ে", "লোক", "মানুষ",
                    "ডাক্তার", "রোগী", "কৃষক", "শ্রমিক",
                    "কর্মচারী", "স্যার", "ম্যাডাম", "দাদা",
                    "দাদি", "নানা", "নানি", "চাচা", "চাচি",
                    "মামা", "মামি", "খালা", "ফুফু", "স্বামী",
                    "স্ত্রী", "পুত্র", "কন্যা", "শিক্ষার্থী",
                    "অতিথি", "যাত্রী", "কর্মী", "সদস্য",
                    "খেলোয়াড়", "গায়ক", "লেখক", "কবি",
                    "নারী", "পুরুষ", "মহিলা", "বৃদ্ধ",
                    "শিশুটি", "ছেলেটি", "মেয়েটি")}
                _marked20 = tuple(_norm_bn(x) for x in (
                    "টি", "টা", "খানা", "খানি", "গুলো",
                    "গুলি"))
                # Pattern A: subj ... object recipient verb.
                # Object must be definite-marked (চিঠিটি মা)
                # or recipient animate (উত্তর বন্ধু দিলাম);
                # উত্তর দিলাম alone is object+verb, safe.
                _pat_a20 = _next20.startswith(_DITR20) and \
                    _next20 not in {_norm_bn(x) for x in (
                        "দিয়ে", "দিয়া")} and \
                    _prev20 not in _SUBJ20 and \
                    _prev20 not in _TIME20 and \
                    (_prev20.endswith(_marked20)
                     or nw in _ANIM20) and any(
                        t in _SUBJ20 for t in _earlier20[:-1])
                # Pattern B: subject recipient object verb
                _pat_b20 = _next2_20.startswith(_DITR20) \
                    and _next2_20 not in {_norm_bn(x) for x in (
                        "দিয়ে", "দিয়া")} \
                    and not (nw in {_norm_bn(x) for x in (
                        "শিক্ষক", "বাবা", "মা", "ডাক্তার",
                        "অধ্যাপক", "স্যার", "মন্ত্রী", "দাদা",
                        "নানা", "চাচা", "মামা", "অধ্যক্ষ")}
                        and _prev20 not in _SUBJ20) \
                    and _next20 not in _SUBJ20 \
                    and _next20 not in _TIME20 \
                    and not _next20.startswith(_DITR20) \
                    and (_next20.endswith(_marked20)
                         or nw in _ANIM20) and not \
                    _prev20.endswith(tuple(
                        _norm_bn(x) for x in (
                            "জন", "টি", "টা", "খানা"))) \
                    and (_prev20 in _SUBJ20 or _bpos20 == 1)
                if _pat_a20 or _pat_b20:
                    _r18bn(w + "কে", "grammar")
            # Honorific subject + non-honorific past verb:
            # প্রধান শিক্ষক বক্তব্য দিল -> দিলেন (warning).
            _HON20 = {_norm_bn(x) for x in (
                "শিক্ষক", "বাবা", "মা", "ডাক্তার", "অধ্যাপক",
                "স্যার", "মন্ত্রী", "প্রধানমন্ত্রী",
                "রাষ্ট্রপতি", "বিচারক", "ইমাম", "দাদা",
                "নানা", "চাচা", "মামা", "চেয়ারম্যান",
                "পরিচালক", "অধ্যক্ষ", "প্রধান")}
            _HONV20 = {_norm_bn(x) for x in (
                "দিল", "গেল", "এল", "বলল", "করল", "দেখল",
                "শুনল", "পড়ল", "লিখল", "বসল", "উঠল",
                "নামল", "চলল", "কিনল", "আনল", "নিল",
                "পেল", "ধরল", "রাখল", "পাঠাল", "জানাল",
                "খেলল", "দৌড়াল", "হাঁটল", "ছাড়ল")}
            if nw in _HONV20 and _bn_sent & _HON20 and not (
                    _bn_sent & {_norm_bn(x) for x in (
                        "সে", "তারা", "ছাত্র", "ছেলে",
                        "মেয়ে", "বন্ধু", "ভাই", "বোন",
                        # 2026-12-23e: honorific noun in a
                        # later clause (ছেলেরা বলল যে স্যার
                        # আসবেন) is not this verb's subject.
                        "যে")}) and not any(
                        t.endswith(_norm_bn("রা"))
                        and t[:-2] not in _HON20
                        for t in _bn_sent):
                _r18bn(w + "েন", "subject-verb")

            # --- Round 21 bn: case omission in fresh frames ---
            # Locative/instrumental -এ/-য়/-তে dropped before
            # আছে/থাকে (বইটা টেবিল আছে), vehicle + motion
            # (সে বাস আসলো), instrument + verb (কলম লিখি).
            # Bare place + motion (আমি স্কুল যাব, সে ঢাকা যাবে)
            # is normal colloquial and never flags. Warning.
            _LOC21 = {_norm_bn(x) for x in (
                "টেবিল", "চেয়ার", "গ্লাস", "বাটি", "প্লেট",
                "ড্রয়ার", "আলমারি", "বাক্স", "ব্যাগ", "পকেট",
                "ঘর", "বাড়ি", "স্কুল", "কলেজ", "অফিস",
                "বাজার", "গ্রাম", "শহর", "ঢাকা", "খুলনা",
                "রাজশাহী", "বরিশাল", "সিলেট", "চট্টগ্রাম",
                "রংপুর", "ময়মনসিংহ", "কুমিল্লা", "নারায়ণগঞ্জ",
                "গাজীপুর", "বাস", "ট্রেন", "রিকশা", "গাড়ি",
                "নৌকা", "লঞ্চ", "বিমান", "সাইকেল",
                "মোটরসাইকেল", "কলম", "পেনসিল", "হাত", "মাঠ",
                "রাস্তা", "দোকান", "হাসপাতাল", "মসজিদ",
                "মন্দির", "ছাদ", "বারান্দা", "রান্নাঘর",
                "বাথরুম", "বিছানা", "সোফা", "তাক", "দেয়াল",
                "পুকুর", "নদী", "সাগর", "পাহাড়", "বন",
                "জমি", "ক্ষেত", "কারখানা", "গুদাম",
                "লাইব্রেরি", "ক্লাস", "খাতা", "বই", "কাগজ",
                "মোবাইল", "কম্পিউটার", "ফোন", "টিভি",
                "ফ্রিজ", "চুলা", "কাপ", "বোতল", "জগ",
                "থালা", "হাঁড়ি", "কড়াই", "ঝুড়ি", "স্যুটকেস",
                "মানিব্যাগ", "ছাতা", "জুতা", "শার্ট", "প্যান্ট")}
            _VEH21 = {_norm_bn(x) for x in (
                "বাস", "ট্রেন", "রিকশা", "গাড়ি", "নৌকা",
                "লঞ্চ", "বিমান", "সাইকেল", "মোটরসাইকেল")}
            _INST21 = {_norm_bn(x) for x in (
                "কলম", "পেনসিল", "হাত", "চামচ", "কাঁটা",
                "ছুরি", "কাঁচি")}
            def _loc21_form(noun):
                if noun.endswith("া"):
                    return noun + "য়"
                if noun.endswith(("ি", "ী", "ু", "ূ", "ো")):
                    return noun + "তে"
                return noun + "ে"
            if nw in _LOC21 and prev is not None and \
                    bn_checker is not None:
                _exist21 = _nw2 in {_norm_bn(x) for x in (
                    "আছে", "ছিল", "থাকে", "থাকেন", "থাকি",
                    "থাকো", "থাকবে", "থাকবেন", "নেই",
                    "রয়েছে", "রয়েছেন")}
                _veh21 = nw in _VEH21 and _nw2 in {
                    _norm_bn(x) for x in (
                        "আসলো", "এলো", "এলাম", "এলেন", "গেলাম",
                        "গেল", "গেলেন", "যাব", "যাবে", "যাবেন",
                        "আসব", "আসবে", "ফিরলাম", "ফিরল",
                        "উঠলাম", "উঠল", "নামলাম", "নামল",
                        "চড়লাম", "চড়ল", "এসেছি", "গিয়েছি",
                        "যাচ্ছি", "যাচ্ছে", "আসছি", "আসছে")}
                _inst21 = nw in _INST21 and _nw2 in {
                    _norm_bn(x) for x in (
                        "লিখি", "লেখে", "লিখলাম", "লিখল",
                        "লিখছি", "লিখছে", "খাই", "খায়",
                        "খেলাম", "খেল", "ধরলাম", "ধরল",
                        "কাটলাম", "কাটল", "আঁকি", "আঁকে")}
                # Subject/object must precede (বইটা টেবিল আছে,
                # পানি গ্লাস আছে); sentence-initial noun +
                # আছে is a subject (টেবিল আছে = there is a
                # table), never flag. কলম লিখি needs আমি/সে.
                _motion22 = nw in {_norm_bn(x) for x in (
                    "হাসপাতাল", "বিশ্ববিদ্যালয়",
                    "মহাবিদ্যালয়", "আদালত")} and _nw2 in {
                    _norm_bn(x) for x in (
                        "যাব", "যাবে", "যাবেন", "যাই", "যায়",
                        "যাচ্ছি", "যাচ্ছে", "গেলাম", "গেল",
                        "গেলেন", "আসব", "আসবে", "আসছি",
                        "এলাম", "এলো", "ফিরলাম", "ফিরল")}
                if (_exist21 or _veh21 or _inst21
                        or _motion22) and \
                        _pw not in {_norm_bn(x) for x in (
                            "অনেক", "কয়েক", "সব", "প্রতি",
                            "একটা", "একটি", "দুইটা", "দুটি",
                            "তিনটা", "কোনো", "কিছু", "বড়",
                            "ছোট", "ভালো", "নতুন", "পুরনো",
                            "পুরানো", "সুন্দর", "এক", "দুই",
                            "তিন", "চার", "পাঁচ", "ছয়",
                            "সাত", "আট", "নয়", "দশ",
                            "এই", "ওই", "সেই", "আমার",
                            "তোমার", "তার", "আমাদের",
                            # Round 22: দক্ষিণ দিকে নদী আছে —
                            # postposition phrase before the
                            # noun makes it the subject.
                            "দিকে", "কাছে", "পাশে", "সামনে",
                            "পেছনে", "পিছনে", "ভিতরে",
                            "ভেতরে", "বাইরে", "উপর", "ওপর",
                            "নিচে", "মধ্যে", "মাঝে", "এখানে",
                            "ওখানে", "সেখানে", "ধারে",
                            # New clause after conjunction:
                            # কিন্তু বই নেই = existential.
                            "কিন্তু", "তবে", "অথচ", "এবং",
                            "আর", "ও", "যে",
                            "কিনারে")} and not (
                        _inst21 and _pw not in {
                            _norm_bn(x) for x in (
                                "আমি", "আমরা", "তুমি", "সে",
                                "তারা", "তিনি", "আপনি", "তুই")}):
                    _fix21 = _loc21_form(nw)
                    if bn_checker.known(_fix21):
                        _r18bn(_fix21, "grammar")
            # Possessive before postposition: রহিম কাছে ->
            # রহিমের কাছে, মা সাথে -> মায়ের সাথে, তুমি জন্য
            # -> তোমার জন্য. থেকে/দিয়ে take the bare form
            # (বাড়ি থেকে, কলম দিয়ে) and never flag.
            _POST21 = {_norm_bn(x) for x in (
                "কাছে", "সাথে", "সঙ্গে", "জন্য", "মতো",
                "দিকে", "উপর", "ওপর", "উপরে", "ওপরে",
                "নিচে", "ভিতরে",
                "ভেতরে", "বাইরে", "প্রতি", "পাশে",
                "সামনে", "পেছনে", "পিছনে", "মধ্যে", "মাঝে",
                "ধারে", "কিনারে", "আগে", "পরে")}
            _PRON21 = {"আমি": "আমার", "তুমি": "তোমার",
                       "সে": "তার", "তারা": "তাদের",
                       "আমরা": "আমাদের", "আপনি": "আপনার",
                       "তিনি": "তাঁর", "তুই": "তোর",
                       "তোমরা": "তোমাদের", "আপনারা": "আপনাদের"}
            if _nw2 in _POST21 and (prev is not None
                                    or w in _PRON21
                                    or _nw2 in {
                                        _norm_bn(x) for x in (
                                            "ভিতরে", "ভেতরে",
                                            "উপরে", "ওপরে",
                                            "উপর", "ওপর",
                                            "নিচে", "দিকে",
                                            "কাছে", "মধ্যে",
                                            "মাঝে", "পাশে",
                                            "সামনে", "পেছনে",
                                            "পিছনে", "বাইরে",
                                            "ধারে", "কিনারে")}):
                if w in _PRON21 and _nw2 not in {
                        _norm_bn(x) for x in ("আগে", "পরে")} \
                        and not (_nw2 in {_norm_bn(x) for x in (
                            "সঙ্গে", "সাথে")} and idx + 2
                            < len(tokens) and _norm_bn(
                                tokens[idx + 2][0]) == _nw2) \
                        and not (idx + 2 < len(tokens)
                                 and _norm_bn(
                                     tokens[idx + 2][0])
                                 == _norm_bn("থেকে")):
                    # সঙ্গে সঙ্গে / সাথে সাথে = immediately,
                    # not possessive postposition.
                    _r18bn(_PRON21[w], "grammar")
                elif nw not in {_norm_bn(x) for x in (
                        "আমি", "তুমি", "সে", "তারা", "আমরা",
                        "আপনি", "তিনি", "তুই", "তোমরা",
                        "আপনারা", "আজ", "কাল", "এখন", "তখন",
                        "সকাল", "বিকাল", "রাত", "দুপুর",
                        "সন্ধ্যা", "কী", "কি", "কে", "কোন",
                        "এটা", "ওটা", "সেটা", "এই", "ওই",
                        "সেই", "খাওয়া", "যাওয়া", "আসা",
                        "করা", "হওয়া", "দেখা", "শোনা",
                        "আমার", "তোমার", "তার", "তাদের",
                        "আমাদের", "আপনার", "তাঁর", "তোর",
                        "তোমাদের", "আপনাদের", "ওর", "এর",
                        "পূর্ব", "পশ্চিম", "উত্তর", "দক্ষিণ",
                        "ডান", "বাম", "ঈশান", "নৈঋত",
                        "অগ্নি", "বায়ু", "কাছে", "সাথে",
                        "সঙ্গে", "জন্য", "মতো", "দিকে",
                        "উপর", "ওপর", "উপরে", "ওপরে",
                        "নিচে", "ভিতরে",
                        "ভেতরে", "বাইরে", "ছাড়া", "প্রতি",
                        "পাশে", "সামনে", "পেছনে", "পিছনে",
                        "মধ্যে", "মাঝে", "ধারে", "কিনারে",
                        "আগে", "পরে", "ধীরে", "আস্তে",
                        "সঙ্গে সঙ্গে")} \
                        and not nw.endswith(tuple(
                            _norm_bn(x) for x in (
                                "ের", "এর", "ার", "ির", "ীর",
                                "ুর", "ূর", "োর", "য়ের",
                                "দের", "কে", "তে",
                                "য়", "গুলো", "গুলি", "টি",
                                "টা", "রা", "লাম", "লেন",
                                "ছে", "ছি", "ছেন", "বে",
                                "বো", "বেন", "য়ে", "তে"))) \
                        and len(nw) >= 2:
                    _kin21 = {"মা": "মায়ের", "ভাই": "ভাইয়ের",
                              "বোন": "বোনের", "মেয়ে": "মেয়ের",
                              "ছেলে": "ছেলের"}
                    if w in _kin21:
                        _r18bn(_kin21[w], "grammar")
                    elif _nw2 in {_norm_bn(x) for x in (
                            "মধ্যে", "মাঝে")} and nw in {
                            _norm_bn(x) for x in (
                                "ছাত্র", "ছাত্রী", "শিক্ষক",
                                "শিক্ষার্থী", "মানুষ", "লোক",
                                "বন্ধু", "ছেলে", "মেয়ে",
                                "কর্মী", "সদস্য", "খেলোয়াড়",
                                "দর্শক", "শ্রোতা", "পাঠক",
                                "লেখক", "গায়ক", "নেতা",
                                "কৃষক", "শ্রমিক", "ব্যবসায়ী")}:
                        _r18bn(nw + _norm_bn("দের"), "grammar")
                    elif bn_checker is not None and (
                            nw in bn_checker.words
                            or nw in bn_checker.extra
                            or nw in BN_COMMON
                            or _nw2 in {_norm_bn(x) for x in (
                                "কাছে", "সাথে", "সঙ্গে",
                                "জন্য", "মতো")}):
                        if nw.endswith("া"):
                            _gen21 = nw + "র"
                        elif nw.endswith(("ি", "ী", "ু", "ূ")):
                            _gen21 = nw + "র"
                        elif nw.endswith("ো"):
                            _gen21 = nw + "র"
                        else:
                            _gen21 = nw + "ের"
                        _r18bn(_gen21, "grammar")
            # Demonstrative + pronoun + noun: এটা আমি বই
            if w in _PRON21 and _pw in {_norm_bn(x) for x in (
                    "এটা", "ওটা", "সেটা", "এই", "ওই", "সেই")} \
                    and _nw2 and bn_checker is not None \
                    and bn_checker.known(_nw2):
                _r18bn(_PRON21[w], "grammar")
            # Joined time words: আগামী কাল -> আগামীকাল,
            # সব সময় -> সবসময়, গত কাল, প্রতি দিন.
            _JOIN21 = {("আগামী", "কাল"): "আগামীকাল",
                       ("গত", "কাল"): "গতকাল",
                       ("সব", "সময়"): "সবসময়",
                       ("সব", "কিছু"): "সবকিছু",
                       ("প্রতি", "দিন"): "প্রতিদিন",
                       ("প্রতি", "বছর"): "প্রতিবছর",
                       ("কোনো", "দিন"): "কোনোদিন"}
            if nxt is not None and nxt[3] == "bn" and \
                    (w, nxt[0]) in _JOIN21:
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]],
                    "spelling", "bn", [_JOIN21[(w, nxt[0])]],
                    severity="warning",
                    explanation="শব্দটা একসঙ্গে লিখতে হয়।"))
            # পাশ (side) in exam slot -> পাস (pass)
            if nw == _norm_bn("পাশ") and _bn_sent & {
                    _norm_bn(x) for x in (
                        "পরীক্ষা", "পরীক্ষায়", "বিশ্ববিদ্যালয়",
                        "স্কুল", "কলেজ", "করেছি", "করেছে",
                        "করল", "হয়েছে", "ফেল", "পড়াশোনা",
                        "ছাত্র", "ছাত্রী", "রেজাল্ট")}:
                _r18bn("পাস", "homophone")
            # কেনো = why (not কেনা buy) after 3rd/1st person
            # subject or sentence-initially before a verb.
            if nw == _norm_bn("কেনো") and _pw not in {
                    _norm_bn(x) for x in (
                        "কী", "কি", "তুমি", "তোমরা", "তুই")}:
                _r18bn("কেন", "variant")
            # Split verb: গিয়ে ছিল -> গিয়েছিল
            if nw in BN_SPLIT_VERB_HEADS and nxt is not None \
                    and nxt[3] == "bn" and _norm_bn(nxt[0]) in (
                        "ছিল", "ছিলাম", "ছিলেন", "ছিলে"):
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "spelling",
                    "bn", [nw + _norm_bn(nxt[0])],
                    explanation="ক্রিয়াপদটা একসঙ্গে লিখতে হয়।"))
            # Join: classifier separated (এক টি -> একটি)
            if nxt is not None and nxt[3] == "bn" and \
                    _norm_bn(nxt[0]) in ("টি", "টা", "খানা", "খানি") \
                    and bn_checker is not None and \
                    bn_checker.known(nw + _norm_bn(nxt[0])):
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "spelling",
                    "bn", [nw + _norm_bn(nxt[0])],
                    severity="warning",
                    explanation="নির্দেশকটা শব্দের সঙ্গে জুড়ে "
                                "লিখতে হয়।"))
            # Person-verb agreement: আমি যাবে / তুমি যাব / আপনি যাবে
            # Only a pronoun within 2 tokens counts as this
            # verb's subject (আমি জানি, কাজটা হবে is correct —
            # হবে belongs to কাজটা, not আমি).
            # Round 4: subject can sit up to 4 tokens back
            # (আপনি কাল কাজটা যাবে), but another verb between
            # pronoun and this verb blocks it (আমি জানি, কাজটা
            # হবে — হবে belongs to কাজটা, not আমি).
            pron = None
            for t in reversed(tokens[max(0, idx - 6):idx]):
                if t[3] != "bn" or re.search(r"[।.!?,;]",
                                             text[t[2]:start]):
                    break
                tw = _norm_bn(t[0])
                if tw == _norm_bn("সে"):
                    _ti2 = tokens.index(t)
                    if any(_norm_bn(x[0]) in BN_PERSON_VERB
                           for x in tokens[:_ti2]) and \
                            _ti2 + 1 < idx and _norm_bn(
                            tokens[_ti2 + 1][0]) in {
                            _norm_bn(x) for x in (
                                "কথা", "বই", "দিন", "সময়",
                                "জায়গা", "লোক", "মানুষ",
                                "ঘটনা", "বিষয়", "কারণ",
                                "রাত", "সকাল", "বছর",
                                "গ্রাম", "শহর", "বাড়ি",
                                "কাজ", "খবর", "নাম")}:
                        continue
                if tw in BN_PERSON_VERB:
                    if tw in (_norm_bn("ও"), _norm_bn("এ")):
                        # ও is also 'and' (রসুন ও পেঁয়াজ
                        # কিনলাম) and এ a demonstrative
                        # (এ মাসে যাব, এ বইটা পড়ি): only a
                        # sentence-initial ও/এ with no
                        # classifier object before the verb
                        # is a pronoun subject (round 12).
                        _ti = tokens.index(t)
                        _between = [_norm_bn(x[0]) for x in
                                    tokens[_ti + 1:idx]]
                        if _ti != 0 or any(
                                x.endswith(tuple(
                                    _norm_bn(y) for y in (
                                        "টা", "টি", "খানা")))
                                for x in _between) or (
                                tw == _norm_bn("এ") and
                                _between and _between[0]
                                .endswith(tuple(
                                    _norm_bn(y) for y in (
                                        "তে", "য়ে", "ে", "য়")))):
                            continue
                    pron = t
                    break
                if tw in BN_PAST_VERBS or tw in BN_FUTURE_VERBS \
                        or tw in _BN_VERB_FORM_SET:
                    break
            _pore_fix = False
            _prev_stem = _norm_bn(prev[0]) if prev else ""
            for _clf in ("টা", "টি", "খানা", "খানি"):
                _clf = _norm_bn(_clf)
                if _prev_stem.endswith(_clf) and \
                        len(_prev_stem) > len(_clf) + 1:
                    _prev_stem = _prev_stem[:-len(_clf)]
                    break
            if nw == _norm_bn("পরে") and prev is not None and (
                    _prev_stem in {_norm_bn(x) for x in (
                        "নামাজ", "বই", "কোরআন", "পত্রিকা", "খবর",
                        "গল্প", "কবিতা", "চিঠি", "উপন্যাস",
                        "প্রবন্ধ", "নাটক", "পাঠ")}
                    # মাটিতে/নিচে পরে গেল = fell (পড়ে), not later
                    or (nxt is not None and _norm_bn(nxt[0]) in
                        {_norm_bn(x) for x in (
                            "গেল", "গেছে", "পড়ল", "গেলেন")}
                        and (_prev_stem in {_norm_bn(x) for x in (
                                "মাটিতে", "নিচে", "রাস্তায়",
                                "মেঝেতে", "পানিতে")}
                             or (_prev_stem == _norm_bn("থেকে")
                                 and idx >= 2 and _norm_bn(
                                     tokens[idx - 2][0]) in
                                 {_norm_bn(x) for x in (
                                     "সিঁড়ি", "ছাদ", "গাছ",
                                     "পাহাড়", "উপর", "খাট",
                                     "চেয়ার")})))):
                issues.append(_issue(
                    start, end, w, "homophone", "bn",
                    [_norm_bn("পড়ে")], severity="warning",
                    explanation="পড়া অর্থে ‘পড়ে’ হয়, পরে মানে "
                                "পরে/পশ্চাতে।"))
                _pore_fix = True
            if nw == _norm_bn("পড়ে") and nxt is not None and \
                    _norm_bn(nxt[0]) in BN_FUTURE_VERBS and \
                    _prev_stem not in {_norm_bn(x) for x in (
                        "নামাজ", "বই", "কোরআন", "পত্রিকা",
                        "খবর", "গল্প", "কবিতা", "চিঠি",
                        "উপন্যাস", "প্রবন্ধ", "নাটক", "পাঠ")}:
                # আমি পড়ে যাব = পরে যাব (later), not reading.
                issues.append(_issue(
                    start, end, w, "homophone", "bn",
                    [_norm_bn("পরে")], severity="warning",
                    explanation="‘পরে’ মানে পরবর্তীতে; ‘পড়ে’ মানে "
                                "পড়াশোনা করে।"))
                _pore_fix = True
            if pron is not None:
                fix = BN_PERSON_VERB.get(_norm_bn(pron[0]), {}).get(nw)
                # Compound subject আমি ও সে যাই / তুমি ও সে
                # যাও: either person form is acceptable.
                _pre_lows = [_norm_bn(t[0])
                             for t in tokens[max(0, idx - 6):idx]]
                if any(a in {_norm_bn(x) for x in (
                        "আমি", "আমরা", "তুমি", "আপনি")}
                       and b in {_norm_bn(x) for x in ("ও", "এবং")}
                       for a, b in zip(_pre_lows, _pre_lows[1:])):
                    fix = None
                # করে/হয়ে/বলে-type forms are usually conjunctive
                # participles (অনুগ্রহ করে, কাজ করে): only flag
                # when the pronoun is immediately before the verb.
                if _pore_fix:
                    fix = None
                if nw == _norm_bn("কেনো") and any(
                        i.start == start and i.kind == "variant"
                        for i in issues):
                    fix = None
                if fix and nw in {_norm_bn(x) for x in (
                        "কিনে",
                        "করে", "হয়", "বলে", "দেখে", "শুনে",
                        "পড়ে", "লেখে", "খেলে", "থাকে", "জানে",
                        "বোঝে", "শেখে", "পারে", "বসে", "চলে",
                        "নামে", "ধরে", "মানে", "ভাবে")} and not (
                        # Finite slot: verb ends the sentence
                        # (আমি বাজারে চলে।) or pronoun is
                        # immediately before and no verb follows
                        # (আমি করে খাই is conjunctive, blocked).
                        (nxt is None and not (
                            # দয়া করে / অনুগ্রহ করে fixed phrase
                            (nw == _norm_bn("করে") or
                             nw == _norm_bn("ধরে")) and prev
                            is not None and _norm_bn(prev[0])
                            in {_norm_bn(x) for x in (
                                "দয়া", "অনুগ্রহ", "কৃপা",
                                "মেহেরবানি", "দিন", "বছর",
                                "মাস", "সময়", "ক্ষণ",
                                "সপ্তাহ")}))
                        or (prev is not None
                            and _norm_bn(prev[0])
                            in BN_PERSON_VERB
                            and not any(
                                _norm_bn(t[0]) in
                                BN_FUTURE_VERBS
                                or _norm_bn(t[0]) in
                                BN_PAST_VERBS
                                or _norm_bn(t[0]).endswith(
                                    tuple(_norm_bn(x)
                                          for x in (
                                              "ছি", "ছে",
                                              "ছেন", "ছো",
                                              "লাম", "লেন")))
                                or _norm_bn(t[0]) in {
                                    _norm_bn(x) for x in (
                                        "খাই", "খায়", "যাই",
                                        "যায়", "আছি",
                                        "আছে", "আছেন",
                                        "করি", "করে",
                                        "হয়", "দিই",
                                        "নিই", "পাই")}
                                for t in tokens[idx + 1:]))):
                    fix = None
                if fix:
                    issues.append(_issue(
                        start, end, w, "subject-verb", "bn", [fix],
                        severity="warning",
                        explanation="সর্বনাম অনুযায়ী ক্রিয়ার রূপ "
                                    "মিলছে না।"))
            # Round 10: animate noun subject takes সে-form
            # (শিশুটি কাঁদি -> কাঁদে, ছেলেটা বসছি -> বসছে).
            # Round 12: bare name/noun subject at sentence
            # start too (রহিম যাই -> যায়, বাবা যাই -> যান,
            # শিক্ষক আসি -> আসেন). Pro-drop first person
            # (বই কিনলাম) is safe: an explicit subject is
            # required and no আমি/তুমি/আপনি may precede.
            if pron is None and (nw not in _BN_BARE_EXCLUDE
                    # বলি sentence-final after a subject head
                    # is the verb (শিক্ষক ক্লাসে বলি), not the
                    # noun 'sacrifice' (সে বলি দিল).
                    or (nw == _norm_bn("বলি") and nxt is None)) \
                    and not any(i.start == start for i in issues):
                _hon10 = {_norm_bn(q[3])
                          for q in _BN_VERB_QUADS} | {
                    _norm_bn(t[2]) for t in _BN_FUTURE_TRIPLES}
                _fix10 = None if nw in _hon10 else \
                    BN_PERSON_VERB.get(
                        _norm_bn("সে"), {}).get(nw)
                if _fix10 and not any(
                        _norm_bn(t[0]) in {_norm_bn(x) for x in (
                            "আমি", "আমরা", "তুমি", "আপনি",
                            "আপনারা", "তুই", "তোমরা")}
                        for t in tokens[max(0, idx - 4):idx]):
                    _anim = {_norm_bn(x) for x in (
                        "শিশু", "ছেলে", "মেয়ে", "মানুষ", "শিক্ষক",
                        "ছাত্র", "ছাত্রী", "লোক", "মহিলা", "পুরুষ",
                        "বন্ধু", "ভাই", "বোন", "ডাক্তার", "কৃষক",
                        "শ্রমিক", "খেলোয়াড়", "গায়ক", "লেখক",
                        "কবি", "নারী", "অতিথি", "রোগী", "যাত্রী",
                        "কর্মী", "সদস্য", "নাগরিক", "বৃদ্ধ",
                        "রাজা", "রানী", "মা", "বাবা", "কুকুর",
                        "বিড়াল", "পাখি", "গরু", "ছাগল",
                        "মুরগি", "হাঁস", "ঘোড়া")}
                    _bare_fix = None
                    # Bare subject: sentence-initial (or after
                    # a time adverb), verb within 4 tokens of
                    # the head noun. Round 13: possessive
                    # subjects (আমার ভাই যাই, স্কুলের ছাত্র
                    # খেলি, আমাদের স্কুলের ছাত্রীরা গাই) and
                    # plural -রা heads (ছাত্ররা খেলি,
                    # শিক্ষকরা বসি -> বসেন) count too. The
                    # head must be an animate/role noun, so
                    # আমার বই পড়ি (pro-drop আমি) stays clean.
                    def _head13(_w):
                        if _w in _BN_BARE_SUBJECTS:
                            return _w
                        if _w.endswith(_norm_bn("রা")) and \
                                _w[:-2] in _BN_BARE_SUBJECTS:
                            return _w[:-2]
                        # Round 14: classifier heads
                        # (আমার ছেলেটা যাই, শিক্ষকটি বলি ->
                        # বলেন, ছেলেগুলো খেলি).
                        for _clf14 in ("গুলো", "গুলি", "খানা",
                                       "টা", "টি"):
                            _c14 = _norm_bn(_clf14)
                            if _w.endswith(_c14) and \
                                    _w[:-len(_c14)] in \
                                    _BN_BARE_SUBJECTS:
                                return _w[:-len(_c14)]
                        return None

                    def _gen13(_w):
                        return _w in {_norm_bn(x) for x in (
                            "আমার", "তোমার", "তার", "আপনার",
                            "আমাদের", "তাদের", "এদের", "ওদের",
                            "যাদের", "কাদের", "নিজের", "তাঁর",
                            "এর", "ওর")} or (
                            len(_w) > 3 and _w.endswith(
                                tuple(_norm_bn(x) for x in (
                                    "এর", "দের", "র"))))

                    _cands13 = []
                    for _off in (0, 1):
                        if _off == 1 and _norm_bn(
                                tokens[0][0]) not in {
                                _norm_bn(x) for x in (
                                    "কাল", "আজ", "সকালে", "রাতে",
                                    "প্রতিদিন", "এখন", "রোজ")}:
                            continue
                        if _off >= len(tokens):
                            continue
                        _h = _head13(_norm_bn(tokens[_off][0]))
                        if _h:
                            _cands13.append((_off, _h))
                        if _gen13(_norm_bn(tokens[_off][0])):
                            for _hi in (_off + 1, _off + 2):
                                if _hi >= len(tokens):
                                    continue
                                if _hi == _off + 2 and not \
                                        _gen13(_norm_bn(
                                            tokens[_off + 1][0])):
                                    continue
                                _h = _head13(_norm_bn(
                                    tokens[_hi][0]))
                                if _h:
                                    _cands13.append((_hi, _h))
                    for _si, _subj_w in _cands13:
                        if _si >= idx or idx - _si > 4:
                            continue
                        if _si + 1 < len(tokens) and _norm_bn(
                                tokens[_si + 1][0]) in {
                                _norm_bn(x) for x in (
                                    "হিসেবে", "জন্য", "সঙ্গে",
                                    "সাথে", "দ্বারা", "কারণে",
                                    "মতো", "কাছে", "থেকে",
                                    "চেয়ে", "সম্পর্কে",
                                    "বিষয়ে", "পক্ষে")}:
                            continue
                        if "," in text[tokens[_si][2]:start]:
                            continue  # vocative: মা, আমি যাই
                        if any(_norm_bn(t[0]) in {
                                _norm_bn(x) for x in (
                                    "হলে", "করলে", "গেলে", "দিলে",
                                    "বললে", "আসলে", "শেষ")}
                                for t in tokens[_si + 1:idx]):
                            # মাছটা কাটা শেষ হলে রাঁধব: head
                            # is object, pro-drop আমি subject
                            # (round 14 regression FP).
                            continue
                        # Object-fronting guard: মাছ কিনলাম /
                        # রহিম দেখলাম (pro-drop আমি, bare noun
                        # is the object). A transitive আমি/
                        # তুমি form needs a complement between
                        # subject and verb (মা চা খাই, আপা বই
                        # দেই); intransitives (রহিম যাই,
                        # শিক্ষক আসি) flag on their own.
                        _intrans = {_norm_bn(x) for x in (
                            "যাই", "যাও", "আসি", "আসো", "থাকি",
                            "থাকো", "হই", "হও", "আছি", "আছো",
                            "শুই", "শোও", "বসি", "বসো", "চলি",
                            "চলো", "উঠি", "ওঠো", "নামি", "নামো",
                            "ফিরি", "ফেরো", "ঘুমাই", "ঘুমাও",
                            "কাঁদি", "কাঁদো", "নাচি", "নাচো",
                            "হাঁটি", "হাঁটো", "খেলি", "খেলো",
                            "গেলাম", "গেলে", "আসলাম", "আসলে",
                            "বসলাম", "উঠলাম", "চললাম", "নামলাম",
                            "ঘুমালাম", "কাঁদলাম", "নাচলাম",
                            "যাচ্ছি", "আসছি", "হচ্ছি", "থাকছি",
                            "বসছি", "চলছি", "উঠছি", "নামছি",
                            "ফিরছি", "ঘুমাচ্ছি", "কাঁদছি",
                            "নাচছি", "হাঁটছি", "খেলছি", "যাব",
                            "যাবে", "আসব", "থাকব", "হব", "বসব",
                            "চলব", "উঠব", "নামব", "ফিরব",
                            "ঘুমাব", "কাঁদব", "নাচব", "হাঁটব",
                            "খেলব", "রই", "রও", "ধাই", "ধাও",
                            # Round 13: present forms whose
                            # object reading after an animate
                            # head is unnatural (আমার ছেলে
                            # স্কুলে পড়ি, শিক্ষক ক্লাসে বলি).
                            "পড়ি", "বলি", "লিখি", "শিখি",
                            "রাঁধি", "আঁকি", "বুনি")}
                        if nw not in _intrans:
                            _between = [
                                _norm_bn(t[0]) for t in
                                tokens[_si + 1:idx]]
                            _compl = [t for t in _between
                                      if t in {_norm_bn(x)
                                               for x in (
                                          "আমাকে", "তাকে", "কাকে",
                                          "আমাদের", "তোমাকে",
                                          "আপনাকে")}
                                      or (t not in {
                                          _norm_bn(x) for x in (
                                              "কাল", "আজ",
                                              "প্রতিদিন", "রোজ",
                                              "এখন", "তাড়াতাড়ি",
                                              "খুব", "আর", "ও",
                                              "এবং")}
                                          and not t.endswith(
                                              tuple(_norm_bn(x)
                                                    for x in (
                                                  "তে", "য়ে",
                                                  "ে", "য়"))))]
                            if not _compl:
                                continue
                        _quad = _BN_QUAD_BY_FORM.get(nw)
                        _trip = _BN_FUTURE_BY_FORM.get(nw)
                        if nw in {_norm_bn("দেই"),
                                  _norm_bn("কিনে")} and \
                                nxt is None:
                            _bare_fix = (
                                "দেন" if nw == _norm_bn("দেই")
                                else "কেনেন") if \
                                _subj_w in _BN_BARE_HON else (
                                "দেয়" if nw == _norm_bn("দেই")
                                else "কেনে")
                            break
                        if _subj_w in _BN_BARE_HON:
                            if _quad:
                                _bare_fix = _quad[3]
                            elif _trip:
                                _bare_fix = _trip[2]
                        elif _quad:
                            _bare_fix = _quad[2]
                        elif _trip:
                            _bare_fix = _trip[1]
                        if _bare_fix:
                            break
                    if _bare_fix and _norm_bn(_bare_fix) != nw:
                        issues.append(_issue(
                            start, end, w, "subject-verb", "bn",
                            [_bare_fix], severity="warning",
                            explanation="কর্তা অনুযায়ী ক্রিয়ার "
                                        "রূপ মিলছে না।"))
                    else:
                        for _t in tokens[max(0, idx - 3):idx]:
                            if _t[3] != "bn":
                                continue
                            _tw = _norm_bn(_t[0])
                            for _clf in ("টি", "টা", "রা", "গুলো"):
                                _clf = _norm_bn(_clf)
                                if _tw.endswith(_clf) and \
                                        _tw[:-len(_clf)] in _anim:
                                    issues.append(_issue(
                                        start, end, w,
                                        "subject-verb", "bn",
                                        [_fix10],
                                        severity="warning",
                                        explanation="কর্তা অনুযায়ী "
                                                    "ক্রিয়ার রূপ "
                                                    "মিলছে না।"))
                                    break
                            else:
                                continue
                            break
            # Round 15: inanimate classifier subject takes
            # সে-form (বইটা টেবিলে আছি -> আছে, গাড়িটা চলি ->
            # চলে, আমার বইটা হারিয়ে গেছি -> গেছে). Verb set is
            # existential/intransitive only, so pro-drop আমি
            # with an object (বইটা পড়ি) stays clean.
            _inan_verb15 = {_norm_bn(k): _norm_bn(v)
                            for k, v in (
                                ("আছি", "আছে"),
                                ("আছেন", "আছে"),
                                ("চলি", "চলে"),
                                ("গেছি", "গেছে"),
                                ("হচ্ছি", "হচ্ছে"),
                                ("থাকি", "থাকে"),
                                ("যাচ্ছি", "যাচ্ছে"),
                                ("আসছি", "আসছে"))}
            if nw in _inan_verb15 and not any(
                    i.start == start for i in issues) and \
                    not any(_norm_bn(t[0]) in {
                        _norm_bn(x) for x in (
                            "আমি", "আমরা", "তুমি", "আপনি",
                            "আপনারা", "তুই", "তোমরা")}
                        for t in tokens[:idx]):
                for _t15 in tokens[max(0, idx - 3):idx]:
                    if _t15[3] != "bn":
                        continue
                    _tw15 = _norm_bn(_t15[0])
                    for _clf15 in ("গুলো", "গুলি", "খানা",
                                   "টা", "টি"):
                        _c15 = _norm_bn(_clf15)
                        if _tw15.endswith(_c15) and \
                                _tw15[:-len(_c15)] in \
                                BN_INANIMATE_NOUNS:
                            issues.append(_issue(
                                start, end, w,
                                "subject-verb", "bn",
                                [_inan_verb15[nw]],
                                severity="warning",
                                explanation="কর্তা অনুযায়ী "
                                            "ক্রিয়ার রূপ "
                                            "মিলছে না।"))
                            break
                    else:
                        continue
                    break
            # --- Round 4 BN syntax (all warning, accept-only) ---
            # অপ্রাণীবাচক কর্মে কে নয়: ভাতকে -> ভাত
            _inan_stem = nw[:-2] if nw.endswith(
                _norm_bn("কে")) else ""
            for _clf in ("গুলো", "গুলি", "টা", "টি", "খানা",
                         "খানি"):
                _clf = _norm_bn(_clf)
                if _inan_stem.endswith(_clf) and \
                        len(_inan_stem) > len(_clf) + 1:
                    _inan_stem = _inan_stem[:-len(_clf)]
                    break
            if nw.endswith(_norm_bn("কে")) and \
                    _inan_stem in BN_INANIMATE_NOUNS:
                issues.append(_issue(
                    start, end, w, "grammar", "bn", [nw[:-2]],
                    severity="warning",
                    explanation="অপ্রাণীবাচক কর্মে ‘কে’ বিভক্তি "
                                "বসে না।"))
            # কোন + noun + নেই -> কোনো; কোনো + nounটা -> কোন
            if nw == _norm_bn("কোন") and nxt is not None and (
                    (idx + 2 < len(tokens) and _norm_bn(
                        tokens[idx + 2][0]) in (
                        _norm_bn("নেই"), _norm_bn("নাই")))
                    or (_norm_bn(nxt[0]) in BN_INANIMATE_NOUNS
                        and any(_norm_bn(t[0]) in (
                            _norm_bn("না"), _norm_bn("নেই"),
                            _norm_bn("নাই"))
                            or _norm_bn(t[0]).endswith(
                                _norm_bn("নি"))
                            for t in tokens[idx + 1:]))):
                issues.append(_issue(
                    start, end, w, "grammar", "bn",
                    [_norm_bn("কোনো")], severity="warning",
                    explanation="অনির্দিষ্ট অর্থে ‘কোনো’ হয়।"))
            if nw == _norm_bn("কোনো") and nxt is not None and \
                    _norm_bn(nxt[0]).endswith(
                        (_norm_bn("টা"), _norm_bn("টি"),
                         _norm_bn("খানা"))):
                issues.append(_issue(
                    start, end, w, "grammar", "bn",
                    [_norm_bn("কোন")], severity="warning",
                    explanation="নির্দিষ্ট জিনিসের আগে ‘কোন’ হয়।"))
            # না + ভবিষ্যৎ ক্রিয়া -> ক্রিয়া + না (না গেলে ঠিক আছে)
            if nw == _norm_bn("না") and nxt is not None and \
                    _norm_bn(nxt[0]) in BN_FUTURE_VERBS:
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "grammar",
                    "bn", [_norm_bn(nxt[0]) + " " + nw],
                    severity="warning",
                    explanation="‘না’ ক্রিয়ার পরে বসে।"))
            # দ্বিত্ব বহুবচন: ছেলেরারা -> ছেলেরা, বইগুলোসমূহ -> বইগুলো
            if nw.endswith(tuple(_norm_bn(x) for x in (
                    "গণরা", "বৃন্দরা", "সমূহরা"))) and len(nw) > 5:
                issues.append(_issue(
                    start, end, w, "grammar", "bn", [nw[:-2]],
                    severity="warning",
                    explanation="বহুবচন একবারই হয়।"))
            elif nw.endswith(_norm_bn("রারা")) and len(nw) > 4:
                issues.append(_issue(
                    start, end, w, "grammar", "bn", [nw[:-2]],
                    severity="warning",
                    explanation="বহুবচন একবারই হয়।"))
            elif nw.endswith(_norm_bn("গুলোসমূহ")):
                issues.append(_issue(
                    start, end, w, "grammar", "bn",
                    [nw[:-len(_norm_bn("সমূহ"))]],
                    severity="warning",
                    explanation="বহুবচন একবারই হয়।"))
            elif nw.endswith(_norm_bn("সমূহগুলো")):
                issues.append(_issue(
                    start, end, w, "grammar", "bn",
                    [nw[:-len(_norm_bn("গুলো"))]],
                    severity="warning",
                    explanation="বহুবচন একবারই হয়।"))
            # সব থেকে + বিশেষণ -> সবচেয়ে
            if nw == _norm_bn("সব") and nxt is not None and \
                    _norm_bn(nxt[0]) == _norm_bn("থেকে") and \
                    idx + 2 < len(tokens):
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "grammar",
                    "bn", [_norm_bn("সবচেয়ে")], severity="warning",
                    explanation="তুলনায় ‘সবচেয়ে’ হয়।"))
            # সবচেয়ে + তম-বিশেষণ: দ্বিত্ব অতিশায়ন
            if nw == _norm_bn("সবচেয়ে") and nxt is not None and \
                    _norm_bn(nxt[0]) in {_norm_bn(x) for x in (
                        "বৃহত্তম", "ক্ষুদ্রতম", "দীর্ঘতম", "শ্রেষ্ঠতম",
                        "মহত্তম", "উচ্চতম", "নিম্নতম", "প্রাচীনতম",
                        "নবীনতম", "গুরুত্বপূর্ণতম")}:
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "grammar",
                    "bn", [_norm_bn(nxt[0])], severity="warning",
                    explanation="‘তম’ থাকলে ‘সবচেয়ে’ লাগে না।"))
            # --- Round 6 BN syntax (warning, accept-only) ---
            _nxt_bn = _norm_bn(nxt[0]) if nxt and nxt[3] == "bn" \
                else ""
            _prev_bn = _norm_bn(prev[0]) if prev and \
                prev[3] == "bn" else ""
            # Verb+না joined: করবেনা -> করবে না (stem must be a
            # known verb form; খুলনা/যমুনা/কিনা never match).
            if nw.endswith(_norm_bn("না")) and len(nw) >= 5 and \
                    not any(i.start == start for i in issues):
                _stem = nw[:-2]
                if _stem.endswith(tuple(_norm_bn(x) for x in (
                        "বেন", "বে", "বো", "ব", "ছেন", "ছে", "ছি",
                        "লেন", "লে", "লাম", "তেন", "তে", "তাম"))) \
                        and bn_checker is not None and \
                        bn_checker.known(_stem):
                    # Subject person must match the split form:
                    # সে করবনা -> করবে না (not করব না).
                    _subj = None
                    for _t in reversed(tokens[max(0, idx - 5):idx]):
                        if _t[3] != "bn":
                            break
                        if _norm_bn(_t[0]) in BN_PERSON_VERB:
                            _subj = _norm_bn(_t[0])
                            break
                    if _subj is None and any(
                            _norm_bn(_t[0]) in {_norm_bn(x)
                                                for x in (
                                                    "তিনি", "তাঁরা",
                                                    "তাঁকে")}
                            for _t in tokens[max(0, idx - 5):idx]):
                        _subj = _norm_bn("আপনি")
                    if _stem.endswith("ো") and bn_checker.known(
                            _stem[:-1]):
                        _stem = _stem[:-1]  # যাবোনা -> যাব না
                    if _subj is not None:
                        _fix = BN_PERSON_VERB.get(_subj, {}).get(
                            _stem)
                        if _fix:
                            _stem = _fix
                    issues.append(_issue(
                        start, end, w, "spelling", "bn",
                        [_stem + " " + _norm_bn("না")],
                        explanation="‘না’ আলাদা শব্দ, ক্রিয়ার "
                                    "সঙ্গে জুড়ে লেখা যায় না।"))
            # Locative + থেকে + motion verb: ঢাকায় থেকে এসেছি
            # -> ঢাকা থেকে (ঢাকায় থেকে কাজ করছি = staying, safe
            # because no motion verb follows).
            if _nxt_bn == _norm_bn("থেকে") and \
                    nw not in {_norm_bn(x) for x in (
                        # adverbial locatives are correct
                        # with থেকে (বাইরে/দূরে থেকে এল)
                        "বাইরে", "দূরে", "কাছে", "উপরে",
                        "নিচে", "ভিতরে", "ভেতরে", "সামনে",
                        "পেছনে", "মাঝে", "মধ্যে", "ওপরে",
                        "আশেপাশে", "চারদিকে")} and \
                    nw.endswith(tuple(_norm_bn(x) for x in (
                        "তে", "য়", "ে"))) and len(nw) >= 4 and \
                    any(_norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "এসেছি", "এসেছে", "এসেছেন", "এলাম",
                        "এল", "এলেন", "এসে", "গেল", "গেলাম",
                        "গিয়েছিল", "গিয়েছিলাম", "ফিরল",
                        "ফিরলাম", "বের", "আসব", "আসবে",
                        "যাব", "যাবে", "ফিরেছে", "ফিরেছি",
                        "ফিরেছেন", "ফিরেছো", "এসেছো",
                        "গেছে", "গেছি", "গেছেন", "এলো",
                        "আসছে", "আসছি", "যাচ্ছে", "যাচ্ছি",
                        "ফিরছে", "ফিরছি")}
                        for t in tokens[idx + 2:idx + 7]):
                _stem = nw
                for _suf in ("তে", "য়", "ে"):
                    _suf = _norm_bn(_suf)
                    if _stem.endswith(_suf):
                        _stem = _stem[:-len(_suf)]
                        break
                if _stem and bn_checker is not None and \
                        bn_checker.known(_stem):
                    issues.append(_issue(
                        start, end, w, "grammar", "bn", [_stem],
                        severity="warning",
                        explanation="‘থেকে’-র আগে বিভক্তি ছাড়া "
                                    "মূল শব্দ বসে।"))
            # Locative + postposition: টেবিলে উপরে -> টেবিলের
            # উপরে; স্কুলে দিকে, মাঠে মধ্যে, নদীতে পাশে/ধারে.
            if _nxt_bn in {_norm_bn(x) for x in (
                    "উপরে", "উপর", "দিকে", "মধ্যে", "পাশে",
                    "ভিতরে", "বাইরে", "নিচে", "সামনে",
                    "পেছনে", "ধারে", "কাছে", "আশেপাশে")} and \
                    nw.endswith(tuple(_norm_bn(x) for x in (
                        "তে", "য়", "ে"))) and len(nw) >= 4 and \
                    not nw.endswith(tuple(_norm_bn(x) for x in (
                        "ছি", "ছে", "ছেন", "ছো", "লাম", "লেন",
                        "তাম", "তেন", "েছে", "েছি", "েছেন"))):
                _stem = nw
                for _suf in ("তে", "য়", "ে"):
                    _suf = _norm_bn(_suf)
                    if _stem.endswith(_suf):
                        _stem = _stem[:-len(_suf)]
                        break
                if _stem and bn_checker is not None and \
                        bn_checker.known(_stem):
                    # ষষ্ঠী: vowel-final stem + র (নদীর, ঢাকার),
                    # consonant stem + ের (টেবিলের, স্কুলের).
                    _gen = _stem + (_norm_bn("র") if _stem[-1]
                                    in "ািীুূৃেৈোৌ\u09df"
                                    else _norm_bn("ের"))
                    issues.append(_issue(
                        start, end, w, "grammar", "bn", [_gen],
                        severity="warning",
                        explanation="অনুসর্গের আগে ষষ্ঠী বিভক্তি "
                                    "(এর/র) হয়।"))
            # দিয়ে করে / সঙ্গে করে (possessive pronoun before):
            # redundant করে after an instrumental/comitative.
            if nw in {_norm_bn("দিয়ে"), _norm_bn("সঙ্গে"),
                      _norm_bn("সাথে")} and \
                    _nxt_bn == _norm_bn("করে") and (
                        nw == _norm_bn("দিয়ে")
                        or _prev_bn in {_norm_bn(x) for x in (
                            "তোমার", "আমার", "তার", "আপনার",
                            "তাদের", "আমাদের", "তোদের")}):
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]], "grammar",
                    "bn", [nw], severity="warning",
                    explanation="এখানে ‘করে’ অতিরিক্ত।"))
            # Homograph context warnings: the typed word is a
            # real word, but this slot needs its confusable pair
            # (বর আমগাছ -> বড়, করা রোদ -> কড়া, চরা দাম -> চড়া,
            # পারা দিয়ে -> পাড়া দিয়ে, ঘোরা মাঠে দৌড়ায় ->
            # ঘোড়া, বারি ফিরে -> বাড়ি, ঝরে ডাল ভাঙল -> ঝড়ে,
            # নিল শাড়ি -> নীল). Warning only, slot-guarded.
            _nxt_stem = _nxt_bn
            _protected_next = {_norm_bn(x) for x in (
                "দিয়ে", "থেকে", "মধ্যে", "পাশে", "মাঠে",
                "দেখে", "কিনল", "চড়ল", "দৌড়ায়", "ফিরে",
                "যাব", "আসব", "গিয়ে", "ফিরল", "ঘাস", "গাড়ি")}
            if _nxt_bn not in _protected_next:
                for _clf in ("গুলোকে", "গুলোর", "গুলো", "গুলি",
                             "টাকে", "টার", "টা", "টিকে", "টির",
                             "টি", "তে", "য়ে", "য়", "ের", "ে",
                             "কে", "র"):
                    _clf = _norm_bn(_clf)
                    if _nxt_stem.endswith(_clf) and \
                            len(_nxt_stem) > len(_clf) + 1:
                        _nxt_stem = _nxt_stem[:-len(_clf)]
                        break
            _nxt_forms = {_nxt_bn, _nxt_stem}
            _homo = None
            if nw == _norm_bn("বর") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "আমগাছ", "গাছ", "বাড়ি", "রাস্তা",
                        "শহর", "গ্রাম", "মাঠ", "নদী", "পুকুর",
                        "বই", "কাজ", "সমস্যা", "ভুল", "দল",
                        "পরিবার", "ঘর", "দোকান", "বাজার")}):
                _homo = "বড়"
            elif nw == _norm_bn("করা") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "রোদ", "শীত", "গরম", "কথা", "শাসন",
                        "নজর", "চা", "হাওয়া", "বাতাস")}):
                _homo = "কড়া"
            elif nw == _norm_bn("চরা") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "দাম", "সুদ", "ভাড়া", "খরচ")}):
                _homo = "চড়া"
            elif nw == _norm_bn("পারা") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "দিয়ে", "থেকে", "মধ্যে", "পাশে")}):
                _homo = "পাড়া"
            elif nw == _norm_bn("ঘোরা") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "মাঠে", "দেখে", "কিনল", "চড়ল",
                        "দৌড়ায়", "ঘাস", "গাড়ি")}):
                _homo = "ঘোড়া"
            elif nw == _norm_bn("বারি") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "দেখে", "ফিরে", "যাব", "আসব", "কিনল",
                        "গিয়ে", "থেকে", "ফিরল")}):
                _homo = "বাড়ি"
            elif nw == _norm_bn("ঝরে") and (any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "ভাঙল", "ভেঙে", "উড়ল", "উড়ে",
                        "ডুবে", "ডুবল", "পড়ল")}
                    for t in tokens[idx + 1:idx + 6]) or any(
                    _norm_bn(a[0]) == _norm_bn("পড়ে")
                    and _norm_bn(b[0]) in {_norm_bn(x) for x in (
                        "গেল", "গেছে", "গেলেন")}
                    for a, b in zip(tokens[idx + 1:idx + 6],
                                    tokens[idx + 2:idx + 7]))):
                _homo = "ঝড়ে"
            elif nw == _norm_bn("নিল") and ((_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "শাড়ি", "জামা", "রঙ", "আকাশ", "ফুল",
                        "পাখি", "কাপড়", "চোখ", "হয়েছে",
                        "দেখাচ্ছে")} or _prev_bn in \
                    {_norm_bn(x) for x in ("রঙ", "আকাশের")})):
                _homo = "নীল"
            # Round 7 homograph slots (semantic-field guarded,
            # warning only): possessive/reading/hope/bank/duck/
            # bamboo/thorn/drawing/poor/rich/quality/speech and
            # food/good/come slots where the confusable pair is
            # the standard word.
            elif nw == _norm_bn("বারি") and _prev_bn in \
                    {_norm_bn(x) for x in (
                        "আমাদের", "আমার", "তোমার", "তার",
                        "আপনার", "তাদের")}:
                _homo = "বাড়ি"
            elif nw == _norm_bn("পারা") and (_prev_bn in \
                    {_norm_bn(x) for x in (
                        "আমাদের", "আমার", "তোমার", "তার",
                        "আপনার")} or (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "খুব", "শান্ত", "বড়", "ছোট")})):
                _homo = "পাড়া"
            elif nw == _norm_bn("পরা") and _prev_bn in \
                    {_norm_bn(x) for x in (
                        "বই", "গল্প", "কবিতা", "পত্রিকা",
                        "উপন্যাস", "খবর")}:
                _homo = "পড়া"
            elif nw == _norm_bn("আসা") and _prev_bn in \
                    {_norm_bn(x) for x in (
                        "আমার", "তোমার", "তার", "আপনার",
                        "আমাদের")} and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "আছে", "পূরণ", "ভরসা", "ছিল")}):
                _homo = "আশা"
            elif nw == _norm_bn("সোনা") and (_prev_bn in \
                    {_norm_bn(x) for x in (
                        "গান", "কথা", "গল্প", "কবিতা")} or
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "শখ", "ভালো", "উচিত")})):
                _homo = "শোনা"
            elif nw == _norm_bn("কুলে") and _prev_bn in \
                    {_norm_bn(x) for x in (
                        "নদীর", "নদী", "সমুদ্রের", "পুকুরের",
                        "খালের")}:
                _homo = "কূলে"
            elif nw == _norm_bn("ঝরে") and any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "ক্ষতি", "ডাল", "ঘর", "বাড়ি")}
                    for t in tokens[idx + 1:idx + 6]) and not any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "পাতা", "ফুল", "বৃষ্টি")}
                    for t in tokens[idx + 1:idx + 4]):
                _homo = "ঝড়ে"
            elif nw == _norm_bn("চাদ") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "উঠেছে", "উঠল", "দেখা", "আকাশে")}):
                _homo = "চাঁদ"
            elif nw == _norm_bn("হাস") and (_prev_bn in \
                    {_norm_bn(x) for x in (
                        "পুকুরে", "পুকুরের")} or (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "সাঁতার", "ডাকছে", "মুরগি", "ছানা")})):
                _homo = "হাঁস"
            elif nw in {_norm_bn("বাস"), _norm_bn("বাসের")} and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "দিয়ে", "বেড়া", "গাছ", "ঝাড়")}):
                _homo = "বাঁশের" if nw.endswith("র") else "বাঁশ"
            elif nw == _norm_bn("কাটা") and (_prev_bn in \
                    {_norm_bn(x) for x in (
                        "গাছে", "গাছের", "পায়ে")} or
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "আছে", "বিঁধেছে", "ফুটেছে")})):
                _homo = "কাঁটা"
            elif nw == _norm_bn("আকা") and (_prev_bn in \
                    {_norm_bn(x) for x in ("ছবি",)} or
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "শিখছে", "শেখা", "শিখি")})):
                _homo = "আঁকা"
            elif nw == _norm_bn("লক্ষ") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "স্থির", "ঠিক", "পূরণ", "অর্জন")}):
                _homo = "লক্ষ্য"
            elif nw == _norm_bn("রিতু") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "বদলালে", "বদলায়", "পরিবর্তন",
                        "পরিবর্তনে")}):
                _homo = "ঋতু"
            elif nw == _norm_bn("জগত") and (_nxt_forms & \
                    {_norm_bn(x) for x in ("সংসার",)}):
                _homo = "জগৎ"
            elif nw == _norm_bn("দিন") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "মানুষকে", "মানুষ", "লোক", "পরিবার")}):
                _homo = "দীন"
            elif nw == _norm_bn("ধনি") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "পরিবারের", "পরিবার", "লোক", "মানুষ")}):
                _homo = "ধনী"
            elif nw == _norm_bn("গুন") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "থাকলে", "আছে", "বড়", "ভালো")}):
                _homo = "গুণ"
            elif nw == _norm_bn("বানি") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "শুনে", "শোনা", "শুনলাম")}):
                _homo = "বাণী"
            elif nw == _norm_bn("বাত") and (_nxt_forms & \
                    {_norm_bn(x) for x in (
                        "খেয়ে", "খাই", "খাব", "খাচ্ছি")}):
                _homo = "ভাত"
            elif nw == _norm_bn("বালো") and (_prev_bn in \
                    {_norm_bn(x) for x in ("খুব",)} or
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "ছেলে", "মানুষ", "কাজ", "মেয়ে")})):
                _homo = "ভালো"
            elif nw == _norm_bn("আসো") and _prev_bn in \
                    {_norm_bn(x) for x in ("কেমন",)}:
                _homo = "আছো"
            elif nw == _norm_bn("জাব") and _prev_bn in \
                    {_norm_bn(x) for x in (
                        "কাল", "আমি", "বাজারে", "স্কুলে")}:
                _homo = "যাব"
            elif nw in {_norm_bn(x) for x in (
                    "উঠে", "শুনে", "বুঝে", "খুঁজে", "ঢুকে",
                    "ছুটে")} and nxt is None and any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "প্রতিদিন", "ভোরে", "সকালে", "রোজ",
                        "সাধারণত")}
                    for t in tokens[max(0, idx - 4):idx]):
                # Habitual finite slot: সে প্রতিদিন ভোরে ওঠে
                # (উঠে is the conjunctive participle).
                _homo = {"উঠে": "ওঠে", "শুনে": "শোনে",
                         "বুঝে": "বোঝে", "খুঁজে": "খোঁজে",
                         "ঢুকে": "ঢোকে", "ছুটে": "ছোটে"}[
                             w]
            # Round 8 homograph slots (warning only):
            # সারা/সাড়া, তারা/তাড়া, জমা/জামা, চারা/ছাড়া,
            # কাল/কালো, পড়া/পরা, অন্ন/অন্য, দার/দ্বার,
            # বাধা/বাঁধা (rope), তার/তাঁর (তিনি), সই/সহ্য,
            # চালা/চাল, কড়া/করা (cooking), জগত/জগৎ, সত/সৎ.
            _sent_bn = {_norm_bn(t[0]) for t in tokens
                        if t[3] == "bn"}
            if _homo is None and nw == _norm_bn("সাড়া") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "দিন", "দেশে", "শহরে", "রাত", "গ্রামে",
                        "বছর", "মাস", "জীবন", "পৃথিবী")}):
                _homo = "সারা"
            elif _homo is None and nw == _norm_bn("সারা") and \
                    (_prev_bn in {_norm_bn(x) for x in (
                        "ডাক", "ডাকে")} or _nxt_bn in
                     {_norm_bn(x) for x in ("দিল", "দাও",
                                            "দিলেন")}):
                _homo = "সাড়া"
            elif _homo is None and nw == _norm_bn("তাড়া") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "আকাশে", "গুনছি", "জ্বলজ্বল", "দেখা")}):
                _homo = "তারা"
            elif _homo is None and nw == _norm_bn("তারা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "দিও", "করো", "দিস", "করিস")}:
                _homo = "তাড়া"
            elif _homo is None and nw == _norm_bn("জামা") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "ব্যাংকে", "টাকা", "টাকাটা")} and \
                    _nxt_bn not in {_norm_bn(x) for x in (
                        "পরেছে", "কিনল", "পরা")}:
                _homo = "জমা"
            elif _homo is None and nw == _norm_bn("জমা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "কিনল", "পরেছে", "পরে", "কিনেছে")}:
                _homo = "জামা"
            elif _homo is None and nw == _norm_bn("ছাড়া") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "গাছ", "গাছটা", "রোপণ", "লাগানো")}):
                _homo = "চারা"
            elif _homo is None and nw == _norm_bn("চারা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "যাবে", "চলবে", "হবে")}:
                _homo = "ছাড়া"
            elif _homo is None and nw == _norm_bn("কাল") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "রঙের", "রং", "শাড়ি", "জামা",
                        "মেঘ")}):
                _homo = "কালো"
            elif _homo is None and nw == _norm_bn("কালো") and \
                    (_prev_bn in {_norm_bn(x) for x in (
                        "আগামী",)} or _nxt_bn in
                     {_norm_bn(x) for x in ("সকালে", "সে")}):
                _homo = "কাল"
            elif _homo is None and nw == _norm_bn("পড়া") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "জামা", "জামাটা", "শাড়ি", "শাড়িটা",
                        "কাপড়")}):
                _homo = "পরা"
            elif _homo is None and nw == _norm_bn("অন্ন") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "কোনো", "কোন", "দিন", "কথা")}):
                _homo = "অন্য"
            elif _homo is None and nw == _norm_bn("দার") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "খুলে", "বন্ধ", "খুলল")}:
                _homo = "দ্বার"
            elif _homo is None and nw == _norm_bn("বাধা") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "দড়ি", "দড়িতে", "নৌকা", "নৌকাটা",
                        "বোঝা", "বোঝাটা")}:
                _homo = "বাঁধা"
            elif _homo is None and nw == _norm_bn("তার") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "তিনি", "তাঁরা")} and _nxt_bn == _norm_bn("নিজের"):
                _homo = "তাঁর"
            elif _homo is None and nw == _norm_bn("সই") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "কষ্ট", "ব্যথা", "যন্ত্রণা")} and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "হয়", "হবে", "করা", "করতে", "হচ্ছে")}:
                # কষ্ট সই হয় না -> সহ্য; sentence-final
                # আমি/সে কষ্ট সই is the verb সওয়া (round 12).
                _homo = "সহ্য"
            elif _homo is None and nw == _norm_bn("চালা") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "ভাতের", "ধান")}:
                _homo = "চাল"
            elif _homo is None and nw == _norm_bn("জগত") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "জুড়ে", "সংসার", "জোড়া")}):
                _homo = "জগৎ"
            elif _homo is None and nw == _norm_bn("হাটতে") and \
                    _nxt_bn == _norm_bn("হাটতে"):
                _homo = "হাঁটতে"
            elif _homo is None and nw == _norm_bn("শরত") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "কালে", "কাল", "কালের")}):
                _homo = "শরৎ"
            elif _homo is None and nw == _norm_bn("কড়া") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "শেষ", "ফেলল", "ফেলেছে")}:
                _homo = "করে"
            elif _homo is None and nw == _norm_bn("কাচের") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "গ্লাস", "গ্লাসটা", "জানালা", "বোতল")}):
                _homo = "কাঁচের"
            elif _homo is None and nw == _norm_bn("সত") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "পথে", "মানুষের", "মানুষ", "কাজ")}):
                _homo = "সৎ"
            # Round 9 homograph slots (warning only):
            # আসা/আশা, শাপ/সাপ, শাল/সাল, দীন/দিন, কূল/কুল,
            # মুল/মূল, ভাল/ভালো, মত/মতো.
            if _homo is None and nw == _norm_bn("আসা") and (
                    _prev_bn in {_norm_bn(x) for x in (
                        "অনেক", "মনে", "বড়", "অনেকটা")}
                    or _nxt_bn in {_norm_bn(x) for x in (
                        "রেখে", "নিয়ে", "পূরণ")} and
                    _sent_bn & {_norm_bn(x) for x in (
                        "মনে", "মন", "হৃদয়ে")}):
                _homo = "আশা"
            elif _homo is None and nw.startswith(
                    _norm_bn("শাপ")) and _sent_bn & {
                    _norm_bn(x) for x in (
                        "বিষাক্ত", "কামড়", "কামড়ে", "ছোবল",
                        "ভয়ে", "সাপুড়ে")}:
                _homo = "সাপ" + nw[len(_norm_bn("শাপ")):]
            elif _homo is None and nw == _norm_bn("সাপ") and (
                    _nxt_bn in {_norm_bn(x) for x in (
                        "দিল", "দিলেন", "দেওয়া", "দিয়েছে")}
                    or _prev_bn in {_norm_bn(x) for x in (
                        "আমাকে", "তাকে", "শত্রুকে", "তোমাকে")}):
                _homo = "শাপ"
            elif _homo is None and nw == _norm_bn("শাল") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "এই", "গত", "আগামী", "সেই", "প্রতি",
                        "প্রতিটি")}:
                _homo = "সাল"
            elif _homo is None and nw == _norm_bn("সাল") and (
                    _prev_bn in {_norm_bn(x) for x in (
                        "গায়ে", "গায়", "শরীরে")}
                    or _nxt_bn in {_norm_bn(x) for x in (
                        "জড়িয়ে", "গায়ে", "পরেছে", "পরে")}):
                _homo = "শাল"
            elif _homo is None and nw == _norm_bn("দীন") and (
                    _prev_bn in {_norm_bn(x) for x in (
                        "আজকের", "গত", "আগামী", "প্রতিটি",
                        "প্রতি")}
                    or _nxt_bn in {_norm_bn(x) for x in (
                        "শেষে", "সকালে", "রাতে", "খুব")}):
                _homo = "দিন"
            elif _homo is None and nw == _norm_bn("দিনের") and (
                    _nxt_bn in {_norm_bn(x) for x in (
                        "পাশে", "সাহায্যে", "কাছে")}
                    or _sent_bn & {_norm_bn(x) for x in (
                        "সাহায্য", "দাঁড়াও", "দাঁড়ান")}):
                _homo = "দীনের"
            elif _homo is None and nw == _norm_bn("কূল") and (
                    _nxt_bn in {_norm_bn(x) for x in (
                        "খেতে", "গাছে", "গাছ", "ফল")}
                    or _sent_bn & {_norm_bn(x) for x in (
                        "খেতে", "গাছে", "মিষ্টি")}):
                _homo = "কুল"
            elif _homo is None and nw == _norm_bn("মুল") and (
                    _prev_bn in {_norm_bn(x) for x in (
                        "গাছের", "সমস্যার", "কথার", "বিষয়ের",
                        "রোগের")}
                    or _nxt_bn in {_norm_bn(x) for x in (
                        "খুঁজে", "কারণ", "কথা")}):
                _homo = "মূল"
            elif _homo is None and nw == _norm_bn("ভাল") and \
                    (_nxt_forms & {_norm_bn(x) for x in (
                        "ছেলে", "মেয়ে", "মানুষ", "কাজ", "ফল",
                        "খাবার", "বই", "দিন", "কথা", "গান")}):
                _homo = "ভালো"
            elif _homo is None and nw in (
                    _norm_bn("মত"), _norm_bn("মতই")) and (
                    _prev_bn in {_norm_bn(x) for x in (
                        "আগের", "আমার", "তোমার", "তার",
                        "আপনার", "ঠিক", "তাদের")}
                    or _nxt_bn == _norm_bn("করে")) and not (
                    # Opinion মত: আমার মত তুমি জানো / তার মত
                    # আমি জানি is correct, never flag.
                    _nxt_bn in {_norm_bn(x) for x in (
                        "আমি", "তুমি", "সে", "তারা", "আপনি",
                        "আমরা", "তিনি")}
                    and _sent_bn & {_norm_bn(x) for x in (
                        "জানি", "জানো", "জানে", "জানেন",
                        "জানতে", "মানি", "মানো", "মানে")}):
                _homo = "মতোই" if nw.endswith(
                    _norm_bn("ই")) else "মতো"
            # Round 10 homograph slots (warning only):
            # দান/ধান, হাটে/হাতে, কাঠ/কাট, ভাষা/বাসা, পাড়/পার,
            # কাঁটা/কাটা, কাদা/কাঁদা, বীণা/বিনা, বিষ/বিশ,
            # পুল/ফুল, খবর/কবর, থালা/তালা, গুম/ঘুম, মজ্জা/মজা,
            # দ্বীপ/দীপ, হাড়/হার, নাড়ি, শুক্রবার/শুকর,
            # পানি/পাণি, বাণী/বানি, ভুল/ভূল, মাছ/মাচা.
            if _homo is None and nw == _norm_bn("দান") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "ক্ষেতে", "ক্ষেত", "পাকা", "ফসল",
                        "চাষ", "জমিতে")}:
                _homo = "ধান"
            elif _homo is None and nw == _norm_bn("ধান") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "করলেন", "করল", "করলাম", "করেছেন",
                        "করলে", "করা")} and _prev_bn not in \
                    {_norm_bn("চাষ")}:
                _homo = "দান"
            elif _homo is None and nw == _norm_bn("হাতে") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "বাজার", "হাট")} and _sent_bn & \
                    {_norm_bn(x) for x in (
                        "বসে", "বসেছে", "বসবে", "শুক্রবারে",
                        "শুক্রবার")}:
                _homo = "হাটে"
            elif _homo is None and nw == _norm_bn("হাটে") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "কলম", "বই", "খাতা", "ছুরি", "চাবি",
                        "ফোন")} and _sent_bn & {_norm_bn(x)
                    for x in ("ধরে", "ধরলাম", "লিখছি",
                              "লিখলাম", "লিখি")}:
                _homo = "হাতে"
            elif _homo is None and nw == _norm_bn("কাট") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "বানাতে", "টেবিল", "আসবাব", "লাগবে",
                        "বানাল", "বানালাম")}:
                _homo = "কাঠ"
            elif _homo is None and nw == _norm_bn("কাঠ") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "ফেলো", "ফেলল", "ফেললাম", "ফেল")} and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "গাছটা", "গাছ", "গাছটি")}:
                _homo = "কাট"
            elif _homo is None and nw == _norm_bn("বাসা") and \
                    (_prev_bn in {_norm_bn(x) for x in (
                        "বাংলা", "ইংরেজি", "হিন্দি", "আরবি",
                        "ফারসি", "উর্দু")} or _nxt_bn in
                     {_norm_bn(x) for x in (
                         "শিখছি", "শিখি", "শেখা", "বলি",
                         "বলতে", "শিখলাম")}):
                _homo = "ভাষা"
            elif _homo is None and nw == _norm_bn("ভাষা") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "পাখির", "পাখি", "ডালে")} and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "গাছের", "গাছে", "ডালে")}:
                _homo = "বাসা"
            elif _homo is None and nw == _norm_bn("পার") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "নদীর", "সমুদ্রের", "পুকুরের",
                        "খালের", "সাগরের")}:
                _homo = "পাড়"
            elif _homo is None and nw == _norm_bn("পাড়") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "হতে", "হলাম", "হলো", "হয়ে")} and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "নদী", "নদীর", "সাগর", "পারলাম",
                        "পারলে", "পারল")}:
                _homo = "পার"
            elif _homo is None and nw == _norm_bn("কাটা") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "গোলাপের", "গোলাপ", "ফুলের")} and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "হাতে", "লাগল", "বিঁধল", "বিঁধেছে")}:
                _homo = "কাঁটা"
            elif _homo is None and nw == _norm_bn("কাঁটা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "শেষ", "হলে", "হলেই")} and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "মাছটা", "মাছ", "মাছটি", "রাঁধব",
                        "রাঁধলাম")}:
                _homo = "কাটা"
            elif _homo is None and nw == _norm_bn("কাঁদা") and \
                    (_nxt_bn in {_norm_bn(x) for x in (
                        "জমেছে", "জমে", "জমল")} or
                     _prev_bn in {_norm_bn(x) for x in (
                         "রাস্তায়", "রাস্তা")}):
                _homo = "কাদা"
            elif _homo is None and nw == _norm_bn("কাদা") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "তার", "আমার", "শিশুর", "মেয়েটির",
                        "ছেলেটির")} and _sent_bn & \
                    {_norm_bn(x) for x in (
                        "মন", "দেখে", "শুনে", "খারাপ")}:
                _homo = "কাঁদা"
            elif _homo is None and nw == _norm_bn("বিনা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "বাজায়", "বাজাই", "বাজাল", "বাজানো",
                        "বাজিয়ে")}:
                _homo = "বীণা"
            elif _homo is None and nw == _norm_bn("বীণা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "অনুমতি", "অনুমতিতে", "ছাড়া",
                        "ব্যতীত", "টিকিটে")}:
                _homo = "বিনা"
            elif _homo is None and nw == _norm_bn("বিশ") and \
                    (_prev_bn in {_norm_bn(x) for x in (
                        "সাপের", "সাপ")} or _nxt_bn in
                     {_norm_bn(x) for x in (
                         "প্রাণঘাতী", "বিষাক্ত", "ক্রিয়া")}):
                _homo = "বিষ"
            elif _homo is None and nw == _norm_bn("বিষ") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "বছর", "টাকা", "জন", "দিন", "মাস",
                        "কেজি", "মিটার", "ঘণ্টা")}:
                _homo = "বিশ"
            elif _homo is None and nw == _norm_bn("ফুল") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "তৈরি", "বানানো", "হয়েছে")} and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "নদীর", "নদী", "উপর", "সেতু",
                        "পারাপার")}:
                _homo = "পুল"
            elif _homo is None and nw == _norm_bn("পুল") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "ফুটেছে", "ফুটল", "ফোটে")}:
                _homo = "ফুল"
            elif _homo is None and nw == _norm_bn("কবর") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "পেলাম", "পেল", "শুনলাম", "শুনে",
                        "জানলাম", "দিল", "দিলেন")}:
                _homo = "খবর"
            elif _homo is None and nw == _norm_bn("খবরে") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "মৃতদেহ", "দাফন", "লাশ", "কবরস্থান")}:
                _homo = "কবরে"
            elif _homo is None and nw == _norm_bn("তালায়") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "ভাত", "খাবার", "বেড়ে", "রান্না")}:
                _homo = "থালায়"
            elif _homo is None and nw == _norm_bn("থালা") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "দরজায়", "দরজা", "ঘরে", "বাড়িতে")} and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "লাগিয়ে", "লাগাও", "লাগালাম",
                        "ঝুলিয়ে")}:
                _homo = "তালা"
            elif _homo is None and nw == _norm_bn("ঘুম") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "হয়ে", "হলো")} and _sent_bn & \
                    {_norm_bn(x) for x in (
                        "নিখোঁজ", "কাল", "লোকটা", "মানুষটা",
                        "ছেলেটা", "মেয়েটা")}:
                _homo = "গুম"
            elif _homo is None and nw == _norm_bn("মজা") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "হাড়ের", "হাড়")}:
                _homo = "মজ্জা"
            elif _homo is None and nw == _norm_bn("মজ্জা") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "খুব", "অনেক")} and _nxt_bn in \
                    {_norm_bn(x) for x in (
                        "হলো", "হয়েছে", "পেলাম", "লাগল")}:
                _homo = "মজা"
            elif _homo is None and nw == _norm_bn("দীপ") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "সাগরের", "সাগর", "সমুদ্রে", "সমুদ্র",
                        "মাঝে")} and _nxt_bn in \
                    {_norm_bn(x) for x in (
                        "আছে", "দেখা", "অবস্থিত")}:
                _homo = "দ্বীপ"
            elif _homo is None and nw == _norm_bn("দ্বীপ") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "জ্বালিয়ে", "জ্বালাও", "জ্বালালাম",
                        "জ্বলে")}:
                _homo = "দীপ"
            elif _homo is None and nw == _norm_bn("হার") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "পায়ের", "হাতের", "পা", "হাত")}:
                _homo = "হাড়"
            elif _homo is None and nw == _norm_bn("হাড়") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "গলায়", "গলা", "সোনার", "মালা",
                        "পরেছে", "পরলাম")} and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "পরেছে", "পরলাম", "পরল", "কিনলাম")}:
                _homo = "হার"
            elif _homo is None and nw == _norm_bn("নারি") and \
                    _sent_bn & {_norm_bn(x) for x in (
                        "ডাক্তার", "ওষুধ", "রোগীর", "নাড়ি")}:
                _homo = "নাড়ি"
            elif _homo is None and nw == _norm_bn("শুক্র") and \
                    _prev_bn in {_norm_bn(x) for x in (
                        "বুনো", "বন্য")}:
                _homo = "শুকর"
            elif _homo is None and nw == _norm_bn("পাণি") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "পান", "খেলাম", "খেয়ে", "দাও")}:
                _homo = "পানি"
            elif _homo is None and nw == _norm_bn("বানি") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "শুনলাম", "শুনে", "বললেন", "শুনলেন")}:
                _homo = "বাণী"
            elif _homo is None and nw == _norm_bn("গুন") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "দেখে", "দেখলাম", "বিচার", "গেয়ে",
                        "শুনে")}:
                _homo = "গুণ"
            elif _homo is None and nw == _norm_bn("পন") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "করলাম", "করল", "করলেন", "করে",
                        "করা")}:
                _homo = "পণ"
            elif _homo is None and nw == _norm_bn("মাচা") and \
                    _nxt_bn in {_norm_bn(x) for x in (
                        "কিনলাম", "কিনল", "খেলাম", "রাঁধলাম",
                        "ধরলাম")} and _sent_bn & \
                    {_norm_bn(x) for x in (
                        "বাজার", "বাজার থেকে", "খেলাম",
                        "রাঁধলাম")}:
                _homo = "মাছ"
            # Round 9 classifier / quantifier (warning only):
            # তিনজন বই -> তিনটি, দুইটি ছেলে -> দুইজন,
            # প্রতিটি ছাত্ররা -> ছাত্র, অনেকগুলো মানুষেরা
            # -> মানুষ.
            _num_stem = None
            for _num in ("এক", "দুই", "তিন", "চার", "পাঁচ",
                         "ছয়", "সাত", "আট", "নয়", "দশ",
                         "কয়", "কত", "কয়েক"):
                _num = _norm_bn(_num)
                if nw in (_num + _norm_bn("জন"),
                          _num + _norm_bn("টি"),
                          _num + _norm_bn("টা"),
                          _num + _norm_bn("খানা"),
                          _num + _norm_bn("খানি")):
                    _num_stem = _num
                    break
            if _num_stem and _nxt_forms & {_norm_bn(x) for x in (
                    "বই", "খাতা", "কলম", "কাগজ", "চেয়ার",
                    "টেবিল", "গাড়ি", "বাড়ি", "ফোন", "ছবি",
                    "গল্প", "কবিতা", "প্রশ্ন", "উত্তর", "জিনিস",
                    "জামা", "শাড়ি", "ফল", "আম", "কলা",
                    "আপেল", "কম্পিউটার", "গরু", "কুকুর",
                    "বিড়াল", "পাখি", "মাছ", "হাতি", "ঘোড়া",
                    "ছাগল", "ভেড়া", "মুরগি", "হাঁস", "গাছ",
                    "নদী", "পাহাড়", "স্কুল", "হাসপাতাল",
                    "রাস্তা", "সেতু", "দরজা", "জানালা",
                    "ঘড়ি", "চাবি", "খাতা", "কলম",
                    "মোবাইল", "সাইকেল", "নৌকা")} and \
                    nw.endswith(_norm_bn("জন")):
                _homo = _num_stem + _norm_bn("টি")
            elif _num_stem and _num_stem != _norm_bn("এক") \
                    and _nxt_forms & {_norm_bn(x)
                    for x in (
                        "ছেলে", "মেয়ে", "মানুষ", "শিক্ষক",
                        "ছাত্র", "ছাত্রী", "শিক্ষার্থী", "লোক",
                        "মহিলা", "পুরুষ", "বন্ধু", "ভাই", "বোন",
                        "ডাক্তার", "কৃষক", "শ্রমিক", "খেলোয়াড়",
                        "গায়ক", "লেখক", "কবি", "নারী", "শিশু",
                        "বৃদ্ধ", "অতিথি", "রোগী", "যাত্রী",
                        "কর্মী", "সদস্য", "নাগরিক", "প্রার্থী",
                        "বিজয়ী", "রাজা", "রানী")} and (
                    nw.endswith(_norm_bn("টা"))
                    or nw.endswith(_norm_bn("খানা"))
                    or nw.endswith(_norm_bn("খানি"))):
                # দুইজন -> প্রমিত দুজন (round 20)
                _homo = (_norm_bn("দুজন")
                         if _num_stem == _norm_bn("দুই")
                         else _num_stem + _norm_bn("জন"))
            if nw in {_norm_bn(x) for x in (
                    "প্রতিটি", "প্রত্যেকটি", "অনেকগুলো",
                    "অনেকগুলি", "প্রত্যেক", "সব", "অনেক",
                    "বহু", "প্রতি")} and nxt is not None and \
                    nxt[3] == "bn":
                _plural = _nxt_bn
                _stem = None
                _cand = []
                if _plural.endswith(_norm_bn("েরা")) and \
                        len(_plural) > 4:
                    _cand.append(_plural[:-len(_norm_bn("েরা"))])
                if _plural.endswith(_norm_bn("রা")) and \
                        len(_plural) > 3:
                    _cand.append(_plural[:-len(_norm_bn("রা"))])
                _person = {_norm_bn(x) for x in (
                    "শিক্ষক", "মানুষ", "লোক", "ছাত্র", "ছাত্রী",
                    "শিক্ষার্থী", "মহিলা", "পুরুষ", "বন্ধু",
                    "ডাক্তার", "কৃষক", "শ্রমিক", "খেলোয়াড়",
                    "গায়ক", "লেখক", "কবি", "নারী", "শিশু",
                    "অতিথি", "রোগী", "যাত্রী", "কর্মী",
                    "সদস্য", "নাগরিক", "রাজা", "রানী")}
                for _c in _cand:
                    if _c in _person:
                        _stem = _c
                        break
                if _stem is None:
                    for _c in reversed(_cand):
                        if bn_checker is not None and \
                                bn_checker.known(_c):
                            _stem = _c
                            break
                if _stem and bn_checker is not None and \
                        bn_checker.known(_stem):
                    issues.append(_issue(
                        nxt[1], nxt[2], nxt[0], "grammar", "bn",
                        [_stem], severity="warning",
                        explanation="নির্দেশকের পর বহুবচন "
                                    "লাগে না।"))
            # Possessive + কে: আমারকে->আমাকে, তোমারকে->
            # তোমাকে, তারকে->তাকে (তাদেরকে/আমাদেরকে are
            # accepted, left alone).
            if nw in {_norm_bn(x) for x in (
                    "আমারকে", "তোমারকে", "তারকে", "ওরকে",
                    "এরকে", "তাঁরকে")}:
                _poss = {"আমারকে": "আমাকে",
                         "তোমারকে": "তোমাকে", "তারকে": "তাকে",
                         "ওরকে": "ওকে", "এরকে": "একে",
                         "তাঁরকে": "তাঁকে"}[w]
                _exist = [i for i in issues if i.start == start]
                if _exist:
                    _exist[0].suggestions.insert(
                        0, _norm_bn(_poss))
                else:
                    issues.append(_issue(
                        start, end, w, "grammar", "bn",
                        [_norm_bn(_poss)], severity="warning",
                        explanation="সর্বনামের কর্মকারকে ‘র’ "
                                    "থাকে না।"))
            if _homo:
                _exist = [i for i in issues if i.start == start]
                if _exist:
                    # Context slot beats word-level pattern
                    # ranking (কাচের গ্লাস -> কাঁচের, not কাছের).
                    _fix = _norm_bn(_homo)
                    if _fix in _exist[0].suggestions:
                        _exist[0].suggestions.remove(_fix)
                    _exist[0].suggestions.insert(0, _fix)
                else:
                    issues.append(_issue(
                        start, end, w, "homophone", "bn",
                        [_norm_bn(_homo)], severity="warning",
                        explanation="এই জায়গায় অন্য শব্দটি "
                                    "বসবে মনে হচ্ছে।"))
            continue

        # --- English rules -------------------------------------------
        # Standalone i -> I (not i.e. / Sher-i-Kashmir)
        if w == "i" and text[start - 1:start] not in (".", "-") \
                and text[end:end + 1] not in (".", "-"):
            issues.append(_issue(start, end, w, "capitalization",
                                 "en", ["I"]))
            continue
        # Contraction missing apostrophe
        if low in EN_CONTRACTIONS and "'" not in w:
            sug = EN_CONTRACTIONS[low]
            if w[:1].isupper():
                sug = sug[:1].upper() + sug[1:]
            issues.append(_issue(start, end, w, "contraction",
                                 "en", [sug]))
            continue
        # Known misspellings + orthographic patterns (round 6):
        # -yness -> -iness, double-consonant -ing stems.
        if low in EN_KNOWN_MISSPELLINGS:
            _sug = EN_KNOWN_MISSPELLINGS[low]
            if w[:1].isupper():
                _sug = _sug.capitalize()
            issues.append(_issue(start, end, w, "spelling", "en",
                                 [_sug]))
            continue
        if low.endswith("yness") and len(low) > 6:
            issues.append(_issue(
                start, end, w, "spelling", "en",
                [low[:-5] + "iness"]))
            continue
        if low in EN_JOINED_WORDS:
            _sug = EN_JOINED_WORDS[low]
            if w[:1].isupper():
                _sug = _sug[:1].upper() + _sug[1:]
            issues.append(_issue(start, end, w, "spelling", "en",
                                 [_sug]))
            continue
        # Homograph context: lam (flee) in animal/field slot,
        # nee (born) in body slot -> lamb/knee. Warning only.
        _en_lows = [t[0].lower() for t in tokens]
        if low == "lam" and any(x in _en_lows for x in (
                "field", "farm", "sheep", "grass", "goat")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["lamb"],
                                 severity="warning"))
            continue
        # Irregular verb + regular -ed: goed/buyed/teached/
        # runned/sitted -> went/bought/taught/ran/sat. The
        # stem must be a known irregular verb whose real past
        # is not the regular -ed form (walked/played safe).
        if low.endswith("ed") and len(low) > 3 and not (
                # seed/deed-type known words are nouns, not
                # see+ed (round 12 raw-FP audit).
                en_checker is not None
                and en_checker._root_known(low)):
            _stems = [low[:-2], low[:-1]]
            if len(low) > 4 and low[-3] == low[-4]:
                _stems.append(low[:-3])
            for _stem in _stems:
                if _stem in EN_PAST and \
                        EN_PAST[_stem] != low and \
                        _en_past_of(_stem) != low:
                    _sug = EN_PAST[_stem]
                    if w[:1].isupper():
                        _sug = _sug.capitalize()
                    issues.append(_issue(
                        start, end, w, "tense", "en", [_sug]))
                    break
            else:
                _stem = None
            if _stem is not None and _stem in EN_PAST:
                continue
        if low == "nee" and any(x in _en_lows for x in (
                "hurt", "pain", "bent", "injured", "broken")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["knee"],
                                 severity="warning"))
            continue
        _en_reps = _en_pattern_repairs(low, en_checker) \
            if en_checker is not None else []
        if _en_reps:
            _sugs = [r.capitalize() if w[:1].isupper() else r
                     for r in _en_reps[:3]]
            issues.append(_issue(
                start, end, w, "spelling", "en", _sugs,
                severity="warning" if w[:1].isupper()
                else "error",
                explanation="বানানের নিয়ম অনুযায়ী এই রূপটি "
                            "শুদ্ধ নয়।"))
            continue
        # Proper noun capitalization
        if low in EN_PROPER and w == low:
            issues.append(_issue(start, end, w, "capitalization",
                                 "en", [EN_PROPER[low]]))
        # Sentence-start capitalization (guard: abbreviation "e.g. x",
        # single-letter previous token, or previous char is a digit)
        if w[:1].islower() and len(w) > 1:
            before = text[:start].rstrip()
            after_end = bool(before) and before[-1] in ".!?।"
            abbrev = prev is not None and len(prev[0]) == 1
            if after_end and not abbrev:
                issues.append(_issue(
                    start, end, w, "capitalization", "en",
                    [w[:1].upper() + w[1:]]))
        if low in EN_UNCOUNTABLE:
            issues.append(_issue(
                start, end, w, "uncountable", "en",
                [(EN_UNCOUNTABLE[low].capitalize()
                  if w[:1].isupper() else EN_UNCOUNTABLE[low])]))
        if low == "for" and re.match(
                r"\s+(19|20)\d\d\b", text[end:end + 8]):
            issues.append(_issue(
                start, end, w, "preposition", "en",
                ["Since" if w[:1].isupper() else "since"],
                severity="warning"))
        # Last-token rules (round 6): room quite -> quiet at
        # sentence end; from + year after perfect -> since
        # (digits are not tokens, so from can be last).
        if low == "quite" and prev is not None and \
                prev[0].lower() in (
                    "room", "class", "library", "house", "place",
                    "village", "town", "garden", "office"):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["quiet"],
                                 severity="warning"))
        if low == "from" and any(
                t[0].lower() in ("have", "has", "had", "been")
                for t in tokens[max(0, idx - 4):idx]) and \
                re.match(r"\s+(19|20)\d\d\b",
                         text[end:end + 8]):
            issues.append(_issue(
                start, end, w, "preposition", "en",
                ["Since" if w[:1].isupper() else "since"],
                severity="warning"))
        _plow = prev[0].lower() if prev else ""
        nlow = nxt[0].lower() if nxt else ""
        # --- Homophones / ESL, round 8 (slot-guarded) ---
        # (typed, fix, prev-words, next-words); warning when
        # the typed word is a real word in another slot.
        for _typed, _fix, _prevs, _nexts in (
                ("complement", "compliment",
                 ("nice", "good", "great", "lovely", "kind"),
                 ("on", "about", "for", "")),
                ("stationery", "stationary",
                 ("remained", "remain", "remains", "stayed",
                  "stood"), ()),
                ("desert", "dessert",
                 ("ate", "eat", "eats", "eating", "had",
                  "a", "the", "some"),
                 ()),
                ("breathe", "breath",
                 ("deep", "a", "the", "one", "last"), ()),
                ("breath", "breathe",
                 ("will", "can", "could", "to", "must",
                  "should"), ()),
                ("whether", "weather", ("the",),
                 ("is", "was", "changed", "seems")),
                ("plain", "plane", (),
                 ("landed", "flew", "took", "crashed",
                  "arrived")),
                ("sale", "sail", ("will", "to", "can", "must"),
                 ()),
                ("pair", "pear", ("eat", "ate", "eats"), ()),
                ("their", "there", ("over",), ()),
                ("capitol", "capital", (), ("of",)),
                ("kat", "cat", ("the", "a", "my"), ())):
            if low == _typed and (not _prevs
                                  or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    not (low == "pair" and nlow == "of") and \
                    not (low == "desert" and _plow in (
                        "a", "the", "some") and not any(
                        x in _en_lows for x in (
                            "eat", "ate", "lunch", "dinner",
                            "food", "sweet"))) and \
                    not (low == "kat" and not any(
                        x in _en_lows for x in (
                            "sleeping", "mat", "dog", "milk"))):
                issues.append(_issue(
                    start, end, w, "homophone", "en",
                    [(_fix.capitalize() if w[:1].isupper() else _fix)], severity="warning"))
        # --- Round 9 homophones (slot-guarded, warning) ---
        # (typed, fix, prev-words, next-words, sentence-words):
        # every non-empty guard must match, so the correct
        # member in its own slot (altar in a temple, a hoard
        # of gold, the main road) is never flagged.
        _sent_en = set(_en_lows)
        for _typed, _fix, _prevs, _nexts, _sent in (
                ("altar", "alter",
                 ("please", "to", "will", "can", "could",
                  "must", "should", "may"), (), ()),
                ("allowed", "aloud",
                 ("read", "reads", "reading", "speak",
                  "speaks", "speaking", "say", "says",
                  "sing", "sang"), (), ()),
                ("allowed", "aloud",
                 ("poem", "story", "book", "text",
                  "passage", "letter"), ("to",), ()),
                ("bear", "bare", (),
                 ("feet", "foot", "head", "hands", "arms",
                  "legs", "skin"), ()),
                ("break", "brake", ("the", "a", "press",
                                    "pressed", "hit"), (),
                 ("car", "stop", "pedal", "failed",
                  "bicycle", "vehicle", "cycle")),
                ("censor", "sensor",
                 ("motion", "smoke", "heat", "light",
                  "temperature"),
                 ("detected", "detects", "turns", "senses"),
                 ()),
                ("serial", "cereal",
                 ("eat", "eats", "ate", "a", "the",
                  "some"), (),
                 ("breakfast", "milk", "eat", "eating",
                  "bowl")),
                ("serial", "cereal", (), ("with", "for"),
                 ("breakfast", "milk", "bowl")),
                ("course", "coarse",
                 ("feels", "felt", "sounded", "sounds",
                  "looks", "seems"), (), ()),
                ("counsel", "council",
                 ("city", "village", "town", "local"),
                 ("passed", "met", "decided", "meets"), ()),
                ("council", "counsel",
                 ("seek", "take", "get", "ask", "good",
                  "legal"), (), ()),
                ("dual", "duel", ("a", "the"), (),
                 ("fought", "fight", "planned", "dawn")),
                ("eminent", "imminent",
                 ("is", "was", "are", "were", "seems"), (),
                 ()),
                ("envelop", "envelope", ("an", "the", "a"),
                 (), ("letter", "seal", "posting", "mail")),
                ("flare", "flair",
                 ("a", "special", "her", "his"), (),
                 ("design", "cooking", "style", "fashion",
                  "art", "music", "language", "words")),
                ("foreword", "forward",
                 ("move", "step", "go", "walk", "come",
                  "look", "went", "came"), (), ()),
                ("grate", "great", (),
                 ("job", "singer", "man", "woman", "day",
                  "idea", "success", "player", "teacher",
                  "book", "film", "story", "help", "news",
                  "work", "effort", "result", "artist",
                  "writer", "leader", "opportunity",
                  "deal", "amount", "number", "many"), ()),
                ("hale", "hail", (),
                 ("fell", "damaged", "storm"), ()),
                ("heel", "heal",
                 ("will", "can", "could", "to", "must",
                  "should", "wounds", "cut"), (), ()),
                ("hoard", "horde", (), ("of",),
                 ("fans", "children", "people", "crowd",
                  "students", "guests")),
                ("incite", "insight",
                 ("gives", "give", "gain", "gains", "get",
                  "gets"), (), ()),
                ("not", "knot", ("a",), ("in", "at"), ()),
                ("later", "latter", ("the",), ("of",), ()),
                ("lone", "loan", (), ("from",),
                 ("bank", "repay", "year")),
                ("male", "mail", (), ("to", "box"),
                 ("house", "box", "letter", "post",
                  "send", "check")),
                ("main", "mane",
                 ("its", "his", "her", "long"), (),
                 ("lion", "horse")),
                ("marshal", "martial", (),
                 ("arts", "law"), ()),
                ("meddle", "medal",
                 ("gold", "silver", "bronze"), (), ()),
                ("minor", "miner", (), (),
                 ("dug", "coal", "underground", "mine")),
                ("mussel", "muscle",
                 ("builds", "build", "arm", "leg"), (), ()),
                ("patients", "patience", ("have", "has"),
                 ("and", "is"), ()),
                ("peace", "piece", ("a",), ("of",),
                 ("cake", "land", "bread", "paper",
                  "pie", "cloth", "wood", "meat",
                  "fruit")),
                ("peer", "pier", ("the",), (),
                 ("boats", "boat", "fishermen", "fishing",
                  "ship", "ships")),
                ("pore", "pour", (),
                 ("water", "tea", "milk", "the", "it",
                  "coffee", "juice"), ()),
                ("presents", "presence", (), (),
                 ("calmed", "important", "felt",
                  "matters")),
                ("prophet", "profit", ("a", "the"), (),
                 ("made", "earned", "shop", "company")),
                ("reign", "rain", ("heavy",),
                 ("fell", "water", "flooded"), ()),
                ("rap", "wrap", (),
                 ("the", "it", "a", "gift"), ()),
                ("reel", "real", (),
                 ("diamond", "or", "fake"), ()),
                ("residents", "residence", (),
                 ("is", "was"), ()),
                ("ring", "wring", (), ("the", "out"),
                 ("wet", "dry", "towel", "cloth")),
                ("roll", "role",
                 ("the", "his", "her", "small", "main",
                  "important"), ("of", "in"),
                 ("queen", "king", "play", "film",
                  "hero", "heroine", "actor", "actress",
                  "teacher", "leader")),
                ("root", "route", (), ("to", "home"), ()),
                ("seam", "seem",
                 ("you", "they", "he", "she", "it", "we",
                  "i"),
                 ("tired", "happy", "sad", "ready", "ill",
                  "sick", "angry", "pleased", "worried",
                  "sure", "certain", "better", "worse",
                  "fine", "good", "bad", "young", "old",
                  "strong", "weak", "to"), ()),
                ("sheer", "shear", (), ("the",),
                 ("sheep", "wool")),
                ("soar", "sore",
                 ("is", "are", "was", "were", "feel",
                  "feels", "felt"), (), ()),
                ("some", "sum", ("the",),
                 ("of", "total"), ()),
                ("stares", "stairs", ("the",), (),
                 ("climb", "rail", "hold", "step",
                  "steps", "carefully")),
                ("stake", "steak", (), (),
                 ("eat", "grill", "dinner", "rice",
                  "lunch")),
                ("strait", "straight", (), ("line",), ()),
                ("strait", "straight", ("back", "keep"),
                 (), ()),
                ("tail", "tale", ("a", "the"), ("about",),
                 ()),
                ("tail", "tale", ("a", "the"), (),
                 ("tell", "famous", "story")),
                ("taut", "taught",
                 ("she", "he", "they", "we", "i"),
                 ("us", "his", "her", "me", "them",
                  "him"), ()),
                ("threw", "through",
                 ("walk", "came", "light", "went", "go",
                  "pass", "passed", "come"),
                 ("the", "a", "my", "your"), ()),
                ("tide", "tied",
                 ("he", "she", "they", "we", "i"),
                 ("her", "his", "the", "a", "my"), ()),
                ("tow", "toe",
                 ("my", "his", "her", "your"),
                 ("hurts", "on", "is", "was"), ()),
                ("vale", "veil", (), (),
                 ("wore", "wedding", "covered", "face",
                  "bride", "white")),
                ("waste", "waist",
                 ("your", "his", "her", "my"), (),
                 ("belt", "measure", "inches", "around",
                  "tie")),
                ("wait", "weight", ("your", "the", "lose"),
                 (), ("kilograms", "loss", "lose",
                      "measure", "kg")),
                ("wave", "waive", (), ("the",),
                 ("fee", "charge", "fine", "penalty")),
                ("witch", "which", (),
                 ("book", "way", "one"), ()),
                ("wine", "whine", (),
                 ("about", "when"), ()),
                ("yoke", "yolk", ("egg",), (), ()),
                ("yoke", "yolk", (), ("of", "is"),
                 ("egg",))):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) and \
                    _fix not in _sent_en and \
                    not any(i.start == start
                            for i in issues):
                # Sentence-start imperative slots only:
                # rap/ring/shear/witch mid-sentence are
                # usually the correct word.
                if _typed in ("rap", "ring", "sheer",
                              "witch") and idx != 0:
                    continue
                # patients: have patients (hospital) is
                # correct; only have+and / sentence-start
                # patients+is is the patience slot.
                if _typed == "patients" and not (
                        (_plow in ("have", "has")
                         and nlow == "and")
                        or (idx == 0 and nlow == "is")):
                    continue
                # censor: prev guard OR next guard suffices
                # (motion censor turns / a censor detected).
                issues.append(_issue(
                    start, end, w, "homophone", "en",
                    [(_fix.capitalize()
                      if w[:1].isupper() else _fix)],
                    severity="warning"))
        # censor with only one side guarded (see table note):
        if low == "censor" and (
                _plow in ("motion", "smoke", "heat",
                          "light", "temperature")
                or nlow in ("detected", "detects",
                            "turns", "senses")) and \
                not any(i.start == start for i in issues):
            issues.append(_issue(
                start, end, w, "homophone", "en",
                [("Sensor" if w[:1].isupper()
                  else "sensor")], severity="warning"))
        # reign: heavy reign / reign fell / reign water
        if low == "reign" and (
                _plow == "heavy"
                or nlow in ("fell", "water", "flooded")) \
                and not any(i.start == start
                            for i in issues):
            issues.append(_issue(
                start, end, w, "homophone", "en",
                [("Rain" if w[:1].isupper() else "rain")],
                severity="warning"))
        # lone: a lone from the bank / repay the lone
        if low == "lone" and (
                nlow == "from"
                or _plow in ("repay", "the", "a")
                and _sent_en & {"bank", "repay", "year"}) \
                and not any(i.start == start
                            for i in issues):
            issues.append(_issue(
                start, end, w, "homophone", "en",
                ["loan"], severity="warning"))
        # --- Round 10 homophones (slot-guarded, warning) ---
        # Unseen pairs: scene/seen, sole/soul, suite/sweet,
        # team/teem, throne/thrown, vain/vein and the rest of
        # this table. Every non-empty guard must match, so the
        # correct member in its own slot is never flagged.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ("scene", "seen", ("have", "has", "had"), (), ("film", "movie", "before", "it", "this")),
                ("seen", "scene", ("the", "a", "this", "that"), ("was", "is", "looks", "seemed"), ()),
                ("sole", "soul", ("his", "her", "my", "your", "their"), ("is", "was"), ("peace", "heart", "god", "pray")),
                ("soul", "sole", ("the",), ("of",), ("shoe", "foot", "feet")),
                ("suite", "sweet", ("too", "very", "so"), (), ("tea", "taste", "sugar", "cake", "coffee")),
                ("sweet", "suite", ("a", "the"), ("at", "in"), ("hotel", "room", "booked", "book")),
                ("team", "teem", ("fish", "birds", "people", "insects"), ("in", "with"), ()),
                ("teem", "team", ("our", "the", "my", "their", "his", "her"), ("won", "plays", "played", "is", "lost"), ()),
                ("throne", "thrown", ("was", "were", "been", "got"), ("from", "off", "down"), ()),
                ("thrown", "throne", ("his", "her", "the"), (), ("king", "queen", "sat", "sit")),
                ("vain", "vein", ("a", "the"), (), ("blood", "arm", "leg", "through", "flows")),
                ("vein", "vain", ("too", "very", "so"), (), ("looks", "beauty", "proud", "about")),
                ("berry", "bury", ("please", "to", "will", "must"), ("the", "it", "him", "her", "them"), ()),
                ("bury", "berry", ("a", "the", "red", "sweet"), (), ("ate", "eat", "fruit", "eats")),
                ("cell", "sell", ("please", "to", "will", "can", "must"), ("this", "it", "the", "my"), ()),
                ("sell", "cell", ("prison", "a", "the"), (), ("prison", "jail", "prisoner")),
                ("cent", "scent", ("sweet", "a", "the"), (), ("flower", "smell", "perfume", "rose")),
                ("scent", "sent", ("i", "he", "she", "we", "they", "you"), ("a", "the", "it", "letter", "email"), ()),
                ("chord", "cord", ("a", "the"), (), ("tie", "rope", "bind", "tied")),
                ("cord", "chord", ("a", "the"), (), ("guitar", "piano", "music", "play", "plays")),
                ("dear", "deer", ("a", "the"), ("ran", "lives", "ate", "jumped", "runs"), ()),
                ("deer", "dear", ("my", "his", "her", "your", "our"), ("friend", "mother", "father", "sister", "brother"), ()),
                ("due", "dew", ("with", "the"), (), ("grass", "morning", "wet", "leaves")),
                ("dew", "due", ("is", "are", "was"), ("tomorrow", "today", "soon", "now"), ()),
                ("die", "dye", ("will", "to", "can", "must"), ("her", "his", "the", "my", "it"), ("hair", "cloth", "dress", "shirt")),
                ("dye", "die", ("plants", "they", "he", "she", "it", "fish"), ("without", "in", "from"), ()),
                ("fair", "fare", ("bus", "train"), ("is", "was"), ("bus", "train", "ticket")),
                ("fare", "fair", ("not", "is"), ("to",), ("cheat", "unfair", "justice", "just")),
                ("feat", "feet", ("my", "his", "her", "your", "the"), ("hurt", "hurts", "ache", "aches"), ()),
                ("feet", "feat", ("great", "a", "the", "big"), ("of",), ()),
                ("flee", "flea", ("a", "the"), (), ("dog", "cat", "itch")),
                ("flea", "flee", ("to", "had", "must", "will"), ("from", "away"), ()),
                ("forth", "fourth", ("finished", "came", "was", "stood"), ("in",), ("race", "position", "class", "exam")),
                ("fourth", "forth", ("step", "go", "come"), ("and", "out"), ()),
                ("foul", "fowl", ("a", "the"), (), ("chicken", "duck", "bird", "hen")),
                ("fowl", "foul", ("a", "the", "that"), ("smell", "language", "mood", "taste"), ()),
                ("gait", "gate", ("the", "a"), (), ("open", "close", "door", "opened", "closed")),
                ("gate", "gait", ("slow", "fast", "his", "her"), (), ("walks", "walk", "walking")),
                ("groan", "grown", ("has", "have", "had"), ("tall", "up", "old", "big"), ()),
                ("grown", "groan", ("a", "the"), ("of",), ()),
                ("hair", "hare", ("a", "the"), ("ran", "jumped", "lives", "runs"), ()),
                ("hare", "hair", ("long",), (), ("she", "long", "comb", "cut", "her")),
                ("hear", "here", ("come", "sit", "stay"), ("please", "now"), ()),
                ("here", "hear", ("can", "could"), ("the", "a", "it"), ()),
                ("hole", "whole", ("the", "a"), ("cake", "story", "world", "truth", "day", "book"), ()),
                ("whole", "hole", ("a", "the"), ("in",), ()),
                ("idle", "idol", ("an", "the", "a"), (), ("worship", "temple", "god", "pray")),
                ("idol", "idle", ("is", "are", "was"), ("and", "at", "home"), ()),
                ("knight", "night", ("at", "last", "good"), (), ("slept", "sleep", "dark", "bed")),
                ("night", "knight", ("the", "a"), ("rode", "fought", "wore", "rides"), ()),
                ("led", "lead", ("of",), (), ("pipe", "metal", "made", "pencil")),
                ("lessen", "lesson", ("your", "the", "a", "my"), ("well", "today", "now"), ()),
                ("lesson", "lessen", ("will", "can", "to", "must"), ("your", "the", "pain", "his", "her"), ()),
                ("made", "maid", ("the", "a", "our"), ("cleaned", "came", "cooked", "cleans"), ()),
                ("maid", "made", ("she", "he", "they", "i", "we", "you"), ("a", "the", "it", "cake"), ()),
                ("meat", "meet", ("to", "nice"), ("you", "him", "her", "them", "me"), ()),
                ("meet", "meat", ("ate", "eat", "eats", "eating"), ("for", "at"), ()),
                ("might", "mite", ("a", "the"), ("is", "was"), ("insect", "tiny", "small")),
                ("mite", "might", ("his", "her", "my", "your"), (), ("lifted", "strength", "force", "lift")),
                ("missed", "mist", ("thick", "the"), ("in",), ("morning", "fog", "thick")),
                ("mist", "missed", ("i", "he", "she", "we", "they", "you"), ("the", "a", "my"), ()),
                ("morning", "mourning", ("is", "are", "was"), ("her", "his", "their", "the"), ()),
                ("mourning", "morning", ("good", "this", "every"), ("to", "everyone", "all"), ()),
                ("naval", "navel", ("his", "her", "my", "your", "the"), (), ("pain", "stomach", "near", "hurts")),
                ("navel", "naval", ("the", "a"), ("officer", "base", "ship", "battle"), ()),
                ("none", "nun", ("a", "the"), ("lives", "is", "was", "lived"), ()),
                ("one", "won", ("team", "we", "they", "he", "she", "i"), ("the", "a"), ("match", "prize", "game", "cup")),
                ("won", "one", ("only", "the"), ("student", "man", "day", "book", "boy", "girl"), ()),
                ("peak", "peek", ("a", "the"), ("inside", "into"), ()),
                ("peak", "peek", ("a", "the"), ("at",),
                 ("keyhole", "door", "window", "room", "letter",
                  "note", "screen")),
                ("peek", "peak", ("the", "a"), ("of",), ("hill", "mountain", "climbed", "top")),
                ("pray", "prey", ("its", "the", "his", "her"), (), ("lion", "hunts", "hunter", "tiger", "cat")),
                ("prey", "pray", ("us", "let", "to"), ("together", "now", "for"), ()),
                ("principle", "principal", ("the", "our", "a"), ("of",), ("school", "college", "madrasa")),
                ("principal", "principle", ("good", "a", "the", "great"), (), ("honesty", "value", "values", "rule", "moral")),
                ("rain", "rein", ("the", "hold"), ("of",), ("horse",)),
                ("road", "rode", ("he", "she", "they", "i", "we", "you"), ("a", "the", "his", "her"), ("bicycle", "horse", "bike", "cycle")),
                ("rode", "road", ("this", "the", "that"), ("leads", "goes", "is", "was"), ()),
                ("sail", "sale", ("big", "the", "a", "great"), ("today", "on", "now"), ("shop", "price", "buy", "market")),
                ("so", "sew", ("please", "to", "can", "will"), ("this", "the", "a", "button"), ()),
                ("sew", "sow", ("farmers", "to", "will", "they", "we"), ("seeds", "seed", "crops", "rice"), ()),
                ("sow", "so", ("am", "is", "are", "was"), ("tired", "happy", "sad", "very", "hungry"), ()),
                ("shoo", "shoe", ("your", "my", "his", "her", "the"), (), ("wear", "foot", "feet", "wore")),
                ("shoe", "shoo", ("please", "to"), ("the", "away"), ("cat", "dog", "flies", "birds")),
                ("shore", "sure", ("am", "is", "are"), ("he", "she", "it", "i", "they", "you"), ()),
                ("sure", "shore", ("the", "a", "along"), (), ("walked", "sea", "river", "beach", "walk")),
                ("side", "sighed", ("he", "she", "i", "they", "we"), ("with", "in"), ("relief", "pain", "tired")),
                ("sighed", "side", ("my", "his", "her", "by"), (), ("sit", "by", "sat", "stand")),
                ("sine", "sign", ("the", "a"), ("on", "in"), ("door", "read", "board", "wall")),
                ("son", "sun", ("the", "a"), ("rises", "sets", "shines", "rose"), ()),
                ("sun", "son", ("my", "his", "her", "your"), ("is", "was"), ("years", "old", "ten", "age")),
                ("steal", "steel", ("of",), (), ("bridge", "metal", "iron", "made", "knife")),
                ("steel", "steal", ("not", "to", "never"), ("other", "things", "money", "anything"), ()),
                ("vial", "vile", ("the", "a", "that"), ("smell", "language", "taste"), ()),
                ("where", "wear", (), ("your", "my", "a", "the"), ("coat", "clothes", "hat", "dress", "shirt")),
                ("ware", "where", ("know", "ask", "knows"), ("he", "she", "it", "they", "i", "you"), ()),
                ("where", "ware", ("kitchen", "the"), (), ("shop", "sells", "goods", "sell")),
                ("week", "weak", ("feel", "feels", "is", "felt"), ("today", "now", "after"), ()),
                ("weak", "week", ("next", "last", "this", "every"), ("we", "i", "he", "she", "the", "is"), ()),
                ("wood", "would", ("i", "we", "he", "she", "they", "you"), ("like", "love", "be", "go", "come"), ()),
                ("would", "wood", ("of",), (), ("table", "made", "wooden", "chair", "door")),
                ("bail", "bale", ("a", "the"), ("of",), ("hay", "straw")),
                ("bale", "bail", ("granted", "the"), (), ("court", "granted", "jail", "judge")),
                ("ball", "bawl", ("to", "began", "started"), ("loudly", "out"), ("baby", "cried", "cry")),
                ("bawl", "ball", ("the", "a"), (), ("kick", "play", "game", "played")),
                ("band", "banned", ("is", "are", "was"), ("here", "in", "there"), ("smoking", "parking")),
                ("banned", "band", ("our", "the", "a", "music"), ("won", "played", "plays", "sang"), ()),
                ("bard", "barred", ("was", "were", "is"), ("shut", "closed", "from"), ()),
                ("barred", "bard", ("the", "a"), ("wrote", "sang", "poet", "writes"), ()),
                ("base", "bass", ("the", "a"), ("guitar", "player"), ()),
                ("bass", "base", ("the", "a"), ("of",), ("building", "strong", "foundation", "tower")),
                ("beech", "beach", ("the", "a", "at"), (), ("swam", "sea", "sand", "swim", "waves")),
                ("beach", "beech", ("a", "the"), ("tree", "wood", "trees"), ()),
                ("bean", "been", ("have", "has", "had"), ("to", "in", "there"), ()),
                ("been", "bean", ("this", "the", "a"), ("is", "was"), ("green", "fresh", "vegetable")),
                ("beat", "beet", ("cooked", "eat", "ate", "cooks"), ("for", "with"), ("lunch", "dinner", "vegetable")),
                ("beet", "beat", ("team", "we", "they", "he", "she"), ("them", "us", "him", "her"), ()),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix10 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist10 = [i for i in issues
                            if i.start == start]
                if _exist10:
                    if _fix10 in _exist10[0].suggestions:
                        _exist10[0].suggestions.remove(_fix10)
                    _exist10[0].suggestions.insert(0, _fix10)
                else:
                    issues.append(_issue(
                        start, end, w, "homophone", "en",
                        [_fix10], severity="warning"))
        # --- Round 11 confusables (slot-guarded, warning) ----
        # affect/effect, accept/except, advice/advise,
        # loose/lose, quiet/quite/quit, than/then and pairs.
        # Every non-empty guard must match; the correct member
        # in its own slot is never flagged.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ("affects", "effects", ("side",), (), ()),
                ("affects", "effects", (), ("of",), ()),
                ("affect", "effect", ("the", "its", "his", "her",
                 "their", "my", "your", "our", "this", "that",
                 "an", "no", "any", "adverse", "positive",
                 "negative"), ("of", "on", "was", "is"), ()),
                ("effects", "affects", (),
                 ("everyone", "everybody", "me", "you", "him",
                  "her", "us", "them", "it", "people",
                  "students", "children", "health", "sleep",
                  "work", "life", "all", "many", "the", "my",
                  "your", "his", "their", "our"), ()),
                ("effected", "affected", (),
                 ("our", "my", "your", "his", "her", "their",
                  "the", "me", "him", "us", "them", "it"), ()),
                ("effect", "affect",
                 ("will", "would", "can", "could", "may",
                  "might", "must", "should", "to"),
                 ("your", "my", "his", "her", "their", "our",
                  "the", "this", "that", "me", "him", "us",
                  "them", "it", "everyone", "people"), ()),
                ("accept", "except",
                 ("everyone", "everybody", "all", "anyone",
                  "anybody", "nobody", "someone", "somebody",
                  "none", "everything", "anything"), (), ()),
                ("except", "accept",
                 ("please", "will", "would", "can", "could",
                  "shall", "should", "must", "to", "gladly",
                  "happily"),
                 ("my", "your", "his", "her", "their", "our",
                  "the", "this", "that", "an", "a", "it"), ()),
                ("excepted", "accepted", (),
                 ("the", "my", "your", "his", "her", "our",
                  "their", "this", "that", "an", "a"),
                 ("offer", "invitation", "gift", "apology",
                  "proposal", "job", "award")),
                ("advise", "advice",
                 ("of", "your", "my", "his", "her", "their",
                  "our", "the", "this", "that", "some", "good",
                  "useful", "medical", "legal"), (), ()),
                ("advice", "advise",
                 ("please", "will", "would", "can", "could",
                  "should", "must", "to"),
                 ("me", "you", "him", "her", "us", "them",
                  "people", "students"), ()),
                ("loosing", "losing", (),
                 ("weight", "money", "time", "hope", "control",
                  "interest", "patience", "focus", "faith",
                  "ground", "speed", "hair"), ()),
                ("lose", "loose",
                 ("is", "are", "was", "were", "be", "feels",
                  "feel", "too", "very", "so", "a", "an",
                  "the", "this", "that", "my", "your", "his",
                  "her", "their", "our"), (), ()),
                ("loose", "lose",
                 ("not", "never", "might", "may", "could",
                  "will", "would", "can", "should", "must",
                  "to", "don't", "dont"),
                 ("your", "my", "his", "her", "their", "our",
                  "the", "this", "that", "it", "money",
                  "weight", "time", "hope", "control"), ()),
                ("quite", "quit", ("to",),
                 ("smoking", "drinking", "job", "work",
                  "school", "playing"), ()),
                ("quite", "quiet",
                 ("be", "is", "are", "was", "were", "keep",
                  "stay", "remained", "remains", "please"),
                 ("in", "and", "please", "now", "here",
                  "there", ""), ()),
                ("quiet", "quite", ("is", "are", "was", "were",
                 "seems", "looks", "feels"),
                 ("hot", "cold", "good", "bad", "big", "small",
                  "happy", "sad", "tired", "busy", "easy",
                  "hard", "difficult", "interesting",
                  "beautiful", "important", "sure", "right",
                  "wrong", "ready", "well", "far", "long",
                  "short", "fast", "slow", "old", "young",
                  "new", "full", "empty", "clean", "dirty",
                  "safe", "dangerous", "serious", "funny",
                  "strange", "different", "similar"), ()),
                ("compliment", "complement",
                 ("will", "would", "can", "could", "to"),
                 ("your", "my", "his", "her", "their", "our",
                  "the", "this", "that"),
                 ("dress", "outfit", "meal", "room", "decor",
                  "colour", "color", "shirt", "saree",
                  "food", "design", "style", "look")),
                ("desert", "dessert",
                 ("for", "favourite", "favorite", "delicious",
                  "sweet", "after"), (), ()),
                ("dessert", "desert", (),
                 ("sand", "heat", "climate", "region", "area",
                  "land", "storm"),
                 ("sahara", "africa", "sand", "camel", "oasis",
                  "arabian", "thar", "gobi", "hot", "dry")),
                ("dessert", "desert",
                 ("hot", "dry", "vast", "sandy"), ("",),
                 ("sahara", "africa", "camel", "oasis",
                  "arabian", "thar", "gobi", "sand")),
                ("guerrilla", "gorilla",
                 ("a", "an", "the", "this", "that"),
                 ("at", "in", "from"),
                 ("zoo", "banana", "bananas")),
                ("passed", "past",
                 ("walked", "walk", "walks", "drove", "drive",
                  "drives", "sailed", "sail", "sails", "went",
                  "go", "goes", "ran", "run", "runs", "rode",
                  "ride", "rides", "flew", "fly", "flies",
                  "hurried", "rushed", "moved", "travelled",
                  "traveled", "came", "come", "comes", "swam",
                  "marched", "strolled", "jogged", "cycled"),
                 (), ()),
                ("past", "passed",
                 ("she", "he", "they", "we", "you", "i"),
                 ("the", "my", "your", "his", "her", "their",
                  "our", "an", "a"),
                 ("exam", "test", "exams", "tests",
                  "examination")),
                ("past", "passed", (), ("away",), ()),
                ("who's", "whose", (),
                 ("book", "coat", "car", "house", "bag",
                  "phone", "pen", "key", "keys", "idea",
                  "turn", "fault", "responsibility", "dog",
                  "cat", "child", "son", "daughter", "money",
                  "home", "room", "office", "name", "hat",
                  "shoes", "bicycle", "computer", "watch",
                  "wallet", "umbrella", "notebook", "paper",
                  "letter", "work", "job", "land", "property",
                  "voice", "face", "hand", "hands"), ()),
                ("site", "cite",
                 ("please", "to", "will", "should", "must",
                  "can", "could"),
                 ("your", "my", "the", "all", "sources",
                  "references", "source", "reference"), ()),
                ("cite", "site",
                 ("construction", "building", "work", "web",
                  "camp", "archaeological", "historical",
                  "excavation"), (), ()),
                ("cite", "site", ("the", "this", "that"),
                 ("is", "was", "has", "had"), ()),
                ("moral", "morale",
                 ("team", "worker", "workers", "staff",
                  "employee", "employees", "student",
                  "students", "company", "army", "soldier",
                  "soldiers", "public", "group", "player",
                  "players"), (), ()),
                ("morale", "moral", ("good", "a", "the", "this"),
                 (), ("story", "fable", "tale", "lesson")),
                ("personal", "personnel",
                 ("new", "army", "military", "company",
                  "security", "medical", "hired", "trained",
                  "qualified", "naval", "air", "hospital"),
                 (), ()),
                ("personnel", "personal",
                 ("my", "your", "his", "her", "their", "our",
                  "this", "that"), (), ()),
                ("personnel", "personal", (),
                 ("diary", "life", "matter", "opinion",
                  "belongings", "computer", "phone", "account",
                  "information", "details", "experience",
                  "choice", "preference", "use", "reason",
                  "reasons", "problem", "problems", "space",
                  "growth", "development", "finance",
                  "finances", "hygiene", "safety"), ()),
                ("precede", "proceed",
                 ("not", "please", "will", "can", "could",
                  "should", "must", "to", "never", "may"),
                 ("with", "to"), ()),
                ("proceed", "precede", (),
                 ("spring", "summer", "autumn", "winter",
                  "fall"), ("spring", "summer", "autumn",
                  "winter", "fall", "january", "february",
                  "march", "april", "may", "june", "july",
                  "august", "september", "october",
                  "november", "december")),
                ("bazaar", "bizarre", ("the", "a", "this", "that"),
                 ("weather", "dream", "story", "behaviour",
                  "behavior", "incident", "situation", "idea",
                  "event", "scene", "sight", "feeling",
                  "experience", "result", "accident"), ()),
                ("bizarre", "bazaar",
                 ("the", "a", "this", "that", "local", "old"),
                 ("", "in", "at", "near", "yesterday",
                  "today", "tomorrow"), ()),
                ("coarse", "course",
                 ("a", "an", "the", "this", "that", "computer",
                  "english", "language", "training", "online",
                  "short", "full", "new"),
                 ("in", "on", "of", "starts", "begins", "for",
                  "at", "will", "is"), ()),
                ("course", "coarse",
                 ("feels", "feel", "is", "looks", "seems"),
                 ("and", "rough", ""), ()),
                ("currant", "current", (),
                 ("situation", "price", "prices", "time",
                  "state", "affairs", "account", "rate",
                  "rates", "level", "trend", "events", "year",
                  "month", "system", "government", "president",
                  "address", "job", "location", "weather",
                  "news", "version", "policy", "market",
                  "demand", "supply", "status", "position",
                  "condition", "conditions", "population",
                  "generation", "crisis", "problem"), ()),
                ("imminent", "eminent", ("an", "a", "the"),
                 ("scientist", "professor", "doctor",
                  "scholar", "writer", "artist", "leader",
                  "politician", "lawyer", "physician",
                  "historian", "poet", "author", "thinker",
                  "figure", "person", "man", "woman",
                  "surgeon", "judge", "economist"), ()),
                ("envelope", "envelop",
                 ("will", "would", "can", "could", "to",
                  "must", "should"),
                 ("the", "a", "this", "that", "city", "town",
                  "village", "area", "region", "building",
                  "house", "land", "world", "valley",
                  "mountain"), ()),
                ("envelop", "envelope",
                 ("an", "a", "the", "this", "that"), (), ()),
                ("gorilla", "guerrilla", (),
                 ("fighters", "fighter", "warfare", "war",
                  "group", "groups", "attack", "attacks",
                  "forces", "leader", "leaders", "movement",
                  "tactics", "campaign"), ()),
                ("guerrilla", "gorilla",
                 ("a", "an", "the", "this", "that"),
                 ("ate", "eats", "sat", "sits", "swung",
                  "climbed", "slept", "stood", "looked",
                  "lives", "lived"), ("zoo", "banana",
                  "bananas", "tree", "jungle", "forest",
                  "animal", "animals")),
                ("lightening", "lightning", (),
                 ("struck", "flashed", "hit", "lit",
                  "flashes", "strikes"), ()),
                ("miner", "minor", (),
                 ("problem", "problems", "issue", "issues",
                  "injury", "injuries", "damage", "error",
                  "errors", "change", "changes", "difference",
                  "role", "part", "detail", "details",
                  "setback", "accident", "offence", "offense",
                  "crime", "illness", "matter", "matters",
                  "fault", "faults"), ()),
                ("poured", "pored", (), ("over",),
                 ("book", "books", "document", "documents",
                  "map", "maps", "letter", "letters",
                  "report", "reports", "paper", "papers",
                  "notes", "records", "files", "page",
                  "pages")),
                ("pore", "pour", (),
                 ("water", "tea", "coffee", "milk", "juice",
                  "oil"), ()),
                ("stationary", "stationery", (),
                 ("shop", "store", "items", "supplies",
                  "products", "seller"), ()),
                ("then", "than",
                 ("more", "less", "better", "worse", "older",
                  "younger", "bigger", "smaller", "heavier",
                  "lighter", "faster", "slower", "taller",
                  "shorter", "higher", "lower", "greater",
                  "earlier", "later", "stronger", "weaker",
                  "richer", "poorer", "hotter", "colder",
                  "longer", "larger", "wider", "narrower",
                  "deeper", "shallower", "brighter",
                  "darker", "louder", "quieter", "softer",
                  "harder", "easier", "busier", "happier",
                  "sadder", "angrier", "hungrier", "thirstier",
                  "healthier", "wealthier", "prettier",
                  "uglier", "cleverer", "other", "rather",
                  "sooner", "further", "farther"), (), ()),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix11 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist11 = [i for i in issues
                            if i.start == start]
                if _exist11:
                    if _fix11 in _exist11[0].suggestions:
                        _exist11[0].suggestions.remove(_fix11)
                    _exist11[0].suggestions.insert(0, _fix11)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix11], severity="warning"))
        # --- Round 12 confusables (slot-guarded, warning) ----
        # Fresh pairs not in the round 9/11 tables: aisle/isle,
        # ascent/assent, berth/birth, bloc/block, boarder/
        # border, born/borne, bridal/bridle, cache/cash,
        # canvas/canvass, casual/causal, cede/seed, ceiling/
        # sealing, cellar/seller, chute/shoot, sight/site,
        # colonel/kernel, conscience/conscious, corps/corpse,
        # creak/creek, cue/queue, dairy/diary, device/devise,
        # elicit/illicit, eligible/illegible, emigrate/
        # immigrate, faint/feint, faze/phase, flour/flower,
        # hangar/hanger, hoarse/horse, imply/infer, knead/
        # need, leak/leek, loath/loathe, palate/palette,
        # pedal/petal, plum/plumb, pole/poll, populace/
        # populous, prescribe/proscribe, prostate/prostrate,
        # quay/key, raise/raze, read/reed, right/write, rout/
        # route, scull/skull, serf/surf, sleight/slight,
        # stair/stare, stile/style, summary/summery, tenet/
        # tenant, verses/versus, tire/tyre, wail/whale, weigh/
        # way, wet/whet, wreak/reek, yolk/yoke. Every non-empty
        # guard must match; the correct member in its own
        # semantic slot is never flagged.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ("isle", "aisle", ("the", "a", "this", "that"),
                 ("in", "between", "was", "is"),
                 ("shop", "store", "supermarket", "plane",
                  "seat", "shelves", "theatre", "church",
                  "library", "market")),
                ("aisle", "isle", (), (),
                 ("coast", "sea", "island", "sailed", "sail",
                  "boat", "ocean", "shore", "beach")),
                ("assent", "ascent",
                 ("his", "her", "the", "my", "your", "their"),
                 ("to", "of", "was", "is"),
                 ("hill", "mountain", "climb", "climbing",
                  "slow", "steep", "peak", "quick", "safe")),
                ("ascent", "assent",
                 ("her", "his", "the", "my", "your", "their"),
                 ("to", "for"),
                 ("plan", "agreement", "proposal", "gave",
                  "give", "given", "consent", "approval",
                  "nodded")),
                ("berth", "birth", (), ("was", "is", "in", "of",
                 "on"),
                 ("baby", "baby's", "born", "date",
                  "certificate", "birthday", "celebrated",
                  "yesterday")),
                ("birth", "berth",
                 ("lower", "upper", "the", "my", "her", "his"),
                 ("on", "in", "was", "is", "near"),
                 ("train", "ship", "boat", "slept", "sleep",
                  "cabin", "ferry", "window", "comfortable")),
                ("block", "bloc", ("voting", "the", "a", "this"),
                 ("opposed", "voted", "votes", "oppose",
                  "agreed"),
                 ("voting", "vote", "law", "party", "countries",
                  "nations", "trade")),
                ("bloc", "block", ("a", "the", "this", "that"),
                 ("of", "was", "is", "blocked"),
                 ("wood", "road", "stone", "concrete", "ice",
                  "door", "move")),
                ("border", "boarder", ("the", "a", "this"),
                 ("at", "in", "pays", "lives", "eats"),
                 ("hostel", "room", "rent", "house", "school",
                  "family", "monthly")),
                ("boarder", "border", ("the", "a", "this"),
                 ("into", "across", "was", "is", "closed"),
                 ("crossed", "cross", "india", "country",
                  "closed", "night", "passport")),
                ("born", "borne", ("was", "were", "been"),
                 ("by",),
                 ("cost", "loss", "burden", "expenses",
                  "weight")),
                ("bridle", "bridal", ("the", "a", "this", "her"),
                 ("dress", "shop", "party", "gown", "shoes",
                  "veil", "bouquet"), ()),
                ("bridal", "bridle", ("the", "a", "this"),
                 ("on", "of", "was", "wore"),
                 ("horse", "pony", "mare")),
                ("cache", "cash", ("in", "with", "the"),
                 ("at", "for", "please", ""),
                 ("paid", "pay", "shop", "bill", "money",
                  "price", "pocket")),
                ("cash", "cache", ("browser", "the", "a"),
                 ("stores", "store", "cleared", "clear", "is",
                  "today"),
                 ("browser", "pages", "computer", "phone",
                  "app", "website")),
                ("canvass", "canvas", ("of", "the", "a"),
                 ("", "bag", "shoes", "tent"),
                 ("tent", "bag", "made", "shoes", "painting",
                  "artist", "bags", "last")),
                ("canvas", "canvass",
                 ("will", "to", "can", "must", "should"),
                 ("the", "a", "for"),
                 ("votes", "village", "area", "election",
                  "opinion", "support", "week")),
                ("casual", "causal", (),
                 ("link", "relationship", "relation",
                  "effect", "connection", "chain", "theory"),
                 ()),
                ("causal", "casual", (),
                 ("clothes", "dress", "shirt", "friday",
                  "wear", "leave", "meeting", "look"), ()),
                ("seed", "cede", (),
                 ("the", "land", "control", "power",
                  "territory"),
                 ("government", "board", "control", "power",
                  "territory", "authority")),
                ("cede", "seed", ("the", "a", "this", "plant"),
                 ("in", "of", "needs", ""),
                 ("soil", "plant", "water", "light", "garden",
                  "field", "wet")),
                ("sealing", "ceiling", ("the", "a", "this"),
                 ("of", "fan", "is", "was", "hangs"),
                 ("room", "fan", "high", "white", "above",
                  "house")),
                ("ceiling", "sealing", (),
                 ("the", "an", "a", "envelope", "wax"),
                 ("envelope", "wax", "letter", "minute",
                  "takes")),
                ("seller", "cellar", ("the", "a", "this"),
                 ("below", "in", "is", "was", ""),
                 ("wine", "house", "potatoes", "stored",
                  "cool", "dark", "below")),
                ("cellar", "seller", ("the", "a", "this"),
                 ("sold", "was", "is", "sells"),
                 ("sold", "sells", "phone", "shop", "honest",
                  "market")),
                ("shoot", "chute", ("the", "a", "this"),
                 ("to", "for", "is"),
                 ("clothes", "laundry", "garbage", "rubbish",
                  "coal", "slide", "blocked")),
                ("chute", "shoot", ("not", "to", "will", "can"),
                 ("the", "a", "it", "him"),
                 ("bird", "ball", "net", "gun", "arrow",
                  "photo")),
                ("site", "sight", ("the", "a", "this"),
                 ("of", "was", "is", "pleased"),
                 ("mountains", "sea", "beautiful", "pleased",
                  "eyes", "view", "scene")),
                ("sight", "site", ("the", "a", "this"),
                 ("for", "of", "is", "was", "near"),
                 ("school", "building", "construction",
                  "ready", "river", "new", "project")),
                ("kernel", "colonel", (),
                 ("led", "ordered", "retired", "commanded",
                  "said", "was"),
                 ("army", "soldiers", "unit", "officer",
                  "military")),
                ("colonel", "kernel", ("a", "the", "this"),
                 ("of", "fell", "was"),
                 ("corn", "rice", "nut", "wheat", "grain",
                  "teeth", "floor")),
                ("conscious", "conscience",
                 ("his", "her", "my", "your", "their", "the"),
                 ("would", "was", "is", "clear"),
                 ("lie", "clear", "guilt", "moral", "would")),
                ("conscience", "conscious",
                 ("is", "are", "was", "were", "be", "became"),
                 ("after", "of", "and", "now", "again"),
                 ("surgery", "patient", "talking", "risk",
                  "aware", "again", "now")),
                ("corps", "corpse", ("press", "the", "a"),
                 ("lay", "was", "found", "in"),
                 ("coffin", "dead", "body", "found", "road",
                  "grave")),
                ("corpse", "corps", ("a", "the", "this"),
                 ("of", "waited", "performed"),
                 ("engineers", "dancers", "press", "army",
                  "medical", "diplomatic", "ballet", "outside",
                  "stage")),
                ("creak", "creek", ("a", "the", "this", "small"),
                 ("in", "of", "was", "dried"),
                 ("forest", "small", "water", "stream",
                  "dried", "summer", "played")),
                ("creek", "creak", ("to", "will", "began"),
                 ("loudly", "", "at"),
                 ("door", "loudly", "floor", "stair", "old",
                  "night", "underfoot")),
                ("queue", "cue", ("a", "the", "my", "this"),
                 ("to", "for", "was"),
                 ("start", "speaking", "leave", "actor",
                  "stage", "gave")),
                ("cue", "queue", ("the", "a", "this"),
                 ("for", "at", "moved", "was"),
                 ("tickets", "bank", "wait", "slowly", "line",
                  "people")),
                ("dairy", "diary", ("her", "his", "my", "the", "a"),
                 ("every", "under", "is", "was"),
                 ("night", "notes", "pillow", "wrote",
                  "writes", "keeps", "full")),
                ("diary", "dairy", ("the", "a", "this"),
                 ("farm", "sells", "is", "was"),
                 ("milk", "farm", "fresh", "cows", "products")),
                ("devise", "device", ("this", "the", "a", "that"),
                 ("to", "helps", "is", "was"),
                 ("measure", "heat", "helps", "read", "time",
                  "money", "electronic", "blind")),
                ("device", "devise",
                 ("will", "to", "can", "must"),
                 ("a", "the", "new", "better"),
                 ("plan", "method", "way", "system",
                  "solution")),
                ("elicit", "illicit", ("is", "are", "was", "the"),
                 ("here", "trade", "drug"),
                 ("drug", "trade", "country", "harms",
                  "illegal")),
                ("illicit", "elicit",
                 ("can", "could", "to", "will"),
                 ("honest", "a", "an", "the", "reply",
                  "answers"),
                 ("answers", "reply", "honest", "questions",
                  "office", "response")),
                ("illegible", "eligible",
                 ("is", "are", "was", "be"), ("for", "to"),
                 ("scholarship", "licence", "license", "vote",
                  "job", "admission", "driving")),
                ("eligible", "illegible", ("is", "are", "was"),
                 ("and", "here", "hard"),
                 ("handwriting", "writing", "read", "hard",
                  "notes")),
                ("immigrate", "emigrate", (), ("out",), ()),
                ("emigrate", "immigrate", (), ("into",), ()),
                ("faint", "feint", ("a", "the", "this"),
                 ("to", "in", "fooled"),
                 ("left", "match", "defender", "fooled",
                  "right")),
                ("feint", "faint", ("felt", "feel", "feels"),
                 ("in", "and", ""),
                 ("hot", "sun", "heat", "dizzy")),
                ("phase", "faze",
                 ("not", "never", "cannot", "can't", "could"),
                 ("him", "her", "me", "us", "them", "you"),
                 ("noise", "at", "all", "today")),
                ("faze", "phase", ("first", "the", "this", "a"),
                 ("of", "begins", "ended", "will"),
                 ("project", "tomorrow", "ended", "begins",
                  "pass", "soon")),
                ("flower", "flour", (),
                 ("in", "and", "is", "to"),
                 ("cake", "batter", "dough", "wheat", "bread",
                  "add", "water", "put")),
                ("flour", "flower", ("a", "the", "red", "this"),
                 ("bloomed", "opened", "smells", "in", "was"),
                 ("garden", "spring", "sweet", "red", "bloomed",
                  "opened")),
                ("hanger", "hangar", ("a", "the", "large", "this"),
                 ("", "holds"),
                 ("planes", "plane", "airport", "holds",
                  "kept")),
                ("hangar", "hanger", ("the", "a", "this"),
                 ("", "for"),
                 ("coat", "shirt", "hang", "clothes")),
                ("horse", "hoarse", ("was", "is", "turned", "very"),
                 ("after", "by", "and", ""),
                 ("voice", "shouting", "evening", "worried")),
                ("hoarse", "horse", ("a", "the", "this"),
                 ("every", "ran", "in", "was"),
                 ("rides", "ride", "morning", "field", "ran")),
                ("infer", "imply", ("you", "they", "he", "she"),
                 ("by", "that", "nothing"),
                 ("remark", "mean", "silence", "words")),
                ("imply", "infer", ("i", "we", "you", "they"),
                 ("that", "the", "from"),
                 ("words", "angry", "meaning", "context",
                  "from")),
                ("need", "knead", ("you", "they", "we"),
                 ("the", "flour", "dough"),
                 ("dough", "flour", "minutes", "into")),
                ("knead", "need", ("i", "we", "you", "they"),
                 ("your", "a", "more", "help", "time"),
                 ("help", "today", "pen", "time", "now")),
                ("leek", "leak", ("to", "began", "will"),
                 ("from", "at", "in", ""),
                 ("pipe", "water", "roof", "night", "kitchen",
                  "flooded")),
                ("leak", "leek", ("cooked", "a", "the", "green"),
                 ("soup", "is", "for"),
                 ("soup", "dinner", "vegetable", "green")),
                ("loathe", "loath", ("is", "are", "was", "am"),
                 ("to",),
                 ("speak", "public", "admit", "leave")),
                ("loath", "loathe", ("i", "we", "they", "you"),
                 ("cruelty", "dishonest", "it", "them"),
                 ("cruelty", "animals", "dishonest",
                  "behaviour", "behavior")),
                ("palate", "palette", ("a", "the", "her", "his"),
                 ("", "held"),
                 ("artist", "colours", "colors", "mixed",
                  "cleaned", "bright")),
                ("palette", "palate", ("my", "his", "her", "the"),
                 ("", "prefers"),
                 ("spicy", "food", "burns", "mild", "prefers")),
                ("petal", "pedal", ("the", "a", "this"),
                 ("to", "gently", "broke", "of"),
                 ("bicycle", "stop", "press", "foot", "road",
                  "broke")),
                ("pedal", "petal", ("a", "rose", "one"),
                 ("of", "fell", "floated", "on"),
                 ("flower", "fell", "water", "rose", "floated")),
                ("plumb", "plum", ("the", "a", "ripe", "this"),
                 ("hung", "fell", "is", "was"),
                 ("tree", "branch", "ripe", "sweet", "heavy",
                  "fell")),
                ("plum", "plumb", ("is", "are", "was", "post"),
                 ("with", "and", ""),
                 ("wall", "line", "check", "straight", "post")),
                ("poll", "pole", ("a", "the", "tall", "this"),
                 ("held", "stands", "was", "by"),
                 ("flag", "gate", "tall", "stands")),
                ("pole", "poll", ("opinion", "the", "a"),
                 ("shows", "was", "held"),
                 ("opinion", "race", "published", "week",
                  "held")),
                ("populous", "populace", ("the", "a", "this"),
                 ("cheered", "demanded", "was"),
                 ("streets", "cheered", "demanded", "water",
                  "clean")),
                ("populace", "populous", ("a", "the", "this"),
                 ("city", "district", "area", "town"),
                 ("dhaka", "city", "district", "area",
                  "services")),
                ("proscribe", "prescribe", (),
                 ("medicine", "rest", "warm", "food"),
                 ("doctors", "doctor", "patients", "medicine",
                  "rest")),
                ("prescribe", "proscribe", ("will", "to", "must"),
                 ("the", "unfair", "a"),
                 ("law", "group", "unfair", "trade",
                  "practices")),
                ("prostate", "prostrate", ("lay", "fell", "lies"),
                 ("on", "before", "in"),
                 ("ground", "king", "floor")),
                ("prostrate", "prostate", ("the", "a", "this"),
                 ("gland", "checks", "can"),
                 ("gland", "swell", "age", "checks", "older")),
                ("key", "quay", ("the", "a", "this"),
                 ("", "along"),
                 ("ship", "boats", "boat", "tied", "along",
                  "wait")),
                ("quay", "key", ("this", "the", "a"),
                 ("", "fits"),
                 ("door", "open", "lock", "fits")),
                ("raze", "raise", ("will", "to", "must", "can"),
                 ("their", "your", "his", "her", "voice",
                  "hands", "hand"),
                 ("hands", "hand", "voice", "ask", "little")),
                ("raise", "raze", ("will", "to", "must"),
                 ("the", "unsafe", "old"),
                 ("ground", "building", "wall", "unsafe",
                  "today")),
                ("reed", "read", ("he", "she", "they", "we", "i"),
                 ("the", "a", "this", "neatly"),
                 ("book", "notice", "day", "carefully",
                  "notebook")),
                ("read", "reed", ("a", "the", "this"),
                 ("grew", "bends", "in", "beside"),
                 ("pond", "wind", "bends", "grew", "beside")),
                ("right", "write", ("please", "to", "will", "must"),
                 ("your", "the", "neatly", "name", "answer"),
                 ("name", "here", "notebook", "book", "answer",
                  "neatly")),
                ("write", "right", ("turn", "the", "a", "this"),
                 ("at", "answer", "is", "was"),
                 ("corner", "answer", "here", "turn")),
                ("route", "rout", ("to", "the", "a"),
                 ("by", "ended", ""),
                 ("army", "enemy", "battle", "ended",
                  "defeat")),
                ("rout", "route", ("the", "a", "shortest",
                 "different"),
                 ("home", "to", "passes", "was"),
                 ("home", "school", "villages", "passes",
                  "shortest", "different")),
                ("scull", "skull", ("his", "her", "the", "my"),
                 ("was", "is", "hurt"),
                 ("accident", "hurt", "healed", "fully")),
                ("skull", "scull", ("the", "a", "this"),
                 ("across", "needs", "in"),
                 ("row", "river", "oars", "needs", "two")),
                ("surf", "serf", ("the", "a", "this"),
                 ("worked", "paid", "was"),
                 ("lord", "rent", "grain", "worked")),
                ("serf", "surf", ("good", "big", "the"),
                 ("for", "was", "is"),
                 ("waves", "riders", "storm", "high", "good")),
                ("slight", "sleight", ("a", "the", "this"),
                 ("of", "is"),
                 ("hand", "magician", "fooled", "crowd",
                  "skill")),
                ("sleight", "slight", ("a", "the", "this"),
                 ("delay", "pain", "was"),
                 ("delay", "train", "pain", "remained")),
                ("stair", "stare", ("not", "to", "never"),
                 ("at",),
                 ("strangers", "sun", "board", "think")),
                ("stare", "stair", ("the", "a", "this"),
                 ("", "creaks"),
                 ("fell", "down", "creaks", "underfoot")),
                ("style", "stile", ("the", "a", "this"),
                 ("into", "crosses", "over"),
                 ("field", "fence", "climb", "crosses",
                  "over")),
                ("stile", "style", ("her", "his", "the", "a"),
                 ("of", "matters", "is"),
                 ("writing", "simple", "matters", "good")),
                ("summery", "summary", ("a", "the", "this"),
                 ("of", "saves", "was"),
                 ("story", "lesson", "reading", "time",
                  "saves", "write")),
                ("summary", "summery", ("a", "the", "this"),
                 ("day", "weather", "was"),
                 ("day", "warm", "sun", "weather", "cheered")),
                ("tenant", "tenet", ("the", "a", "this"),
                 ("of",),
                 ("theory", "faith", "simple", "kindness",
                  "belief", "rule")),
                ("tenet", "tenant", ("the", "a", "this"),
                 ("pays", "signed", "cleaned", "is"),
                 ("rent", "agreement", "flat", "month",
                  "house", "signed")),
                ("verses", "versus", (), ("the", "strong"),
                 ("champions", "team", "lost", "won", "strong",
                  "practise", "practice")),
                ("versus", "verses", ("read", "the", "a"),
                 ("from", "fill", "in"),
                 ("poem", "aloud", "book", "fill", "small")),
                ("tire", "tyre", ("the", "a", "this"),
                 ("of", "needs", "was", "is"),
                 ("bicycle", "car", "flat", "air", "needs",
                  "wheel")),
                ("tyre", "tire", ("to", "will", "began"),
                 ("after", "and", ""),
                 ("running", "long", "work", "began",
                  "after")),
                ("wail", "whale", ("a", "the", "this"),
                 ("in", "near", "surfaced"),
                 ("sea", "ship", "surfaced", "near", "saw")),
                ("whale", "wail", ("the", "a", "this"),
                 ("of", "rose", "was"),
                 ("grief", "crowd", "rose", "room", "filled")),
                ("way", "weigh", ("please", "to", "will", "must"),
                 ("the", "this", "rice", "bag", "parcel"),
                 ("rice", "scale", "bag", "flight", "parcel",
                  "once")),
                ("weigh", "way", ("which", "the", "this", "that"),
                 ("should", "home", "is", "was", ""),
                 ("go", "home", "short", "which")),
                ("wet", "whet", (), ("the", "a"),
                 ("knife", "blade", "stone", "cutting",
                  "before")),
                ("whet", "wet", ("is", "are", "was", "were"),
                 ("after", "in", "and", ""),
                 ("ground", "rain", "clothes", "dry", "sun")),
                ("reek", "wreak", ("will", "to", "can"),
                 ("havoc", "damage"),
                 ("havoc", "storm", "floods", "crops",
                  "damage", "year")),
                ("wreak", "reek", ("to", "began", "will"),
                 ("of", "in"),
                 ("smoke", "room", "bins", "weather", "hot")),
                ("yolk", "yoke", ("a", "the", "this"),
                 ("on", "joins", "was"),
                 ("oxen", "necks", "neck", "joins", "two")),
                ("yoke", "yolk", ("the", "a", "this"),
                 ("of", "is", "was"),
                 ("egg", "yellow", "protein", "rich")),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix12 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist12 = [i for i in issues
                            if i.start == start]
                if _exist12:
                    if _fix12 in _exist12[0].suggestions:
                        _exist12[0].suggestions.remove(_fix12)
                    _exist12[0].suggestions.insert(0, _fix12)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix12], severity="warning"))
        # --- Round 13 confusables (slot-guarded,
        # warning) --- fresh pairs: appraise/
        # apprise, breach/breech, broach/brooch,
        # climactic/climatic, defuse/diffuse,
        # deprecate/depreciate, descent/dissent,
        # discreet/discrete, eminent/imminent,
        # envelop/envelope, explicit/implicit,
        # extant/extent, flaunt/flout, forth/
        # fourth, gamble/gambol, gild/guild,
        # grisly/grizzly, groan/grown, hall/haul,
        # hoard/horde, ingenious/ingenuous, levee/
        # levy, liable/libel, lightning/lightening,
        # loot/lute, magnate/magnet, maize/maze,
        # manner/manor, mantel/mantle, medal/
        # meddle, metal/mettle, naval/navel, pail/
        # pale, patience/patients, peak/peek, peer/
        # pier, plain/plane, pore/pour, precedence/
        # precedents, principal/principle, profit/
        # prophet, rain/reign, rap/wrap, real/reel,
        # retch/wretch, ring/wring, role/roll, sail/
        # sale, scene/seen, seam/seem, seas/seize,
        # shear/sheer, soar/sore, sole/soul, stake/
        # steak, stationary/stationery, steal/steel,
        # straight/strait, suite/sweet, tail/tale,
        # taught/taut, team/teem, tear/tier, throne/
        # thrown, vain/vein, vale/veil, vial/vile,
        # vice/vise, waist/waste, waive/wave, wander/
        # wonder, weak/week, weather/whether, who's/
        # whose. Every non-empty guard must match;
        # the correct member in its own slot is
        # never flagged.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ('apprise', 'appraise', (), ('the', 'a', 'this', 'that'), ('house', 'property', 'value', 'price', 'worth', 'jewellery', 'jewelry')),
                ('appraise', 'apprise', (), ('me', 'us', 'him', 'her', 'them', 'you'), ('change', 'plan', 'news', 'situation', 'of')),
                ('breach', 'breech', ('the', 'a'), ('was', 'is'), ('born', 'baby', 'calf', 'farm')),
                ('breech', 'breach', (), ('in', 'of'), ('dam', 'wall', 'security', 'contract', 'defence', 'defense', 'agreement', 'water')),
                ('brooch', 'broach', (), ('the', 'a', 'this'), ('subject', 'topic', 'matter', 'issue')),
                ('broach', 'brooch', ('gold', 'silver', 'a', 'the', 'her'), (), ('dress', 'wore', 'wear', 'pin', 'wedding')),
                ('climatic', 'climactic', (), ('scene', 'moment', 'battle', 'ending', 'finale'), ()),
                ('climactic', 'climatic', (), ('conditions', 'change', 'zone', 'factors'), ()),
                ('diffuse', 'defuse', (), ('the', 'a', 'this'), ('bomb', 'situation', 'tension', 'crisis')),
                ('defuse', 'diffuse', (), ('through', 'into', 'across'), ('smell', 'light', 'room', 'heat', 'air')),
                ('deprecate', 'depreciate', (), (), ('value', 'cars', 'car', 'currency', 'price', 'property', 'assets', 'year')),
                ('depreciate', 'deprecate', (), (), ('violence', 'war', 'cruelty', 'hatred')),
                ('dissent', 'descent', (), ('down', 'from', 'of'), ('hill', 'mountain', 'slope', 'stairs', 'slow')),
                ('descent', 'dissent', (), ('among', 'against', 'in'), ('members', 'party', 'opinion', 'against', 'among')),
                ('discrete', 'discreet', ('be', 'very', 'more', 'most'), (), ('about', 'secret', 'private', 'illness', 'surprise', 'affair')),
                ('discreet', 'discrete', (), ('groups', 'units', 'parts', 'sections', 'categories', 'elements'), ()),
                ('eminent', 'imminent', ('is', 'was', 'are', 'were'), (), ('rain', 'danger', 'death', 'arrival', 'storm', 'war', 'evening')),
                ('imminent', 'eminent', ('an', 'a', 'the'), ('scholar', 'professor', 'scientist', 'leader', 'writer', 'person', 'man', 'woman'), ()),
                ('envelop', 'envelope', ('an', 'a', 'the', 'this'), (), ('letter', 'post', 'mail', 'stamp')),
                ('envelope', 'envelop', ('will', 'would', 'can'), (), ('fog', 'smoke', 'darkness', 'city', 'flames')),
                ('implicit', 'explicit', (), (), ('instructions', 'orders', 'clear', 'directions', 'rules')),
                ('explicit', 'implicit', (), ('trust', 'faith', 'belief', 'understanding', 'agreement'), ()),
                ('extent', 'extant', ('are', 'is', 'were'), (), ('copies', 'book', 'species', 'manuscripts', 'records', 'today')),
                ('extant', 'extent', ('the',), ('of',), ()),
                ('flout', 'flaunt', (), ('your', 'his', 'her', 'their'), ('wealth', 'money', 'beauty', 'success', 'riches')),
                ('flaunt', 'flout', (), ('the',), ('rules', 'law', 'laws', 'regulations', 'authority', 'traffic')),
                ('fourth', 'forth', ('came', 'go', 'went', 'step'), (), ('greet', 'crowd', 'guests', 'speak')),
                ('gamble', 'gambol', (), ('in', 'on', 'about'), ('lambs', 'children', 'calves', 'field', 'meadow')),
                ('gambol', 'gamble', (), ('away',), ('money', 'earnings', 'savings', 'hard')),
                ('guild', 'gild', (), ('the', 'a'), ('gold', 'dome', 'roof', 'frame', 'statue')),
                ('gild', 'guild', ('the', 'a'), ('of',), ('merchants', 'craftsmen', 'traders', 'artists')),
                ('grisly', 'grizzly', (), ('bear', 'bears'), ()),
                ('grizzly', 'grisly', (), ('scene', 'sight', 'murder', 'crime', 'accident', 'details', 'remains'), ()),
                ('grown', 'groan', ('a', 'the'), (), ('sick', 'pain', 'heard', 'man', 'woman')),
                ('groan', 'grown', ('has', 'have', 'had'), (), ('tall', 'up', 'old', 'big', 'very')),
                ('hall', 'haul', ('trucks', 'truck', 'they', 'workers'), ('goods', 'cargo', 'loads'), ()),
                ('haul', 'hall', ('wedding', 'town', 'city', 'village'), ('was', 'is'), ('guests', 'full', 'people')),
                ('hoard', 'horde', ('a', 'the'), ('of',), ('people', 'crowd', 'fans', 'visitors')),
                ('ingenuous', 'ingenious', ('is', 'was', 'very'), (), ('problems', 'solving', 'idea', 'device', 'invention')),
                ('ingenious', 'ingenuous', (), ('smile', 'look', 'face', 'manner', 'eyes'), ()),
                ('levy', 'levee', ('the', 'a'), (), ('broke', 'flooded', 'river', 'dam', 'water', 'town')),
                ('levee', 'levy', ('will', 'to'), (), ('tax', 'taxes', 'charge', 'fee', 'new')),
                ('liable', 'libel', ('a', 'the'), ('case', 'suit', 'action'), ('paper', 'newspaper', 'court', 'filed')),
                ('libel', 'liable', ('are', 'is', 'was', 'were', 'be'), ('for',), ()),
                ('lightning', 'lightening', ('in',), ('the', 'a'), ('mood', 'load', 'burden', 'heart', 'atmosphere')),
                ('lute', 'loot', (), ('the', 'a'), ('house', 'thieves', 'shop', 'bank', 'empty')),
                ('loot', 'lute', ('the', 'a'), (), ('plays', 'play', 'band', 'music', 'guitar')),
                ('magnet', 'magnate', ('business', 'a', 'the'), (), ('factory', 'company', 'opened', 'industrial')),
                ('magnate', 'magnet', ('the', 'a'), (), ('attracts', 'iron', 'nails', 'magnetic')),
                ('maze', 'maize', ('grow', 'grows', 'growing'), (), ('farmers', 'district', 'field', 'crop')),
                ('maize', 'maze', ('the', 'a'), ('of',), ('streets', 'lost', 'walls', 'garden')),
                ('manner', 'manor', ('big', 'old', 'the', 'a'), ('house', 'estate'), ('lord', 'lived')),
                ('manor', 'manner', ('his', 'her', 'their', 'my'), ('of',), ('speaking', 'speech', 'behaviour', 'behavior')),
                ('mantle', 'mantel', ('the', 'a', 'on'), (), ('clock', 'fireplace', 'shelf')),
                ('mantel', 'mantle', ('the',), ('of',), ('hill', 'earth', 'snow', 'mountain')),
                ('meddle', 'medal', ('a', 'the'), ('for', 'in'), ('bravery', 'won', 'race', 'gold')),
                ('medal', 'meddle', (), ('in', 'with'), ('affairs', 'business', 'matters', 'people')),
                ('mettle', 'metal', ('of',), (), ('bridge', 'made', 'steel', 'iron')),
                ('metal', 'mettle', ('true', 'his', 'her', 'their'), (), ('test', 'showed', 'proved', 'courage')),
                ('naval', 'navel', ('small', 'a', 'the'), (), ('baby', 'body', 'belly')),
                ('pale', 'pail', ('a', 'the'), ('of',), ('water', 'milk', 'bucket', 'carried')),
                ('pail', 'pale', ('turned', 'went', 'looked', 'very'), (), ('fear', 'face', 'sick')),
                ('patience', 'patients', ('twenty', 'many', 'the', 'ten', 'five'), (), ('doctor', 'hospital', 'saw', 'today')),
                ('peek', 'peak', ('the', 'a'), ('of', 'season'), ('hill', 'mountain', 'climbed', 'tourists', 'season')),
                ('peak', 'peek', (), ('through', 'at', 'into'), ('keyhole', 'door', 'window')),
                ('peer', 'pier', ('the', 'a'), (), ('ships', 'dock', 'boats', 'harbour', 'harbor')),
                ('pier', 'peer', ('his', 'her', 'their'), ('group', 'pressure', 'review'), ('respected',)),
                ('plane', 'plain', ('the', 'a'), ('truth', 'fact', 'words', 'english'), ()),
                ('plain', 'plane', ('the', 'a'), (), ('landed', 'flight', 'airport', 'pilot', 'safely')),
                ('pore', 'pour', (), ('from', 'into', 'out'), ('water', 'tank', 'rain', 'tea', 'began')),
                ('pour', 'pore', ('every', 'each'), (), ('sweat', 'skin', 'face')),
                ('precedents', 'precedence', (), ('over',), ('safety', 'speed', 'priority', 'takes')),
                ('precedence', 'precedents', ('old', 'past', 'previous'), (), ('court', 'guide', 'law')),
                ('principle', 'principal', ('the', 'a'), ('of',), ('school', 'college', 'amount', 'reason', 'office')),
                ('principal', 'principle', ('main', 'my', 'the', 'first'), ('in', 'of'), ('honesty', 'life', 'belief')),
                ('prophet', 'profit', ('big', 'a', 'the'), (), ('company', 'money', 'earned', 'year', 'business', 'made')),
                ('profit', 'prophet', ('the', 'a'), (), ('warned', 'flood', 'people', 'god')),
                ('rain', 'reign', ('will', 'would'), (), ('queen', 'king', 'years', 'throne')),
                ('reign', 'rain', ('heavy', 'the'), (), ('flooded', 'village', 'crops', 'roads', 'damaged')),
                ('wrap', 'rap', (), ('on', 'at'), ('door', 'knock')),
                ('rap', 'wrap', (), ('the', 'a', 'this'), ('gift', 'paper', 'parcel', 'present', 'colourful', 'colorful')),
                ('reel', 'real', ('a', 'the'), ('diamond', 'gold', 'deal', 'story'), ()),
                ('real', 'reel', ('the', 'a'), (), ('fish', 'wind', 'catch', 'line')),
                ('wretch', 'retch', ('him', 'her', 'me'), (), ('smell', 'made', 'sick')),
                ('retch', 'wretch', ('poor', 'the', 'a'), (), ('begged', 'food', 'poor')),
                ('wring', 'ring', (), ('the', 'a'), ('bell', 'door', 'arrive')),
                ('ring', 'wring', (), ('the', 'a'), ('cloth', 'wet', 'dry', 'towel')),
                ('roll', 'role', ('the', 'a'), ('of',), ('king', 'teacher', 'played', 'film', 'actor')),
                ('role', 'roll', ('the', 'a'), ('of',), ('names', 'list', 'register', 'attendance')),
                ('sail', 'sale', ('big', 'a', 'the'), (), ('shop', 'week', 'price', 'shoes', 'offers')),
                ('sale', 'sail', ('boats', 'boat', 'ships', 'they'), (), ('river', 'sea', 'across')),
                ('scene', 'seen', ('have', 'has', 'had'), (), ('film', 'before', 'her', 'him', 'this')),
                ('seen', 'scene', ('the', 'a'), ('of',), ('accident', 'crime', 'film')),
                ('seams', 'seems', ('it', 'this', 'that'), (), ('like', 'idea', 'rain', 'good')),
                ('seems', 'seams', ('the',), ('of',), ('shirt', 'torn', 'cloth')),
                ('seas', 'seize', ('will', 'to'), (), ('police', 'goods', 'smuggled', 'property')),
                ('seize', 'seas', ('the',), (), ('ships', 'cross', 'ocean', 'sail', 'every')),
                ('shear', 'sheer', (), ('joy', 'luck', 'delight', 'pleasure', 'size'), ()),
                ('sheer', 'shear', ('farmers', 'they'), ('the',), ('sheep', 'wool', 'spring')),
                ('soar', 'sore', ('were', 'are', 'was', 'feels'), (), ('feet', 'walk', 'pain', 'legs')),
                ('sore', 'soar', ('birds', 'eagles', 'prices'), (), ('high', 'clouds', 'sky', 'above', 'river')),
                ('soul', 'sole', ('the', 'a'), ('of', 'purpose', 'reason'), ('shoe', 'foot', 'purpose', 'visit')),
                ('sole', 'soul', ('the', 'a'), (), ('music', 'touches', 'heart', 'deeply')),
                ('stake', 'steak', (), ('for',), ('ate', 'dinner', 'beef', 'restaurant')),
                ('steak', 'stake', ('a', 'the'), ('into', 'in'), ('ground', 'tent', 'drove')),
                ('stationery', 'stationary', ('remained', 'stayed', 'stood'), (), ('bus', 'car', 'hour', 'still')),
                ('stationary', 'stationery', ('buy', 'the'), (), ('shop', 'school', 'office', 'desk')),
                ('steel', 'steal', ('thieves', 'they'), (), ('bicycles', 'market', 'money', 'copper', 'wire')),
                ('steal', 'steel', ('of',), (), ('bridge', 'built', 'iron', 'metal')),
                ('strait', 'straight', ('go', 'walk', 'drive'), (), ('left', 'mosque', 'station', 'road', 'turn')),
                ('straight', 'strait', ('the', 'a'), (), ('ships', 'pass', 'sea', 'channel', 'daily')),
                ('suite', 'sweet', ('very', 'too', 'so'), (), ('taste', 'mangoes', 'sugar', 'summer')),
                ('sweet', 'suite', ('a', 'the'), ('in', 'at'), ('hotel', 'room', 'booked')),
                ('tale', 'tail', ('its', 'his', 'her', 'the'), (), ('dog', 'cat', 'wagged', 'door')),
                ('tail', 'tale', ('a', 'the'), (), ('grandmother', 'told', 'story', 'night')),
                ('taught', 'taut', ('was', 'is', 'were'), (), ('rope', 'strong', 'tight', 'wire')),
                ('taut', 'taught', ('she', 'he', 'they'), (), ('us', 'english', 'school', 'year')),
                ('teem', 'team', ('our', 'the', 'a'), (), ('won', 'match', 'practises', 'practices', 'players')),
                ('tier', 'tear', ('a', 'the'), (), ('cheek', 'rolled', 'eyes', 'fell')),
                ('tear', 'tier', ('second', 'first', 'third', 'top'), ('of',), ('seats', 'rows')),
                ('thrown', 'throne', ('his', 'her', 'the'), (), ('king', 'queen', 'sat')),
                ('throne', 'thrown', ('was', 'were'), (), ('ball', 'fence', 'over')),
                ('vein', 'vain', ('too', 'very', 'so'), (), ('looks', 'beauty', 'proud')),
                ('vain', 'vein', ('every', 'a', 'the'), (), ('blood', 'flows', 'body')),
                ('veil', 'vale', ('a', 'the'), ('of',), ('tears', 'hills', 'valley')),
                ('vale', 'veil', ('white', 'a', 'the'), (), ('bride', 'wore', 'wedding')),
                ('vile', 'vial', ('a', 'the'), (), ('medicine', 'bottle', 'liquid')),
                ('vial', 'vile', ('a', 'the'), ('act', 'crime', 'deed'), ('cruelty',)),
                ('vise', 'vice', ('bad', 'a', 'the'), (), ('smoking', 'habit')),
                ('vice', 'vise', ('a', 'the'), (), ('wood', 'hold', 'workshop')),
                ('waist', 'waste', (), ('your', 'time', 'money', 'food', 'water'), ()),
                ('waste', 'waist', ('his', 'her', 'the'), (), ('belt', 'tight', 'around')),
                ('wave', 'waive', (), ('the', 'a'), ('fee', 'fees', 'rule', 'charge')),
                ('waive', 'wave', (), ('your', 'his', 'her'), ('hand', 'bus', 'stop')),
                ('wonder', 'wander', ('i', 'we', 'they', 'he', 'she'), (), ('through', 'town', 'streets', 'evening')),
                ('wander', 'wonder', ('children', 'people', 'they'), (), ('magic', 'show', 'at')),
                ('week', 'weak', ('too', 'very', 'so'), (), ('lift', 'box', 'walk', 'alone')),
                ('weak', 'week', ('next', 'last', 'this', 'a'), (), ('holiday', 'days')),
                ('weather', 'whether', ('know', 'sure', 'ask', 'wonder'), (), ('come', 'go', 'rain', 'he')),
                ('whether', 'weather', ('the',), (), ('hot', 'humid', 'forecast', 'rain', 'today')),
                ('whose', "who's", (), ('coming', 'is', 'was'), ('dinner', 'tonight')),
                ("who's", 'whose', (), ('book', 'bag', 'car', 'house'), ('table',)),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix13 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist13 = [i for i in issues
                            if i.start == start]
                if _exist13:
                    if _fix13 in _exist13[0].suggestions:
                        _exist13[0].suggestions.remove(_fix13)
                    _exist13[0].suggestions.insert(0, _fix13)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix13], severity="warning"))
        # --- Round 14 confusables: broadened guards for
        # taught classes (new frames, synonym-class sentence
        # guards, inflected forms) + fresh pair set
        # (altar/alter, scent/sent, chord/cord, aural/oral,
        # bazaar/bizarre, berth/birth, canon/cannon, censor/
        # censure, complement/compliment, currant/current,
        # dual/duel, elicit/illicit, faint/feint, faze/phase,
        # flare/flair, foul/fowl, gait/gate, heroine/heroin,
        # hail/hale, heir/air, idle/idol, lessen/lesson,
        # loath/loathe, marshal/martial, morning/mourning,
        # ordinance/ordnance, palate/palette, pedal/petal,
        # precede/proceed, presence/presents, rein,
        # residence/residents, review/revue). Warning only;
        # every non-empty guard must match.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ('principle', 'principal', ('our', 'the', 'a', 'his', 'her', 'their', 'my'), (), ('announced', 'spoke', 'said', 'school', 'college', 'assembly', 'students', 'teacher', 'office', 'welcomed', 'holiday')),
                ('stationery', 'stationary', ('was', 'is', 'stayed', 'remained', 'stood', 'were', 'are'), (), ('bus', 'car', 'train', 'hour', 'still', 'signal', 'platform')),
                ('stationary', 'stationery', ('bought', 'buy', 'buying', 'sell', 'sells', 'brought'), (), ('shop', 'desk', 'office', 'paper', 'pens', 'school', 'corner')),
                ('weather', 'whether', ('me', 'him', 'her', 'us', 'them', 'know', 'sure', 'ask', 'wonder', 'tell', 'check', 'see'), ('he', 'she', 'it', 'they', 'we', 'you', 'there'), ()),
                ('waist', 'wastes', ('he', 'she', 'it'), ('a', 'lot', 'lots', 'much', 'more'), ('water', 'money', 'time', 'food', 'electricity')),
                ('waist', 'waste', ('they', 'we', 'you', 'do', 'never', 'will', 'please'), ('a', 'lot', 'lots', 'much', 'more', 'your', 'time', 'money', 'food', 'water'), ()),
                ('scene', 'seen', ('has', 'have', 'had'), (), ('film', 'before', 'bridge', 'place', 'thing', 'it', 'this', 'that', 'him', 'her', 'them', 'already')),
                ('sail', 'sale', ('on', 'for'), (), ('shoes', 'shop', 'price', 'discount', 'today', 'only', 'clothes')),
                ('tale', 'tail', ('its', 'his', 'her', 'the'), (), ('dog', 'cat', 'horse', 'cow', 'monkey', 'bird', 'wagged', 'shook', 'flies')),
                ('roll', 'role', ('his', 'her', 'their', 'my', 'the', 'a'), ('in', 'of', 'as'), ('team', 'film', 'play', 'king', 'teacher', 'doctor', 'important')),
                ('rain', 'reign', ('her', 'his', 'their'), (), ('queen', 'king', 'throne', 'empire', 'schools', 'taxes')),
                ('prophet', 'profit', ('our', 'their', 'his', 'her', 'the', 'a', 'big', 'sales'), (), ('rose', 'percent', 'company', 'business', 'money', 'year', 'sales', 'quarter')),
                ('peek', 'peak', ('the', 'a'), ('of', 'at', 'in'), ('hill', 'mountain', 'climbed', 'tourists', 'sunrise', 'summit', 'noon')),
                ('plain', 'plane', ('our', 'the', 'a', 'this'), (), ('landed', 'flight', 'airport', 'pilot', 'fog', 'delayed', 'passengers', 'safely')),
                ('peer', 'pier', ('the', 'a'), (), ('ships', 'dock', 'boats', 'harbour', 'harbor', 'sea', 'walked', 'sunset', 'fishing', 'lined')),
                ('meddle', 'medal', ('a', 'the'), ('for', 'in', 'at'), ('bravery', 'won', 'race', 'gold', 'ceremony', 'award', 'earned')),
                ('manner', 'manor', ('big', 'old', 'the', 'a'), ('house', 'estate', 'stood', 'was'), ('lord', 'lived', 'lake', 'garden', 'village')),
                ('maze', 'maize', ('grow', 'grows', 'growing', 'planted', 'plant', 'sow'), (), ('farmers', 'district', 'field', 'crop', 'soil', 'river')),
                ('hoard', 'horde', ('a', 'the'), ('of',), ('people', 'crowd', 'fans', 'visitors', 'students', 'tourists', 'children', 'men', 'women')),
                ('hall', 'haul', ('trucks', 'truck', 'they', 'workers'), ('goods', 'cargo', 'loads', 'timber', 'sand', 'bricks', 'rice'), ()),
                ('groan', 'grown', ('has', 'have', 'had'), (), ('tall', 'up', 'old', 'big', 'very', 'quickly', 'plant', 'tree', 'child')),
                ('discrete', 'discreet', ('be', 'was', 'is', 'very', 'more', 'most', 'remain'), (), ('about', 'secret', 'private', 'illness', 'surprise', 'affair', 'matter')),
                ('defused', 'diffused', (), ('through', 'into', 'across'), ('smell', 'light', 'room', 'heat', 'air')),
                ('diffused', 'defused', (), ('the', 'a', 'this'), ('bomb', 'situation', 'tension', 'crisis')),
                ('breeched', 'breached', ('was', 'were', 'is'), ('by',), ('contract', 'company', 'agreement', 'dam', 'wall')),
                ('appraised', 'apprised', ('was', 'were', 'is', 'been'), ('of',), ('plan', 'change', 'news', 'situation')),
                ('brooched', 'broached', (), ('the', 'a', 'this'), ('subject', 'topic', 'matter', 'issue')),
                ('climatic', 'climactic', (), ('scene', 'moment', 'battle', 'ending', 'finale', 'finish', 'goal', 'victory'), ()),
                ('dissent', 'descent', (), ('down', 'from', 'of', 'into'), ('hill', 'mountain', 'slope', 'stairs', 'slow', 'valley')),
                ('implicit', 'explicit', (), (), ('instructions', 'orders', 'clear', 'directions', 'rules', 'warning', 'statement', 'doubt')),
                ('flouts', 'flaunts', (), ('her', 'his', 'their', 'your'), ('wealth', 'money', 'beauty', 'success', 'riches')),
                ('flaunt', 'flout', (), ('the', 'traffic', 'these', 'those'), ('rules', 'law', 'laws', 'regulations', 'authority', 'traffic')),
                ('gamble', 'gambol', (), ('in', 'on', 'about', 'around'), ('lambs', 'children', 'calves', 'field', 'meadow', 'garden', 'yard', 'kids')),
                ('guild', 'gild', (), ('the', 'a'), ('gold', 'dome', 'roof', 'frame', 'statue', 'edges', 'book', 'picture')),
                ('grizzly', 'grisly', (), ('scene', 'sight', 'murder', 'crime', 'accident', 'details', 'remains', 'discovery', 'tale', 'story'), ()),
                ('ingenuous', 'ingenious', ('is', 'was', 'very', 'his', 'her', 'their', 'an', 'a'), (), ('problems', 'solving', 'idea', 'device', 'invention', 'design', 'method')),
                ('libel', 'liable', ('are', 'is', 'was', 'were', 'be', 'seems', 'seem'), ('for',), ()),
                ('lightning', 'lightening', ('in', 'for', 'by'), ('the', 'a', 'my', 'our'), ('mood', 'load', 'burden', 'heart', 'atmosphere', 'heavy')),
                ('loot', 'lute', ('the', 'a'), (), ('plays', 'play', 'band', 'music', 'guitar', 'learned', 'teacher', 'lessons')),
                ('magnet', 'magnate', ('business', 'oil', 'media', 'steel', 'property', 'a', 'the'), (), ('factory', 'company', 'opened', 'industrial', 'employs', 'workers', 'thousands')),
                ('mantle', 'mantel', ('the', 'a', 'on'), (), ('clock', 'fireplace', 'shelf', 'photos', 'candles', 'mirror', 'fire')),
                ('mettle', 'metal', ('of', 'strong', 'iron', 'steel'), (), ('bridge', 'made', 'steel', 'iron', 'gate', 'fence', 'roof', 'strong')),
                ('naval', 'navel', ('small', 'a', 'the', 'her', 'his'), (), ('baby', 'body', 'belly', 'pierced', 'ring')),
                ('pail', 'pale', ('turned', 'went', 'looked', 'very', 'felt'), (), ('fear', 'face', 'sick', 'fever', 'ill', 'weak')),
                ('patience', 'patients', ('twenty', 'many', 'the', 'ten', 'five'), (), ('doctor', 'hospital', 'saw', 'today', 'clinic', 'waited', 'nurse')),
                ('pore', 'pour', (), ('from', 'into', 'out', 'all', 'down'), ('water', 'tank', 'rain', 'tea', 'began', 'night')),
                ('wrap', 'rap', (), ('on', 'at', 'gently', 'softly', 'loudly'), ('door', 'knock', 'window')),
                ('reel', 'real', ('a', 'the'), ('diamond', 'gold', 'deal', 'story', 'friend', 'life', 'name', 'reason'), ()),
                ('ring', 'wring', (), ('the', 'a', 'out'), ('cloth', 'wet', 'dry', 'towel', 'water')),
                ('seas', 'seize', ('will', 'to', 'officers', 'police', 'they'), (), ('goods', 'smuggled', 'property', 'rice', 'port')),
                ('shear', 'sheer', (), ('joy', 'luck', 'delight', 'pleasure', 'size', 'determination', 'force', 'weight'), ()),
                ('sole', 'soul', ('the', 'a'), (), ('music', 'touches', 'heart', 'deeply', 'spirit', 'song', 'lifts')),
                ('steel', 'steal', ('thieves', 'they', 'boys', 'men'), (), ('bicycles', 'market', 'money', 'copper', 'wire', 'mangoes', 'orchard', 'fruit')),
                ('strait', 'straight', ('go', 'walk', 'drive'), (), ('left', 'mosque', 'station', 'road', 'turn', 'past', 'bridge', 'school')),
                ('taught', 'taut', ('was', 'is', 'were', 'wire', 'rope', 'string'), (), ('rope', 'strong', 'tight', 'wire', 'pull')),
                ('tier', 'tear', ('a', 'the', 'one', 'single'), (), ('cheek', 'rolled', 'eyes', 'fell', 'dropped', 'eye', 'page')),
                ('thrown', 'throne', ('his', 'her', 'the'), (), ('king', 'queen', 'sat', 'room', 'palace', 'gold', 'royal')),
                ('vile', 'vial', ('a', 'the', 'small'), (), ('medicine', 'bottle', 'liquid', 'perfume', 'oil')),
                ('vise', 'vice', ('bad', 'a', 'the', 'his', 'her', 'worst'), (), ('smoking', 'habit', 'gambling', 'drinking')),
                ('wave', 'waive', (), ('the', 'a', 'your', 'this', 'that'), ('fee', 'fees', 'rule', 'charge', 'fine', 'penalty')),
                ('whose', "who's", (), ('coming', 'is', 'was', 'been'), ('dinner', 'tonight', 'meeting', 'market', 'today')),
                ('haul', 'hall', ('wedding', 'town', 'city', 'village'), ('was', 'is', 'hosted', 'held'), ('guests', 'full', 'people', 'meeting')),
                ('horde', 'hoard', ('a', 'the'), ('of',), ('coins', 'money', 'food', 'gold', 'old')),
                ('patients', 'patience', ('need', 'have', 'show', 'lost'), (), ('learn', 'music', 'wait', 'time', 'well')),
                ('alter', 'altar', ('the', 'an', 'a'), ('of', 'in', 'at'), ('church', 'flowers', 'candles', 'temple', 'mosque')),
                ('altar', 'alter', ('not', 'to', 'will', 'can', 'please'), ('the', 'a', 'this', 'your'), ('plan', 'dress', 'design', 'decision')),
                ('sent', 'scent', ('the', 'a'), ('of',), ('fox', 'rain', 'flowers', 'dog', 'perfume', 'air')),
                ('scent', 'sent', ('she', 'he', 'they', 'we', 'i'), ('a', 'the', 'an'), ('letter', 'message', 'parcel', 'email')),
                ('cord', 'chord', ('soft', 'a', 'the'), ('on', 'in'), ('guitar', 'piano', 'music', 'played')),
                ('chord', 'cord', ('strong', 'a', 'the', 'with'), (), ('box', 'tie', 'tied', 'parcel', 'rope')),
                ('oral', 'aural', ('the', 'an', 'a'), ('exam', 'test', 'skills'), ('listening', 'hearing')),
                ('aural', 'oral', ('an', 'a', 'the'), ('presentation', 'exam', 'test', 'report'), ('class', 'spoken', 'gave')),
                ('bizarre', 'bazaar', ('the', 'a'), (), ('spices', 'cloth', 'fruit', 'vegetables', 'market', 'sells', 'full')),
                ('bazaar', 'bizarre', ('a', 'the'), ('coincidence', 'dream', 'story', 'behaviour', 'behavior'), ()),
                ('birth', 'berth', ('its', 'the', 'a'), (), ('ship', 'train', 'returned', 'night', 'port')),
                ('berth', 'birth', ('the', 'a'), ('of',), ('baby', 'child', 'celebrated')),
                ('cannon', 'canon', ('old', 'the', 'a'), ('of',), ('church', 'law', 'books', 'famous')),
                ('canon', 'cannon', ('the', 'a'), (), ('soldiers', 'fired', 'dawn', 'shells', 'loaded')),
                ('censure', 'censor', ('will', 'to', 'board'), ('the', 'a'), ('film', 'scenes', 'book', 'news')),
                ('censor', 'censure', ('members', 'they', 'will'), ('the', 'a'), ('minister', 'remark', 'member')),
                ('compliment', 'complement', ('nice', 'good', 'great', 'lovely'), ('to',), ('dress', 'outfit', 'meal', 'room', 'scarf')),
                ('complement', 'compliment', ('a', 'the'), ('on', 'about', 'for'), ('work', 'dress', 'gave', 'received')),
                ('current', 'currant', ('dried', 'the', 'a'), (), ('cake', 'nuts', 'bun', 'dried')),
                ('currant', 'current', ('the', 'a'), ('situation', 'price', 'session', 'account'), ()),
                ('duel', 'dual', (), ('citizenship', 'nationality', 'purpose', 'role'), ()),
                ('dual', 'duel', ('a', 'the'), (), ('fought', 'sunrise', 'pistols', 'swords')),
                ('illicit', 'elicit', ('will', 'to', 'can'), (), ('answers', 'response', 'information', 'questions')),
                ('elicit', 'illicit', (), ('drugs', 'trade', 'goods', 'liquor'), ('police', 'seized', 'border')),
                ('feint', 'faint', ('felt', 'feel', 'feels', 'was'), (), ('hot', 'room', 'heat', 'dizzy')),
                ('faint', 'feint', ('a', 'the'), ('with',), ('boxer', 'hand', 'left', 'right')),
                ('phase', 'faze', ('not', 'never', "didn't"), ('him', 'her', 'them', 'me', 'us'), ('criticism', 'news', 'at')),
                ('faze', 'phase', ('final', 'first', 'next', 'last', 'new'), (), ('project', 'work', 'begins', 'now')),
                ('flare', 'flair', ('real', 'a', 'the'), ('for',), ('design', 'photography', 'fashion', 'writing')),
                ('flair', 'flare', ('bright', 'a', 'the'), (), ('sky', 'lit', 'dark', 'signal')),
                ('fowl', 'foul', ('was', 'is', 'very', 'so'), (), ('smell', 'rotten', 'language', 'mood', 'taste')),
                ('foul', 'fowl', ('keep', 'keeps', 'raise'), (), ('eggs', 'meat', 'farmers', 'hens', 'ducks')),
                ('gate', 'gait', ('his', 'her', 'the'), ('was', 'is'), ('slow', 'fast', 'injury', 'walk')),
                ('gait', 'gate', ('the', 'a'), (), ('close', 'open', 'opened', 'closed', 'leave')),
                ('heroin', 'heroine', ('the', 'a'), ('of',), ('film', 'story', 'brave', 'novel')),
                ('heroine', 'heroin', ('seized', 'smuggled', 'sold'), (), ('police', 'airport', 'drugs', 'border')),
                ('hail', 'hale', ('is', 'was', 'very'), ('and',), ('hearty', 'eighty', 'healthy', 'old')),
                ('hale', 'hail', (), (), ('fell', 'roof', 'storm', 'rain', 'stones')),
                ('air', 'heir', ('the', 'an'), ('to',), ('throne', 'king', 'queen', 'young')),
                ('heir', 'air', ('fresh', 'clean', 'cold', 'hot'), (), ('window', 'came', 'room', 'morning')),
                ('idol', 'idle', ('sat', 'sits', 'is', 'was', 'are'), (), ('day', 'nothing', 'home', 'all')),
                ('idle', 'idol', ('an', 'a', 'the'), (), ('worship', 'fans', 'temple', 'singer', 'like')),
                ('lessen', 'lesson', ('hard', 'a', 'the', 'your', 'my'), (), ('learned', 'failure', 'learn', 'today')),
                ('lesson', 'lessen', ('will', 'can', 'to', 'must'), ('the', 'your', 'his', 'her'), ('pain', 'medicine', 'noise', 'risk')),
                ('loath', 'loathe', ('i', 'we', 'they', 'he', 'she', 'you'), (), ('getting', 'early', 'winter', 'work', 'waiting')),
                ('loathe', 'loath', ('was', 'is', 'were', 'are'), ('to',), ('leave', 'home', 'go', 'part')),
                ('martial', 'marshal', ('the', 'a'), (), ('parade', 'horseback', 'led', 'ceremony')),
                ('marshal', 'martial', (), ('arts', 'law', 'music'), ('learned', 'japan', 'army')),
                ('mourning', 'morning', (), ('prayers', 'prayer', 'walk', 'tea', 'news'), ('dawn', 'heard', 'early')),
                ('morning', 'mourning', ('in',), (), ('death', 'family', 'father', 'mother', 'after')),
                ('ordnance', 'ordinance', ('new', 'a', 'the'), ('on', 'about'), ('parking', 'city', 'passed', 'law')),
                ('ordinance', 'ordnance', (), (), ('army', 'stored', 'depot', 'weapons', 'shells')),
                ('palette', 'palate', ('my', 'his', 'her', 'the'), (), ('soup', 'taste', 'food', 'pleased')),
                ('palate', 'palette', ('her', 'his', 'the', 'a'), (), ('artist', 'colours', 'colors', 'mixed', 'paint')),
                ('petal', 'pedal', ('the', 'a'), (), ('press', 'bicycle', 'stop', 'slow', 'gently')),
                ('pedal', 'petal', ('rose',), (), ('fell', 'table', 'flower', 'garden')),
                ('proceed', 'precede', (), ('the', 'a'), ('clouds', 'rain', 'storm', 'dark', 'heavy')),
                ('precede', 'proceed', ('please', 'will', 'to'), ('to',), ('counter', 'next', 'gate', 'office')),
                ('presents', 'presence', ('your', 'his', 'her', 'their'), (), ('meeting', 'needed', 'ceremony', 'appreciated', 'requested')),
                ('presence', 'presents', ('their', 'his', 'her', 'the'), (), ('opened', 'children', 'eid', 'birthday', 'gifts')),
                ('reign', 'rein', ('the', 'a'), (), ('hold', 'horse', 'tightly', 'riding', 'firmly')),
                ('rain', 'rein', ('free',), (), ('artists', 'given', 'students', 'children')),
                ('residents', 'residence', ('the', 'a'), ('of',), ('minister', 'director', 'large', 'campus')),
                ('residence', 'residents', ('all', 'the'), (), ('pay', 'charge', 'gate', 'closed', 'service')),
                ('revue', 'review', ('a', 'the'), ('of',), ('film', 'book', 'read', 'new')),
                ('review', 'revue', ('musical', 'the', 'a'), (), ('opened', 'friday', 'stage', 'night')),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix14 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist14 = [i for i in issues
                            if i.start == start]
                if _exist14:
                    if _fix14 in _exist14[0].suggestions:
                        _exist14[0].suggestions.remove(_fix14)
                    _exist14[0].suggestions.insert(0, _fix14)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix14], severity="warning"))
        # --- Round 15 confusables (slot-guarded, warning):
        # bough/bow, cache/cash, cellar/seller, chute/shoot,
        # aisle/isle, cereal/serial, coarse/course, council/
        # counsel, device/devise, dye/die, earn/urn, envelope/
        # envelop, capital/capitol, fate/fete.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ('bow', 'bough', ('the', 'a'), ('of',), ('tree', 'branch', 'mango', 'bird', 'sat', 'leaves')),
                ('bough', 'bow', ('deep', 'a', 'his', 'her'), (), ('king', 'archer', 'aimed', 'arrow', 'took', 'raised', 'target', 'respect')),
                ('cash', 'cache', ('a', 'the'), ('of',), ('weapons', 'forest', 'police', 'found', 'hidden', 'arms')),
                ('cache', 'cash', ('in', 'some'), (), ('pay', 'wallet', 'counter', 'bus', 'fare', 'money', 'keep')),
                ('seller', 'cellar', ('the', 'a'), (), ('stored', 'potatoes', 'house', 'wine', 'cold', 'dark', 'under', 'basement')),
                ('cellar', 'seller', ('the', 'a'), (), ('sold', 'market', 'fish', 'fresh', 'shop', 'price')),
                ('shoot', 'chute', ('the', 'a'), (), ('rubbish', 'laundry', 'down', 'building', 'basement', 'garbage')),
                ('chute', 'shoot', ('not', 'to'), (), ('birds', 'park', 'aim', 'target', 'gun')),
                ('isle', 'aisle', ('the', 'an'), (), ('supermarket', 'shop', 'shoppers', 'walked', 'clear', 'store', 'shelves')),
                ('aisle', 'isle', ('small', 'a', 'the'), (), ('sea', 'sailed', 'island', 'boat', 'shore')),
                ('cereal', 'serial', ('the', 'a'), (), ('episode', 'television', 'watched', 'drama', 'tv', 'last')),
                ('serial', 'cereal', (), ('with', 'is'), ('breakfast', 'milk', 'eats', 'boxes', 'bowl', 'morning')),
                ('course', 'coarse', ('the', 'a'), ('cloth', 'fabric', 'sand', 'paper'), ()),
                ('coarse', 'course', ('a', 'the', 'of'), (), ('computer', 'science', 'joined', 'can', 'come', 'training', 'english')),
                ('counsel', 'council', ('city', 'village', 'the', 'town'), (), ('passed', 'rule', 'meets', 'monday', 'members', 'elected')),
                ('council', 'counsel', ('sought', 'seek', 'seeks'), (), ('teacher', 'advice', 'signing', 'lawyer', 'legal')),
                ('devise', 'device', ('small', 'this', 'a', 'the'), (), ('measures', 'pressure', 'blood', 'machine', 'electronic')),
                ('device', 'devise', ('will', 'to', 'must'), (), ('plan', 'school', 'new', 'way', 'method')),
                ('die', 'dye', ('red', 'blue', 'green', 'black', 'hair'), (), ('colour', 'color', 'cloth', 'fabric')),
                ('dye', 'die', ('will', 'plants', 'plant'), (), ('water', 'summer', 'season', 'dry', 'without', 'winter')),
                ('urn', 'earn', ('to',), (), ('money', 'salary', 'family', 'works', 'living', 'income')),
                ('earn', 'urn', ('brass', 'a', 'the'), (), ('ashes', 'kept', 'funeral')),
                ('envelop', 'envelope', ('an', 'the', 'a'), (), ('letter', 'post', 'address', 'write', 'stamp')),
                ('envelope', 'envelop', ('will', 'would'), (), ('fog', 'valley', 'whole', 'tonight', 'darkness', 'flames')),
                ('capitol', 'capital', (), (), ('dhaka', 'bangladesh', 'city', 'country', 'london', 'delhi')),
                ('capital', 'capitol', ('the',), ('building',), ('lawmakers', 'met', 'senators', 'congress')),
                ('fete', 'fate', ('his', 'her', 'the', 'my'), (), ('meet', 'again', 'destiny', 'believed')),
                ('fate', 'fete', ('school', 'village', 'church', 'charity'), (), ('raised', 'money', 'books', 'fair', 'stalls')),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix15 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist15 = [i for i in issues
                            if i.start == start]
                if _exist15:
                    if _fix15 in _exist15[0].suggestions:
                        _exist15[0].suggestions.remove(_fix15)
                    _exist15[0].suggestions.insert(0, _fix15)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix15], severity="warning"))
        # --- Round 16 confusables (slot-guarded, warning):
        # ascent/assent, bated/baited, canvas/canvass,
        # caster/castor, cymbal/symbol, gorilla/guerrilla,
        # human/humane, incite/insight, prophecy/prophesy,
        # racket/racquet, sleight/slight, rapt/wrapped.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ('assent', 'ascent', ('the', 'a'), (), ('mountain', 'summit', 'steep', 'climb', 'hill', 'peak', 'icy')),
                ('ascent', 'assent', ('its', 'their', 'his', 'her'), (), ('committee', 'plan', 'gave', 'consent', 'approval')),
                ('baited', 'bated', (), ('breath',), ('waited', 'watch', 'watched', 'waiting')),
                ('bated', 'baited', ('he', 'she', 'they'), (), ('hook', 'worm', 'fish', 'trap')),
                ('canvass', 'canvas', ('strong', 'the', 'a'), (), ('tent', 'painters', 'pictures', 'cloth', 'oil', 'painting')),
                ('canvas', 'canvass', ('will', 'to', 'they', 'we'), (), ('votes', 'village', 'election', 'door', 'support')),
                ('castor', 'caster', (), ('sugar',), ()),
                ('castor', 'caster', ('small', 'a', 'the'), (), ('chair', 'leg', 'wheel', 'furniture')),
                ('symbol', 'cymbal', ('the', 'a'), (), ('drummer', 'stick', 'band', 'hit', 'crashed', 'drum', 'loudly')),
                ('cymbal', 'symbol', ('a', 'the'), ('of',), ('dove', 'peace', 'national')),
                ('guerrilla', 'gorilla', ('a', 'the', 'baby'), (), ('zoo', 'chest', 'beat', 'mother', 'animal', 'clung')),
                ('gorilla', 'guerrilla', ('the',), ('fighters', 'warfare', 'attacks'), ('jungle', 'fighters')),
                ('humane', 'human', ('is',), (), ('err', 'forgive', 'divine')),
                ('human', 'humane', ('be', 'more'), (), ('dogs', 'animals', 'kind', 'treatment', 'stray')),
                ('insight', 'incite', ('may', 'could', 'will', 'to'), (), ('violence', 'riot', 'speech', 'words', 'crowd', 'city')),
                ('incite', 'insight', ('gives', 'give', 'gave'), (), ('book', 'life', 'into', 'deep')),
                ('prophesy', 'prophecy', ('a', 'the'), (), ('made', 'old', 'flood', 'about')),
                ('prophecy', 'prophesy', ('would', 'will', 'to'), (), ('saint', 'war', 'end')),
                ('racquet', 'racket', ('loud', 'a', 'the'), (), ('children', 'street', 'noise', 'made')),
                ('racket', 'racquet', ('tennis', 'his', 'her'), (), ('strung', 'strings')),
                ('slight', 'sleight', ('a',), ('of',), ('hand', 'magician', 'trick')),
                ('sleight', 'slight', ('a',), (), ('chance', 'rain', 'difference', 'small')),
                ('wrapped', 'rapt', ('sat', 'listened'), (), ('attention', 'story', 'audience', 'students')),
                ('rapt', 'wrapped', ('she', 'he', 'they'), (), ('gift', 'paper', 'colourful', 'box', 'colorful')),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix16 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist16 = [i for i in issues
                            if i.start == start]
                if _exist16:
                    if _fix16 in _exist16[0].suggestions:
                        _exist16[0].suggestions.remove(_fix16)
                    _exist16[0].suggestions.insert(0, _fix16)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix16], severity="warning"))
        # --- Round 17 confusables (slot-guarded, warning):
        # callous/callus, carat/caret, clique/click,
        # coma/comma, confidant/confident, moat/mote,
        # sighs/size, sink/sync, slay/sleigh, staid/stayed,
        # tolled/told, fir/fur.
        for _typed, _fix, _prevs, _nexts, _sent in (
                ('callus', 'callous', ('his', 'her', 'a', 'the'), ('remark', 'attitude', 'behaviour', 'behavior', 'words', 'disregard'), ('hurt', 'feelings', 'shocked', 'cruel')),
                ('callous', 'callus', ('a', 'the'), (), ('heel', 'hand', 'foot', 'formed', 'walking', 'skin')),
                ('caret', 'carat', ('two', 'one', 'a'), ('diamond', 'gold', 'ring'), ('diamond', 'gold')),
                ('carat', 'caret', ('a', 'the'), ('mark',), ('missing', 'word', 'proof')),
                ('click', 'clique', ('small', 'a', 'the'), ('of',), ('girls', 'school', 'group', 'ruled', 'exclusive')),
                ('clique', 'click', ('the', 'a', 'one'), ('of',), ('lock', 'mouse', 'button', 'shut', 'door')),
                ('comma', 'coma', ('a', 'the'), (), ('weeks', 'month', 'accident', 'patient', 'woke', 'lay')),
                ('coma', 'comma', ('a', 'the'), ('after', 'before'), ('word', 'list', 'sentence')),
                ('confident', 'confidant', ('her', 'his', 'my', 'their'), (), ('secret', 'told', 'shared', 'news', 'trust')),
                ('confidant', 'confident', ('felt', 'feel', 'feels', 'was', 'is', 'very', 'more'), (), ('exam', 'before', 'himself', 'herself')),
                ('mote', 'moat', ('deep', 'a', 'the'), (), ('castle', 'fort', 'water', 'surrounded', 'around')),
                ('moat', 'mote', ('a', 'the'), ('of',), ('dust', 'sunlight', 'eye')),
                ('size', 'sighs', ('what',), ('of',), ('relief', 'ended', 'gave')),
                ('sighs', 'size', ('the', 'what'), ('of',), ('shirt', 'shoes', 'large', 'small', 'dress')),
                ('sync', 'sink', (), ('the', 'a'), ('boat', 'ship', 'water', 'fills')),
                ('sink', 'sync', ('please', 'to', 'will'), ('your', 'the', 'my'), ('phone', 'computer', 'files', 'data', 'laptop', 'office')),
                ('sleigh', 'slay', ('to', 'will', 'would'), ('the', 'a'), ('dragon', 'monster', 'knight', 'hero')),
                ('slay', 'sleigh', ('a', 'the'), (), ('santa', 'reindeer', 'pulled', 'snow', 'rides')),
                ('stayed', 'staid', ('a', 'the', 'very'), ('and',), ('lady', 'serious', 'old', 'clothes', 'quiet')),
                ('staid', 'stayed', ('we', 'he', 'she', 'they', 'i'), (), ('hotel', 'village', 'home', 'nights', 'week')),
                ('told', 'tolled', ('bell',), (), ('noon', 'funeral', 'slowly', 'dead', 'church', 'king')),
                ('tolled', 'told', ('she', 'he', 'they', 'we'), ('me', 'us', 'him', 'her', 'them'), ('story', 'yesterday', 'truth')),
                ('fur', 'fir', ('the', 'a'), ('tree', 'trees'), ('green', 'winter', 'pine', 'hill', 'grow')),
                ('fir', 'fur', ('soft', 'thick', 'the'), (), ('cat', 'dog', 'back', 'coat', 'animal')),
                ):
            if low == _typed and \
                    (not _prevs or _plow in _prevs) and \
                    (not _nexts or nlow in _nexts) and \
                    (not _sent or _sent_en & set(_sent)) \
                    and _fix not in _sent_en:
                _fix17 = (_fix.capitalize()
                          if w[:1].isupper() else _fix)
                _exist17 = [i for i in issues
                            if i.start == start]
                if _exist17:
                    if _fix17 in _exist17[0].suggestions:
                        _exist17[0].suggestions.remove(_fix17)
                    _exist17[0].suggestions.insert(0, _fix17)
                else:
                    issues.append(_issue(
                        start, end, w, "confusable", "en",
                        [_fix17], severity="warning"))
        # borne in mind is correct; was borne in <place>
        # is born (round 12).
        if low == "borne" and _plow in ("was", "were") and \
                nlow in ("in", "on") and not (
                    idx + 2 < len(tokens) and
                    tokens[idx + 2][0].lower() == "mind") and \
                not any(i.start == start for i in issues):
            issues.append(_issue(
                start, end, w, "confusable", "en", ["born"],
                severity="warning"))
        # --- Round 18: common confusables, general guards ---
        # Benchmark-v1 driven (realistic frequency classes, not
        # benchmark items): possessive/contraction slots, common
        # pairs (through/threw, breath/breathe, chose/choose,
        # passed/past, beside/besides, fewer/less, amount/number,
        # maybe/may be, already/all ready, everyday/every day,
        # lead/led, counsel/council, ensure/insure, farther/
        # further, altogether/all together, awhile/a while),
        # en-GB licence/practice noun-verb split (warning), and
        # ESL grammar (didn't + past, very much + adjective,
        # verb + good/slow, prep collocations, gerund verbs).
        # Every rule is slot-guarded so the correct member in
        # its own slot never flags; warning unless certain.
        def _r18(fix, kind="confusable", sev="warning",
                 s0=None, e0=None):
            if any(i.start == (start if s0 is None else s0)
                   for i in issues):
                return
            _f = fix.capitalize() if w[:1].isupper() else fix
            issues.append(_issue(
                start if s0 is None else s0,
                end if e0 is None else e0,
                w, kind, "en", [_f], severity=sev))
        _n2 = (tokens[idx + 2][0].lower()
               if idx + 2 < len(tokens) else "")
        _sent18 = set(_en_lows)
        # you're + noun + is/are/was/were -> your
        if low == "you're" and nlow and nlow not in (
                "a", "an", "the", "welcome", "right", "wrong",
                "late", "early", "ready", "here", "there",
                "going", "coming", "looking", "doing") and \
                not nlow.endswith(("ing", "ed")) and \
                _n2 in ("is", "are", "was", "were", "has",
                        "have", "looks", "seems"):
            _r18("your", "homophone", "error")
        # your + the/a/an -> you're (always wrong)
        if low == "your" and nlow in ("the", "a", "an"):
            _r18("you're", "homophone", "error")
        # it's + possession noun -> its
        if low == "it's" and nlow in (
                "tail", "paw", "colour", "color", "name",
                "size", "shape", "weight", "price", "value",
                "owner", "mother", "father", "head", "body",
                "surface", "cover", "door", "roof", "walls",
                "legs", "eyes", "ears", "mouth", "nose",
                "fur", "skin", "voice", "sound", "smell",
                "taste", "place", "position", "duty", "job",
                "purpose", "meaning", "history", "future",
                "past", "present", "beginning", "end",
                "centre", "center", "edge", "side", "top",
                "bottom", "front", "back", "left", "right"):
            _r18("its", "homophone", "error")
        # advise in noun slot -> advice
        if low == "advise" and _plow in (
                "your", "my", "his", "her", "their", "our",
                "kind", "good", "valuable", "useful", "wise",
                "free", "legal", "medical", "professional",
                "some", "any", "much", "more", "best"):
            _r18("advice")
        if low == "advice" and _plow in (
                "please", "to", "will", "can", "could", "must",
                "should", "may") and nlow in (
                "me", "him", "her", "us", "them", "you"):
            _r18("advise")
        # principal/principle by slot
        if low == "principal" and _plow in (
                "important", "main", "basic", "fundamental",
                "general", "first", "moral", "guiding",
                "underlying", "chief") and _n2 in (
                "", "of", "is", "was", "in", "behind"):
            _r18("principle")
        if low == "principle" and nlow in (
                "spoke", "said", "announced", "told", "asked",
                "called", "visited", "arrived", "smiled"):
            _r18("principal")
        # compliments (verb, inanimate subject) -> complements
        if low == "compliments" and _plow in (
                "colour", "color", "style", "design", "dress",
                "shirt", "room", "decor", "flavour", "flavor",
                "pattern", "fabric", "curtain", "furniture",
                "outfit", "scarf", "tie", "hat", "shoes") and \
                nlow in ("your", "his", "her", "their", "my",
                         "the", "a"):
            _r18("complements")
        if low == "complement" and _plow in (
                "nice", "good", "great", "lovely", "kind",
                "sweet", "warm", "big", "best") and _n2 in (
                "on", "about", "for", ""):
            _r18("compliment")
        # through/threw by verb slot
        if low == "threw" and _plow in (
                "walked", "went", "passed", "came", "ran",
                "moved", "travelled", "traveled", "drove",
                "looked", "searched", "rode", "sailed",
                "flew", "jumped", "climbed", "pushed",
                "pulled", "carried", "sent", "brought",
                "took", "got", "followed", "crossed") and \
                nlow in ("the", "a", "an", "this", "that"):
            _r18("through")
        if low == "through" and _plow in (
                "he", "she", "they", "we", "i", "you") and \
                nlow in ("the", "a", "an", "his", "her",
                         "their", "my"):
            _r18("threw")
        # breath in verb slot -> breathe
        if low == "breath" and (_plow in (
                "not", "cannot", "can't", "couldn't", "don't",
                "didn't", "hardly", "barely", "never",
                "won't", "wouldn't", "shouldn't") or nlow in (
                "properly", "deeply", "easily", "freely",
                "slowly", "normally", "in", "out")):
            _r18("breathe")
        if low == "breathe" and _plow in (
                "deep", "a", "the", "one", "last", "fresh",
                "long", "short", "quick") and nlow in (
                "", "and", "of", "before", "after"):
            _r18("breath")
        # --- Round 19 en semantic/slot guards (warning) ---
        # affect in noun slot -> effect (a good affect)
        if low == "affect" and _plow in (
                "a", "an", "the", "good", "bad", "great",
                "strong", "positive", "negative", "side",
                "harmful", "desired", "immediate", "lasting",
                "no", "any", "little", "much"):
            _r18("effect")
        # accept after motion/quantifier -> except
        if low == "accept" and (_plow in (
                "came", "come", "comes", "went", "go",
                "arrived", "everyone", "everybody", "nobody",
                "all", "everything", "nothing", "anyone")
                or nlow == "for"):
            _r18("except")
        # counsel + meeting/members -> council
        if low == "counsel" and nlow in (
                "meeting", "members", "member", "election",
                "elections", "office", "chairman", "room"):
            _r18("council")
        # all ready + past participle -> already
        if low == "all" and nlow == "ready" and _n2 in (
                "finished", "done", "gone", "started",
                "left", "arrived", "eaten", "written",
                "read", "paid", "sent", "taken", "given"):
            _r18("already", "grammar", "warning",
                 s0=start, e0=nxt[2] if nxt else end)
        # dairy in writing slot -> diary; angle animate -> angel
        if low == "dairy" and (_sent18 & {
                "wrote", "writing", "write", "writes",
                "entry", "entries", "daily", "journal"}
                or _plow in ("her", "his", "my", "your")) \
                and not (_sent18 & {
                    "milk", "farm", "cow", "cows", "cheese",
                    "products", "shop"}):
            _r18("diary")
        if low == "angle" and nlow in (
                "drew", "sang", "flew", "appeared", "spoke",
                "smiled", "came", "stood", "watched",
                "guarded", "descended"):
            _r18("angel")
        # farer (rare comparative) as person object -> farmer;
        # wadding in wedding field -> wedding. Correct uses
        # (farer shore, cotton wadding) have no such slot.
        if low == "farer" and _sent18 & {
                "bring", "call", "ask", "asked", "told",
                "met", "meet", "help", "helped", "visit"}:
            _r18("farmer", "spelling")
        if low == "wadding" and _sent18 & {
                "yesterday", "evening", "invitation",
                "ceremony", "bride", "groom", "married",
                "talking", "attended", "celebrated"} \
                and not (_sent18 & {
                    "cotton", "cushion", "filled", "jacket",
                    "padding", "quilt"}):
            _r18("wedding", "spelling")
        # --- Round 20 en: fresh-frame confusable slots +
        # ESL grammar classes (warning unless certain) ---
        # man/woman/person of principal -> principle;
        # principal + verb (spoke/is) is the person, safe.
        if low == "principal" and _plow == "of" and \
                _sent18 & {"man", "woman", "person",
                           "matter", "honour", "honor"}:
            _r18("principle")
        # has/have to + plural noun -> two (numeral slot);
        # has to go/come (verb next) never flags.
        if low == "to" and _plow in ("has", "have", "had",
                                     "with") and nlow.endswith("s") \
                and nlow not in ("this", "is", "was") and \
                _n2 in ("and", "in", "at", "on", "with",
                        "who", "that", ""):
            _r18("two", "homophone")
        # come/go hear -> here (motion + place slot)
        if low == "hear" and _plow in (
                "come", "go", "comes", "went", "came",
                "sit", "stand", "stay", "wait") and nlow in (
                "and", "please", "now", "today", ""):
            _r18("here", "homophone")
        # sentence-initial Wear + be -> Where
        if low == "wear" and idx == 0 and nlow in (
                "are", "is", "was", "were", "do", "does",
                "did", "can", "will"):
            _r18("where", "homophone")
        # by plain (transport) -> plane; plain + noun safe
        if low == "plain" and _plow == "by" and nlow in (
                "to", "from", "for", "and", ""):
            _r18("plane", "homophone")
        # the hole + noun -> whole; hole in/of safe
        if low == "hole" and _plow in (
                "the", "a", "an", "this", "that") and nlow \
                and nlow not in ("in", "of", "was", "is",
                                 "had", "has"):
            _r18("whole", "homophone")
        # read/say/speak allowed -> aloud
        if low == "allowed" and _sent18 & {
                "read", "reads", "reading", "say", "says",
                "said", "speak", "speaks", "spoke", "sing",
                "sings", "recite", "pronounce"}:
            _r18("aloud", "homophone")
        # indefinite pronoun + PP + base verb -> 3sg
        # (Everyone in the class know -> knows)
        if low in EN_VERBS and low not in (
                "read", "put", "set", "cut", "hit", "shut",
                "let", "cost", "hurt", "be", "have") and \
                idx >= 2 and idx <= 5 and _plow not in (
                    "the", "a", "an", "my", "his", "her",
                    "their", "our", "your", "this", "that",
                    "to", "will", "can", "could", "must",
                    "should", "may", "would", "did", "do",
                    "does", "not", "and", "or") and \
                _en_lows[0] in (
                    "everyone", "everybody", "someone",
                    "somebody", "anyone", "anybody",
                    "nobody", "each") and "of" not in \
                _en_lows[:idx]:
            _r18(EN_VERBS[low], "subject-verb")
        # object pronoun in subject slot -> subject pronoun
        if idx == 0 and low in ("him", "her", "them",
                                "us", "me") and nlow in (
                "is", "are", "was", "were", "has", "have",
                "had", "will", "can", "could", "would",
                "should", "goes", "comes", "lives",
                "works", "studies", "plays", "likes",
                "wants", "needs", "knows"):
            _r18({"him": "he", "her": "she", "them": "they",
                  "us": "we", "me": "i"}[low], "grammar")
        # for + weekday/month/year point -> since;
        # since + duration (five years) -> for
        if low == "for" and nlow in (
                "monday", "tuesday", "wednesday",
                "thursday", "friday", "saturday",
                "sunday", "january", "february", "march",
                "april", "may", "june", "july", "august",
                "september", "october", "november",
                "december", "morning", "yesterday") and \
                _sent18 & {"been", "since", "ill", "sick",
                           "waiting", "living", "working",
                           "absent"}:
            _r18("since", "preposition")
        if low == "since" and nlow in (
                "two", "three", "four", "five", "six",
                "seven", "eight", "nine", "ten", "many",
                "several", "a") and _n2 in (
                "years", "months", "weeks", "days",
                "hours", "year", "month", "week", "day"):
            _r18("for", "preposition")
        # chose in imperative/modal slot -> choose
        if low == "chose" and (_plow in (
                "please", "to", "will", "can", "could", "must",
                "should", "may", "would") or (idx == 0 and
                nlow in ("a", "an", "the", "one", "your",
                         "wisely", "carefully"))):
            _r18("choose")
        if low == "choose" and _plow in (
                "yesterday", "she", "he", "they", "we", "i",
                "you") and _sent18 & {
                "yesterday", "last", "ago", "then"}:
            _r18("chose")
        # passed as noun after the -> past
        if low == "passed" and _plow == "the" and (
                text[end:end + 1] in (",", ".", ";") or
                nlow in ("people", "letters", "time", "life",
                         "history", "days", "years", "customs")):
            _r18("past")
        if low == "past" and _plow in (
                "he", "she", "they", "we", "i", "you") and \
                nlow in ("the", "a", "an", "his", "her",
                         "their", "my", "your") and _sent18 & {
                "exam", "examination", "test", "ball",
                "house", "shop", "gate", "school"}:
            _r18("passed")
        # dessert/desert by semantic field
        if low == "dessert" and (_plow in (
                "hot", "dry", "vast", "sandy", "empty",
                "barren", "wide") or _sent18 & {
                "camels", "camel", "sahara", "sand", "oasis",
                "dunes", "arid"}):
            _r18("desert")
        if low == "desert" and _plow in (
                "for", "after") and _sent18 & {
                "dinner", "lunch", "pudding", "ice", "cream",
                "sweet", "cake", "fruit", "meal", "ate",
                "eat", "had", "served"}:
            _r18("dessert")
        # Weather + pronoun -> Whether
        if low == "weather" and nlow in (
                "it", "you", "we", "he", "she", "they", "i",
                "or") and (_sent18 & {"or", "not", "whether"}
                           or idx == 0):
            _r18("whether")
        if low == "whether" and _plow in (
                "the", "today's", "bad", "good", "fine",
                "hot", "cold", "rainy") and nlow in (
                "is", "was", "changed", "seems", "forecast",
                "report", "today", "tomorrow"):
            _r18("weather")
        # beside/besides
        if low == "besides" and nlow in ("the", "a", "an") \
                and _sent18 & {
                "waited", "sat", "stood", "walked", "placed",
                "kept", "standing", "sitting", "waiting",
                "parked", "lying", "hanging"}:
            _r18("beside")
        if low == "beside" and idx == 0 and nxt is not None \
                and text[nxt[2]:nxt[2] + 1] == ",":
            _r18("besides")
        # fewer/less + countable/uncountable fields
        _UNCOUNT18 = (
            "sugar", "water", "money", "time", "rice", "oil",
            "salt", "information", "work", "traffic", "rain",
            "snow", "energy", "power", "food", "milk", "tea",
            "coffee", "air", "space", "room", "help",
            "advice", "knowledge", "experience", "patience",
            "effort", "interest", "attention", "support",
            "evidence", "research", "equipment", "furniture",
            "luggage", "homework", "pollution", "noise")
        _PLURAL18 = (
            "students", "people", "books", "cars", "children",
            "men", "women", "days", "years", "items", "words",
            "mistakes", "problems", "questions", "friends",
            "teachers", "schools", "houses", "members",
            "workers", "visitors", "customers", "patients",
            "players", "countries", "cities", "villages",
            "hours", "minutes", "seconds", "weeks", "months",
            "tickets", "seats", "rooms", "shops", "roads")
        if low == "fewer" and nlow in _UNCOUNT18:
            _r18("less")
        if low == "less" and nlow in _PLURAL18:
            _r18("fewer")
        # amount/number of ...
        if low == "number" and nlow == "of" and _n2 in \
                _UNCOUNT18:
            _r18("amount")
        if low == "amount" and nlow == "of" and _n2 in \
                _PLURAL18:
            _r18("number")
        # maybe / may be
        if low == "may" and nlow == "be" and idx == 0 and \
                _n2 in ("he", "she", "they", "we", "you", "i",
                        "it"):
            _r18("maybe", "grammar")
        if low == "maybe" and _plow in (
                "he", "she", "they", "we", "you", "i", "it") \
                and nlow in (
                "late", "busy", "ill", "sick", "ready",
                "happy", "sad", "tired", "angry", "wrong",
                "right", "true", "false", "coming", "going",
                "working", "sleeping", "there", "here"):
            _r18("may be", "grammar")
        # already / all ready
        if low == "all" and nlow == "ready" and _plow in (
                "have", "has", "had") and _n2.endswith("ed"):
            _r18("already", "grammar", "warning",
                 s0=start, e0=nxt[2] if nxt else end)
        if low == "already" and _plow in (
                "are", "is", "were", "was", "am") and \
                nlow in ("for", "to"):
            _r18("all ready", "grammar")
        # everyday / every day
        if low == "every" and nlow == "day" and _n2 in (
                "clothes", "life", "work", "routine", "items",
                "things", "objects", "language", "english",
                "shoes", "dress", "food", "activities",
                "problems", "situations", "conversations"):
            _r18("everyday", "grammar", "warning",
                 s0=start, e0=nxt[2] if nxt else end)
        if low == "everyday" and _plow in (
                "practises", "practices", "works", "studies",
                "plays", "walks", "runs", "reads", "writes",
                "goes", "comes", "exercises", "practise",
                "practice") and nlow in ("", "at", "in", "on"):
            _r18("every day", "grammar")
        # lead/led
        if low == "lead" and _plow in (
                "he", "she", "they", "we", "i", "you") and \
                nlow in ("the", "a", "an", "his", "her",
                         "their", "our", "my") and _sent18 & {
                "yesterday", "victory", "team", "army",
                "group", "procession", "meeting", "class",
                "last", "ago", "won", "victorious"}:
            _r18("led")
        if low == "led" and nlow in ("is", "was") and \
                _n2 in ("a", "an", "the", "heavy", "soft",
                        "grey", "gray", "poisonous"):
            _r18("lead")
        # counsel/council
        if low == "counsel" and _plow == "the" and nlow in (
                "approved", "decided", "met", "agreed",
                "voted", "announced", "elected", "passed",
                "rejected", "discussed"):
            _r18("council")
        if low == "council" and _plow in (
                "seek", "sought", "asked", "gave", "give",
                "legal", "wise", "good", "professional") and \
                nlow in ("from", "about", "on", ""):
            _r18("counsel")
        # capital/capitol
        if low == "capital" and nlow in (
                "building", "dome", "hill"):
            _r18("capitol")
        if low == "capitol" and _sent18 & {
                "king", "queen", "crowned", "dhaka",
                "bangladesh", "city", "country", "london",
                "paris", "delhi"} and nlow not in (
                "building", "dome", "hill"):
            _r18("capital")
        # en-GB licence/practice (warning, style)
        if low == "license" and _plow in (
                "a", "an", "the", "driving", "your", "my",
                "his", "her", "their", "trade", "valid",
                "new") and nlow in ("", "here", "please",
                                    "today", "now", "first"):
            _r18("licence")
        if low == "practise" and _plow in (
                "regular", "daily", "good", "more", "much",
                "speaking", "listening", "writing", "reading",
                "the", "a") and nlow in (
                "improves", "helps", "makes", "is", "was",
                "sessions", "tests", "exercises", ""):
            _r18("practice")
        if low == "practice" and _plow in (
                "must", "to", "will", "can", "could", "should",
                "please") and nlow.endswith("ing"):
            _r18("practise")
        # ensure/insure
        if low == "insure" and nlow == "that":
            _r18("ensure")
        if low == "ensure" and (_sent18 & {
                "against", "fire", "theft", "accident",
                "insurance"} or (nlow in (
                "your", "my", "his", "her", "their", "the",
                "a") and _n2 in (
                "house", "car", "property", "life", "health",
                "shop", "goods", "vehicle", "home"))):
            _r18("insure")
        # farther/further (warning, style)
        if low == "farther" and nlow in (
                "information", "details", "discussion",
                "education", "studies", "action", "notice",
                "help", "support", "research", "reading",
                "delay", "questions", "instructions"):
            _r18("further")
        if low == "further" and nlow in (
                "north", "south", "east", "west", "away",
                "down", "up", "along"):
            _r18("farther")
        # altogether / all together
        if low == "all" and nlow == "together" and idx == 0 \
                and nxt is not None and \
                text[nxt[2]:nxt[2] + 1] == ",":
            _r18("altogether", "grammar", "warning",
                 s0=start, e0=nxt[2])
        if low == "altogether" and _sent18 & {
                "sing", "sang", "come", "came", "go", "went",
                "work", "play", "stand", "sit", "let"} and \
                _plow in ("song", "us", "now", "please",
                          "everyone", "together"):
            _r18("all together", "grammar")
        # for awhile -> for a while
        if low == "awhile" and _plow == "for":
            _r18("a while", "grammar")
        # rare pairs, broadened semantic guards
        if low == "isle" and (_sent18 & {
                "altar", "church", "seats", "rows", "shop",
                "store", "supermarket", "plane", "wedding",
                "led", "walked", "down", "between"}):
            _r18("aisle")
        if low == "aisle" and _sent18 & {
                "island", "sea", "ocean", "beach", "coast",
                "boat", "shore"}:
            _r18("isle")
        if low == "alter" and _plow in ("the", "an", "a") \
                and _sent18 & {
                "priest", "church", "temple", "stood",
                "prayed", "sacrifice", "candle", "candles"}:
            _r18("altar")
        if low == "canvas" and _plow in (
                "workers", "they", "we", "he", "she",
                "volunteers", "members") and nlow in (
                "the", "a", "for"):
            _r18("canvass")
        if low == "cereal" and nlow in (
                "number", "killer", "code", "port"):
            _r18("serial")
        if low == "serial" and _sent18 & {
                "breakfast", "bowl", "milk", "ate", "eat",
                "morning"}:
            _r18("cereal")
        if low == "currant" and _sent18 & {
                "river", "water", "stream", "flow", "flows",
                "electric", "strong"}:
            _r18("current")
        if low == "current" and nlow in (
                "buns", "bun", "cake", "cakes", "jam",
                "jelly"):
            _r18("currant")
        if low == "discreet" and _sent18 & {
                "topics", "items", "parts", "separate",
                "units", "groups", "categories", "two",
                "three", "several"} and _plow in (
                "are", "is", "were", "was"):
            _r18("discrete")
        if low == "discrete" and _sent18 & {
                "secret", "matter", "affair", "private",
                "confidential"}:
            _r18("discreet")
        if low == "lessen" and _plow in ("the", "a", "an",
                                         "this", "that") \
                and nlow in ("was", "is", "seems", "today",
                             "yesterday"):
            _r18("lesson")
        if low == "lesson" and _plow in (
                "will", "to", "can", "could", "must",
                "should") and nlow in ("the", "a", "his",
                                       "her", "your"):
            _r18("lessen")
        if low == "peaked" and nlow in (
                "through", "at", "into", "over", "inside",
                "out"):
            _r18("peeked")
        if low == "peek" and _plow in (
                "mountain", "the", "a", "high", "snowy") \
                and nlow in ("is", "was", "of", "covered"):
            _r18("peak")
        if low == "prophet" and _sent18 & {
                "shop", "money", "made", "business", "sold",
                "profit", "taka", "dollars", "income"}:
            _r18("profit")
        if low == "profit" and _sent18 & {
                "spoke", "people", "god", "holy", "message",
                "preached"}:
            _r18("prophet")
        if low == "sale" and _sent18 & {
                "boat", "ship", "sail", "wind", "sea",
                "white", "mast"} and _plow in (
                "the", "a", "its", "his", "her"):
            _r18("sail")
        if low == "sail" and nlow in (
                "starts", "begins", "ends", "start", "begin") \
                and _sent18 & {
                "monday", "tuesday", "wednesday", "thursday",
                "friday", "saturday", "sunday", "shop",
                "discount", "offer", "tomorrow", "today"}:
            _r18("sale")
        if low == "tail" and (_plow in (
                "funny", "interesting", "long", "short",
                "good", "nice", "sad", "happy") or _sent18 & {
                "told", "story", "stories", "grandmother",
                "grandfather", "fairy"}):
            _r18("tale")
        if low == "tale" and _sent18 & {
                "dog", "cat", "wagged", "horse", "cow",
                "monkey", "bird"}:
            _r18("tail")
        if low == "weak" and _plow in (
                "next", "last", "this", "every", "coming",
                "following", "previous"):
            _r18("week")
        if low == "week" and _plow in (
                "very", "so", "too", "quite", "rather",
                "feeling", "felt", "feel", "is", "was",
                "are", "were", "became", "become"):
            _r18("weak")
        # ESL grammar: didn't/did + past -> base
        _PAST18 = {
            "knew": "know", "went": "go", "saw": "see",
            "ate": "eat", "wrote": "write", "came": "come",
            "took": "take", "gave": "give", "spoke": "speak",
            "broke": "break", "chose": "choose",
            "drove": "drive", "forgot": "forget",
            "got": "get", "thought": "think",
            "bought": "buy", "brought": "bring",
            "taught": "teach", "caught": "catch",
            "found": "find", "left": "leave", "felt": "feel",
            "kept": "keep", "slept": "sleep", "met": "meet",
            "paid": "pay", "said": "say", "told": "tell",
            "sold": "sell", "sent": "send", "built": "build",
            "lost": "lose", "won": "win", "ran": "run",
            "sat": "sit", "stood": "stand", "grew": "grow",
            "knew2": "know", "began": "begin",
            "drank": "drink", "sang": "sing", "swam": "swim",
            "wore": "wear", "tore": "tear", "stole": "steal",
            "woke": "wake", "rode": "ride", "drew": "draw",
            "flew": "fly", "threw": "throw", "understood":
            "understand", "became": "become", "did": "do",
            "had": "have", "made": "make", "heard": "hear",
            "held": "hold", "read2": "read", "spent": "spend",
            "meant": "mean", "dealt": "deal"}
        if low in _PAST18 and _plow in (
                "didn't", "don't", "doesn't", "did", "do",
                "does", "didnt", "dont", "doesnt"):
            _r18(_PAST18[low], "tense", "error")
        # very much + adjective -> very + adjective
        if low == "much" and _plow == "very" and nlow in (
                "happy", "sad", "glad", "tired", "pleased",
                "sorry", "angry", "hungry", "proud",
                "afraid", "busy", "ill",
                "sick", "weak", "strong", "beautiful",
                "difficult", "easy", "important", "careful"):
            _r18(nlow, "grammar", "warning",
                 s0=start, e0=nxt[2] if nxt else end)
        # verb + good -> well (not feel/look/sound good)
        if low == "good" and _plow in (
                "sing", "sings", "sang", "dance", "dances",
                "danced", "play", "plays", "played", "speak",
                "speaks", "spoke", "write", "writes", "wrote",
                "read", "reads", "draw", "draws", "drew",
                "cook", "cooks", "cooked", "drive", "drives",
                "drove", "swim", "swims", "swam", "run",
                "runs", "ran", "work", "works", "worked",
                "study", "studies", "studied", "teach",
                "teaches", "taught", "paint", "paints",
                "painted", "sew", "sews", "type", "types"):
            _r18("well", "grammar")
        # verb + slow -> slowly
        if low == "slow" and _plow in (
                "open", "close", "walk", "walks", "walked",
                "drive", "drives", "drove", "speak", "speaks",
                "spoke", "read", "reads", "write", "writes",
                "move", "moves", "moved", "eat", "eats",
                "ate", "drink", "drinks", "talk", "talks",
                "talked", "work", "works", "worked"):
            _r18("slowly", "grammar")
        # prep collocations
        _PREP18 = {
            ("interested", "on"): "in",
            ("interested", "for"): "in",
            ("succeeded", "on"): "in",
            ("succeed", "on"): "in",
            ("fond", "for"): "of",
            ("proud", "for"): "of",
            ("afraid", "from"): "of",
            ("depend", "in"): "on",
            ("depends", "in"): "on",
            ("married", "with"): "to",
            ("good", "in"): "at",
            ("bad", "in"): "at",
            ("different", "than"): "from",
            ("similar", "than"): "to",
            ("prefer", "than"): "to",
        }
        if (_plow, low) in _PREP18 and not (
                _plow == "good" and low == "in" and _n2 in (
                    "the", "a", "an", "this", "that")) and not (
                _plow == "married" and low == "with" and not (
                    idx >= 2 and tokens[idx - 2][0].lower() in (
                        "is", "was", "are", "were", "get",
                        "gets", "got", "be", "been"))):
            _r18(_PREP18[(_plow, low)], "preposition")
        # ordered for + a/the -> ordered a/the
        if low == "for" and _plow in (
                "ordered", "order", "orders", "requested",
                "request") and nlow in ("a", "an", "the"):
            _r18("", "preposition")
        # gerund verbs + to + verb -> -ing (past forms too)
        if low == "to" and _plow in (
                "avoided", "denied", "kept", "enjoyed",
                "finished", "suggested", "admitted",
                "considered", "imagined", "missed",
                "postponed", "delayed", "recommended",
                "keep", "keeps") and nxt is not None and \
                (nlow in EN_VERBS or nlow in ("smoke", "drink", "eat", "sleep", "work", "study", "play", "talk", "meet", "steal")):
            _ing18 = nlow + "ing" if not nlow.endswith("e") \
                else nlow[:-1] + "ing"
            if nlow.endswith("ie"):
                _ing18 = nlow[:-2] + "ying"
            _r18(_ing18, "grammar", "warning",
                 s0=start, e0=nxt[2])
        # remember + to + verb + before -> -ing
        if low == "to" and _plow in (
                "remember", "remembered", "remembers") and \
                nxt is not None and (nlow in EN_VERBS or nlow in ("smoke", "drink", "eat", "sleep", "work", "study", "play", "talk", "meet", "steal")) and \
                _sent18 & {"before", "previously", "earlier"}:
            _ing18 = nlow + "ing" if not nlow.endswith("e") \
                else nlow[:-1] + "ing"
            _r18(_ing18, "grammar", "warning",
                 s0=start, e0=nxt[2])
        # stopped + to + verb + past-time -> -ing (warning)
        if low == "to" and _plow in ("stopped", "stop",
                                     "stops") and \
                nxt is not None and (nlow in EN_VERBS or nlow in ("smoke", "drink", "eat", "sleep", "work", "study", "play", "talk", "meet", "steal")) and \
                _sent18 & {"yesterday", "ago", "last"}:
            _ing18 = nlow + "ing" if not nlow.endswith("e") \
                else nlow[:-1] + "ing"
            _r18(_ing18, "grammar", "warning",
                 s0=start, e0=nxt[2])
        # --- Round 9 ESL rules (warning unless certain) ---
        # patients is a virtue -> patience (sentence start)
        if low == "patients" and idx == 0 and \
                nlow in ("is", "was") and \
                not any(i.start == start for i in issues):
            issues.append(_issue(
                start, end, w, "homophone", "en",
                ["Patience"], severity="warning"))
        # prefer X than Y -> prefer X to Y
        if low == "than" and "prefer" in _en_lows[:idx] and \
                not any(i.start == start for i in issues):
            issues.append(_issue(
                start, end, w, "preposition", "en", ["to"],
                severity="warning"))
        # enjoy/finish/practice/avoid/mind + to + verb -> -ing
        if low == "to" and _plow in (
                "enjoy", "enjoys", "enjoyed", "finish",
                "finishes", "finished", "practice",
                "practise", "practises", "avoid", "avoids",
                "mind", "consider", "imagine", "risk",
                "deny", "admit", "fancy", "miss",
                "postpone", "delay", "suggest",
                "recommend") and nxt is not None and \
                nlow in EN_VERBS:
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "grammar", "en", [_en_ing(nlow)],
                severity="warning",
                explanation="এই ক্রিয়ার পরে -ing হয়, "
                            "to + ক্রিয়া নয়।"))
        # make/let + pronoun + to + verb -> bare verb
        if low == "to" and _plow in (
                "him", "her", "them", "me", "us", "you",
                "it") and idx >= 2 and tokens[idx - 2][0] \
                .lower() in ("make", "let", "made", "lets",
                             "making") and nxt is not None:
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "grammar", "en", [nxt[0]],
                severity="warning",
                explanation="make/let-এর পরে to লাগে না।"))
        # speaks English good -> well (sentence-final good
        # after a language/subject or activity verb)
        if low == "good" and nxt is None and (
                _plow in ("english", "bangla", "bengali",
                          "hindi", "arabic", "football",
                          "cricket", "music", "maths",
                          "math")
                or _plow in ("speak", "speaks", "play",
                             "plays", "sing", "sings",
                             "write", "writes", "read",
                             "reads", "dance", "dances",
                             "cook", "cooks", "drive",
                             "drives", "swim", "swims")):
            issues.append(_issue(
                start, end, w, "grammar", "en", ["well"],
                severity="warning",
                explanation="ক্রিয়ার পরে well বসে, "
                            "good নয়।"))
        # everyday as adverb -> every day (an everyday dress
        # is the adjective and stays)
        if low == "everyday" and _plow not in (
                "an", "the", "my", "your", "his", "her",
                "this", "that", "our", "their") and (
                nxt is None or nlow in (
                    "at", "in", "on", "before", "after")):
            issues.append(_issue(
                start, end, w, "grammar", "en",
                ["every day"], severity="warning",
                explanation="প্রতিদিন অর্থে every day "
                            "আলাদা লিখতে হয়।"))
        # apart of -> a part of
        if low == "apart" and nlow == "of":
            issues.append(_issue(
                start, end, w, "grammar", "en",
                [("A part" if w[:1].isupper()
                  else "a part")], severity="warning"))
        # Beside English/rice, ... -> Besides (bare noun at
        # sentence start; beside the river stays)
        if low == "beside" and idx == 0 and \
                nlow not in ("the", "a", "an", "my",
                             "your", "his", "her", "this",
                             "that", ""):
            issues.append(_issue(
                start, end, w, "grammar", "en",
                ["Besides"], severity="warning",
                explanation="এছাড়া অর্থে besides হয়।"))
        # between the three/four... -> among (warning:
        # between with 3+ is also heard)
        if low == "between" and nlow == "the" and \
                idx + 2 < len(tokens) and tokens[
                    idx + 2][0].lower() in (
                        "three", "four", "five", "six",
                        "seven", "eight", "nine", "ten",
                        "many", "all"):
            issues.append(_issue(
                start, end, w, "preposition", "en",
                ["among"], severity="warning"))
        # the man which -> who; the book who -> which
        if low == "which" and _plow in (
                "man", "woman", "girl", "boy", "teacher",
                "student", "person", "people", "friend",
                "sister", "brother", "mother", "father",
                "doctor", "writer", "singer", "player",
                "child", "children", "men", "women"):
            issues.append(_issue(
                start, end, w, "grammar", "en", ["who"],
                severity="warning"))
        if low == "who" and _plow in (
                "book", "pen", "phone", "car", "house",
                "bag", "letter", "story", "film", "song",
                "idea", "thing", "table", "chair",
                "computer", "school", "city", "village",
                "river", "road"):
            issues.append(_issue(
                start, end, w, "grammar", "en", ["which"],
                severity="warning"))
        # between you and I -> me
        if w == "I" and _plow == "and" and \
                "between" in _sent_en:
            issues.append(_issue(
                start, end, w, "grammar", "en", ["me"],
                severity="warning"))
        # double negative: do not have no money -> any
        if low == "no" and _plow in (
                "have", "has", "had", "want", "wants",
                "need", "needs", "get", "got") and \
                _sent_en & {"not", "n't", "don't",
                            "doesn't", "didn't", "can't",
                            "cannot", "never"}:
            issues.append(_issue(
                start, end, w, "grammar", "en", ["any"],
                severity="warning",
                explanation="এক বাক্যে দুইবার না-বোধক "
                            "হয় না।"))
        # if/when/unless + pronoun + will + verb -> present
        if low == "will" and _plow in (
                "i", "you", "we", "they", "he", "she",
                "it") and idx >= 2 and tokens[idx - 2][0] \
                .lower() in ("if", "when", "unless",
                             "after", "before", "until",
                             "as") and not (
                idx >= 3 and tokens[idx - 3][0].lower() in (
                    "know", "knows", "knew", "wonder",
                    "wonders", "wondered", "ask", "asks",
                    "asked", "sure", "see", "tell", "tells",
                    "told", "remember", "forget", "check",
                    "decide", "understand")) and \
                nxt is not None and nlow in EN_VERBS:
            _verb = EN_VERBS[nlow] if _plow in (
                "he", "she", "it") else nlow
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "tense", "en", [_verb],
                severity="warning",
                explanation="if/when-এর পরে will নয়, "
                            "present tense হয়।"))
        # play the football/cricket -> play football
        if low == "the" and nlow in (
                "football", "cricket", "tennis",
                "badminton", "chess", "basketball",
                "volleyball", "hockey") and _plow in (
                "play", "plays", "playing", "played"):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "article", "en", [nxt[0]],
                severity="warning"))
        # at the night -> at night
        if low == "the" and nlow == "night" and \
                _plow == "at":
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "article", "en", ["night"],
                severity="warning"))
        # protect the nature -> nature (in the nature of
        # is a fixed phrase and stays)
        if low == "the" and nlow == "nature" and \
                _plow in ("protect", "save", "love",
                          "respect", "enjoy", "destroy",
                          "harm") and not (
                    idx + 2 < len(tokens) and tokens[
                        idx + 2][0].lower() == "of"):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "article", "en", ["nature"],
                severity="warning"))
        # enough big -> big enough
        if low == "enough" and nlow in EN_MORE_ADJ:
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "grammar", "en",
                [nxt[0] + " enough"], severity="warning",
                explanation="enough বিশেষণের পরে বসে।"))
        # have/has + base verb -> have/has + participle
        # (I have go -> I have gone; she have go -> has gone)
        if low in ("have", "has", "had") and \
                _plow not in ("could", "would", "should",
                              "might", "must", "will") and \
                nxt is not None and nlow in EN_VERBS:
            _part = {
                "go": "gone", "see": "seen", "do": "done",
                "eat": "eaten", "write": "written",
                "speak": "spoken", "break": "broken",
                "choose": "chosen", "drive": "driven",
                "forget": "forgotten", "give": "given",
                "take": "taken", "sing": "sung",
                "begin": "begun", "drink": "drunk",
                "swim": "swum", "wear": "worn",
                "tear": "torn", "grow": "grown",
                "know": "known", "throw": "thrown",
                "fly": "flown", "draw": "drawn",
                "fall": "fallen", "hide": "hidden",
                "bite": "bitten", "ride": "ridden",
                "shake": "shaken", "steal": "stolen",
                "wake": "woken", "freeze": "frozen",
                "beat": "beaten",
            }.get(nlow) or EN_PAST.get(nlow)
            if _part and _part != nlow:
                _aux = low
                if _plow in ("he", "she", "it"):
                    _aux = "has"
                elif _plow in ("i", "you", "we", "they"):
                    _aux = "have" if low != "had" else "had"
                issues.append(_issue(
                    start, nxt[2], text[start:nxt[2]],
                    "tense", "en",
                    [(_aux.capitalize()
                      if w[:1].isupper() else _aux)
                     + " " + _part],
                    severity="warning",
                    explanation="have/has-এর পরে past "
                                "participle হয়।"))
        if low == "whose" and nlow.endswith("ing"):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", [("Who's" if w[:1].isupper() else "who's")]))
        if low == "lead" and any(x in _en_lows for x in (
                "yesterday", "ago", "last")):
            issues.append(_issue(start, end, w, "tense", "en",
                                 ["led"], severity="warning"))
        if low == "fair" and _plow in (
                "the", "pay", "paid") and any(
                x in _en_lows for x in (
                    "bus", "train", "ticket", "gate")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["fare"],
                                 severity="warning"))
        if low == "pair" and _plow in ("a", "an") and \
                nlow != "of" and any(x in _en_lows for x in (
                    "eat", "ate", "lunch", "fruit", "apple")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["pear"],
                                 severity="warning"))
        # few + uncountable -> little; little + plural -> few
        if low == "few" and nlow in EN_UNCOUNTABLE_BASE:
            issues.append(_issue(start, end, w, "uncountable",
                                 "en", [("Little" if w[:1].isupper() else "little")]))
        if low == "little" and nlow.endswith("s") and \
                nlow not in EN_UNCOUNTABLE_BASE and \
                nlow not in EN_PLURAL_WAS_GUARD and \
                _plow in ("has", "have", "had", "very",
                          "only", "so", "too"):
            issues.append(_issue(start, end, w, "uncountable",
                                 "en", ["few"],
                                 severity="warning"))
        # many + peoples -> people (peoples = nations is
        # correct without a quantifier, left alone)
        if low == "peoples" and _plow in (
                "many", "much", "few", "several"):
            issues.append(_issue(start, end, w, "uncountable",
                                 "en", ["people"],
                                 severity="warning"))
        # Round 10 ESL: each/every + plural noun -> singular
        # (each students -> each student); one of the +
        # singular -> plural; modal + pronoun + 3sg verb ->
        # base (Can he speaks? -> speak); less + countable
        # plural -> fewer (warning).
        if low in ("each", "every") and nxt is not None and \
                nlow.endswith("s") and not nlow.endswith(
                    ("ss", "us", "is")) and \
                nlow not in EN_PLURAL_WAS_GUARD:
            _sing = nlow[:-3] + "y" if nlow.endswith("ies") \
                else nlow[:-2] if nlow.endswith(
                    ("ches", "shes", "xes", "ses", "zes")) \
                else nlow[:-1]
            if en_checker is None or en_checker.known(_sing):
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "grammar", "en",
                    [_sing], severity="warning",
                    explanation="each/every-এর পরে একবচন হয়।"))
        if low == "the" and idx >= 2 and tokens[idx - 2][0] \
                .lower() == "one" and _plow == "of" and \
                nxt is not None and not nlow.endswith("s") \
                and nlow not in ("best", "first", "same",
                                 "only", "most", "last"):
            _plur = nlow + ("es" if nlow.endswith(
                ("s", "x", "z", "ch", "sh")) else "s")
            if nlow.endswith("y") and len(nlow) > 1 and \
                    nlow[-2] not in "aeiou":
                _plur = nlow[:-1] + "ies"
            if en_checker is None or en_checker.known(_plur):
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "grammar", "en",
                    [_plur], severity="warning",
                    explanation="one of the-এর পরে বহুবচন হয়।"))
        # Round 21 en: one of the best player -> players
        if low == "the" and idx >= 2 and tokens[idx - 2][0] \
                .lower() == "one" and _plow == "of" and \
                nlow in ("best", "first", "last", "finest",
                         "greatest", "biggest", "smallest",
                         "oldest", "youngest", "richest",
                         "poorest", "happiest", "busiest",
                         "easiest", "hardest", "strongest",
                         "weakest", "fastest", "slowest") and \
                idx + 2 < len(tokens):
            _n21 = tokens[idx + 2]
            _nl21 = _n21[0].lower()
            if not _nl21.endswith("s") and _nl21 not in (
                    "one", "day", "time", "way", "thing"):
                _pl21 = _nl21 + ("es" if _nl21.endswith(
                    ("s", "x", "z", "ch", "sh")) else "s")
                if _nl21.endswith("y") and len(_nl21) > 1 \
                        and _nl21[-2] not in "aeiou":
                    _pl21 = _nl21[:-1] + "ies"
                if en_checker is None or \
                        en_checker.known(_pl21):
                    issues.append(_issue(
                        _n21[1], _n21[2], _n21[0], "grammar",
                        "en", [_pl21], severity="warning",
                        explanation="one of the-এর পরে "
                                    "বহুবচন হয়।"))
        # by my own -> on my own (by + possessive + own)
        if low == "by" and nlow in (
                "my", "your", "his", "her", "our", "their") \
                and idx + 2 < len(tokens) and tokens[
                    idx + 2][0].lower() == "own":
            issues.append(_issue(
                start, end, w, "preposition", "en", ["on"],
                severity="warning"))
        # five hundreds taka -> five hundred (number +
        # hundreds/thousands/millions + noun)
        if low in ("hundreds", "thousands", "millions",
                   "billions", "dozens") and _plow in (
                "one", "two", "three", "four", "five", "six",
                "seven", "eight", "nine", "ten", "eleven",
                "twelve", "twenty", "thirty", "forty",
                "fifty", "sixty", "seventy", "eighty",
                "ninety", "a", "an") and nlow not in (
                "of", ""):
            issues.append(_issue(
                start, end, w, "grammar", "en", [low[:-1]],
                severity="warning",
                explanation="সংখ্যার পরে hundred/thousand "
                            "একবচনে থাকে।"))
        # bare this pain -> bear (bare + pain/cold/hunger)
        if low == "bare" and _plow in (
                "can't", "cannot", "can", "couldn't",
                "could", "to", "not") and nlow in (
                "this", "the", "it", "that"):
            issues.append(_issue(
                start, end, w, "confusable", "en", ["bear"],
                severity="warning"))
        # complemented her on -> complimented (person + on)
        if low in ("complemented", "complements",
                   "complementing", "complement") and nlow in (
                "her", "him", "me", "us", "them", "you") \
                and idx + 2 < len(tokens) and tokens[
                    idx + 2][0].lower() in ("on", "for"):
            issues.append(_issue(
                start, end, w, "confusable", "en",
                ["compliment" + low[len("complement"):]],
                severity="warning"))
        if low == "less" and nxt is not None and nlow in (
                "people", "students", "books", "children",
                "days", "friends", "cars", "members",
                "problems", "questions", "words", "things"):
            issues.append(_issue(
                start, end, w, "grammar", "en",
                [("Fewer" if w[:1].isupper() else "fewer")],
                severity="warning",
                explanation="গোনা যায় এমন জিনিসে fewer হয়।"))
        # Does he goes -> go (aux two tokens back, question);
        # Can he speaks? -> speak (modal two tokens back).
        if low in EN_VERB_3SG and idx >= 2 and tokens[
                idx - 2][0].lower() in (
                    "does", "do", "did", "can", "could",
                    "may", "might", "must", "shall",
                    "should", "will", "would") and \
                _plow in ("i", "you", "he", "she", "it",
                          "we", "they"):
            issues.append(_issue(start, end, w, "subject-verb",
                                 "en", [EN_VERB_3SG[low]]))
        # Round 22 last-token slots: on/at 2020 -> in,
        # not seen him late -> lately.
        if nxt is None and low in ("at", "on") and re.match(
                r"\s+(19|20)\d\d\b", text[end:end + 8]):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", ["in"],
                                 severity="warning"))
        if nxt is None and low == "late" and prev is not None \
                and prev[0].lower() in (
                    "me", "him", "her", "them", "us", "you",
                    "it") and {t[0].lower() for t in tokens} & {
                    "not", "n't", "haven't", "hasn't",
                    "hadn't", "never", "don't", "doesn't",
                    "didn't"}:
            issues.append(_issue(start, end, w, "grammar",
                                 "en", ["lately"],
                                 severity="warning"))
        if nxt is None:
            continue
        nlow = nxt[0].lower()
        # a/an agreement
        if low in ("a", "an") and nxt[3] == "en":
            # "yoo"-sound uni- words take a (a university), but
            # un- words take an (an unincorporated town).
            vowel_sound = nlow[:1] in "aeiou" and not nlow.startswith(
                ("univ", "union", "uniq", "unit", "unif", "unisex",
                 "unison", "unilater", "use", "usu", "euro", "util", "utensil",
                 "one", "once"))
            if nlow.startswith(("hour", "honest", "heir", "honour",
                                "honor")):
                vowel_sound = True
            want = "an" if vowel_sound else "a"
            if nlow in ("historic", "historical", "hotel"):
                want = low  # an historic / a historic both used
            if low != want and not nxt[0].isupper() and \
                    nlow not in EN_UNCOUNTABLE_BASE and \
                    nlow not in EN_UNCOUNTABLE:
                sug = want.capitalize() if w[:1].isupper() else want
                issues.append(_issue(start, end, w, "article",
                                     "en", [sug]))
        # be/do agreement + subject-verb. Guards (round 4):
        # aux before pronoun = question inversion (Did she go?
        # Will he come?) and past-time markers belong to the
        # tense rule (She come last night -> came, not comes).
        _aux_before = prev is not None and prev[0].lower() in (
            "did", "do", "does", "will", "can", "could", "may",
            "might", "must", "shall", "should", "would", "is",
            "are", "was", "were", "has", "have", "had")
        _lows_all = [t[0].lower() for t in tokens]
        _past_time = "yesterday" in _lows_all or "ago" in _lows_all \
            or any(a == "last" and b in (
                "night", "week", "month", "year", "evening",
                "morning", "monday", "tuesday", "wednesday",
                "thursday", "friday", "saturday", "sunday")
                for a, b in zip(_lows_all, _lows_all[1:]))
        fix = EN_BE_FIX.get((low, nlow))
        if fix and not _aux_before and not (
                prev is not None
                and prev[0].lower() == "and"):
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", [fix]))
        elif low in ("he", "she", "it") and nlow in EN_VERBS \
                and nlow not in (
                    # past == base spelling: He read/put/cut
                    # is correct past, never flag (round 11 FP).
                    "read", "put", "set", "cut", "hit", "shut",
                    "let", "cost", "hurt", "split", "spread",
                    "broadcast", "forecast", "bet", "bid",
                    "burst", "cast", "fit", "quit", "rid",
                    "shed", "slit", "thrust", "upset", "wed") \
                and not _aux_before and not _past_time:
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en",
                                 [EN_VERBS[nlow]]))
        elif low in ("they", "we", "you") and nlow in EN_VERB_3SG \
                and not _aux_before:
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en",
                                 [EN_VERB_3SG[nlow]]))
        # He does not likes -> like (auxiliary already carries -s)
        if low in ("does", "do", "did") and nlow == "not" \
                and idx + 2 < len(tokens):
            v = tokens[idx + 2]
            if v[0].lower() in EN_VERB_3SG:
                issues.append(_issue(
                    v[1], v[2], v[0], "subject-verb", "en",
                    [EN_VERB_3SG[v[0].lower()]]))
        if (low in ("many", "much", "more")
                or (low == "of" and _plow in ("lots",
                                              "plenty"))) \
                and nlow == "works":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "uncountable", "en", ["work"]))
        # --- Homophones (guarded contexts only) -------------------
        def _cap(sug, orig=w):
            return sug.capitalize() if orig[:1].isupper() else sug
        if low == "their" and nlow in ("is", "are", "was", "were"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("there")]))
        elif low == "their" and nlow.endswith("ing") \
                and len(nlow) > 4 and not (
                    idx + 2 < len(tokens)
                    and tokens[idx + 2][0].lower().endswith("s")):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("they're")]))
        elif low == "your" and (nlow == "welcome"
                                or (nlow in EN_YOURE_ADJ and (
                                    idx + 2 >= len(tokens)
                                    or text[nxt[2]:nxt[2] + 1]
                                    in (".", "!", "?", ",")))
):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("you're")]))
        elif low == "its" and nlow in ("a", "an", "the", "not",
                                       "very", "so", "too", "really"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("it's")]))
        elif low == "it's" and nlow in EN_POSSESSIVE_NOUNS:
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("its")]))
        elif low == "then" and prev is not None and \
                prev[0].lower() in EN_COMPARATIVES | {"more", "less",
                                                      "rather",
                                                      "other"}:
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["than"]))
        elif low == "than" and prev is not None and \
                prev[0].lower() in ("and", "but", "so"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["then"], severity="warning"))
        elif low == "effect" and prev is not None and \
                prev[0].lower() in ("will", "can", "could", "may",
                                    "might", "to", "would", "shall"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["affect"]))
        elif low == "affect" and prev is not None and \
                prev[0].lower() in ("the", "an", "a", "positive",
                                    "negative", "bad", "good",
                                    "great", "big", "huge"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["effect"]))
        elif low == "their" and prev is not None and \
                prev[0].lower() in ("go", "going", "come", "coming",
                                    "went", "arrive", "arrived") \
                and nxt is not None and nxt[0] in (".",):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["there"]))
        elif low == "to" and nlow in ("much", "many", "late",
                                      "early", "far", "big", "small",
                                      "hot", "cold", "expensive",
                                      "heavy", "tired", "busy",
                                      "difficult", "easy", "long",
                                      "short", "young", "old",
                                      "rich", "poor", "happy",
                                      "sad", "weak", "strong",
                                      "high", "low", "fast",
                                      "slow", "hard", "soft",
                                      "dark", "bright", "dirty",
                                      "clean", "hungry", "thirsty",
                                      "sick", "angry", "afraid",
                                      "careful", "good", "bad",
                                      "beautiful", "important") \
                and _plow not in ("accustomed", "used",
                                  "adapted", "immune") \
                and not (prev is not None
                         and prev[0][:1].isupper()):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["too"]))
        # go/come ... their at sentence end handled above via nxt;
        # token stream has no punctuation, so also check raw text:
        if low == "their" and prev is not None and \
                prev[0].lower() in ("go", "going", "come", "coming",
                                    "went", "arrive", "arrived") \
                and (text[end:end + 1] in (".", "!", "?", "")
                     or nlow in ("tomorrow", "today", "now",
                                 "soon", "tonight")):
            if not any(i.start == start for i in issues):
                issues.append(_issue(start, end, w, "homophone",
                                     "en", ["there"]))
        # Pronoun be/have agreement: We was / I are / they has
        if low in ("we", "they", "you") and nlow == "was":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["were"]))
        if low in ("i", "he", "she", "it") and nlow == "were" \
                and _plow not in ("if", "wish", "though",
                                  "suppose"):
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["was"]))
        if low in ("we", "they", "you") and nlow == "is":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["are"]))
        if low in ("he", "she", "it") and nlow == "are":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["is"]))
        if low in ("we", "they", "you", "i") and nlow == "has":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["have"]))
        if low in ("he", "she", "it") and nlow == "have":
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["has"]))
        # --- Subject-verb harder cases ----------------------------
        if low.endswith("s") and low not in EN_PLURAL_WAS_GUARD \
                and not (
                    # Head noun + of + plural: the sight of
                    # the mountains was (round 12 FP audit).
                    (_plow == "of" and idx >= 2 and not
                     tokens[idx - 2][0].lower().endswith("s"))
                    or (idx >= 3 and tokens[idx - 2][0].lower()
                        == "of" and not tokens[idx - 3][0]
                        .lower().endswith("s"))) \
                and nlow == "was" and len(low) > 3 \
                and not low.endswith(("ss", "us", "is")) \
                and not (w[:1].isupper() and en_checker is not None
                         and en_checker.words
                         and low[:-1] not in en_checker.words
                         and low[:-2] not in en_checker.words):
            # Capitalised s-final subject with no dictionary
            # singular is a name (Thomas was..., Meggs was...),
            # not a plural; real plurals (Dogs/Classes was,
            # singular in the dictionary) still flag.
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", ["were"]))
        if low in ("each", "everyone", "everybody", "someone",
                   "somebody", "anyone", "anybody", "nobody") \
                and nlow in ("have", "are", "were"):
            fix = {"have": "has", "are": "is", "were": "was"}[nlow]
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en", [fix]))
        if low == "of" and prev is not None and \
                prev[0].lower() in ("each", "one", "every") \
                and nlow in ("the", "these", "those", "my",
                             "your", "his", "her", "their"):
            # each of the boys have -> has (verb after the noun)
            after = tokens[idx + 3] if idx + 3 < len(tokens) else None
            if after is not None and after[0].lower() in (
                    "have", "are", "were"):
                fix = {"have": "has", "are": "is",
                       "were": "was"}[after[0].lower()]
                issues.append(_issue(after[1], after[2], after[0],
                                     "subject-verb", "en", [fix]))
        # --- Tense -------------------------------------------------
        # Past-time marker + present verb -> past form, for
        # pronoun and noun subjects, base and 3rd-person forms
        # (He goes yesterday / She come last night).
        _base_of = low if low in EN_VERBS else EN_VERB_3SG.get(low)
        if low in ("has", "have", "had", "is", "are", "am",
                   "was", "were") and (
                nlow.endswith(("ed", "en")) or nlow in (
                    "gone", "done", "seen", "been", "taken",
                    "given", "written", "eaten", "known",
                    "come", "run", "become")):
            _base_of = None  # auxiliary, not main verb
        if _past_time and _base_of and prev is not None and \
                prev[0].lower() not in (
                    # adjective + noun (the new plan yesterday)
                    # is not a verb subject (round 14 FP).
                    "new", "old", "big", "small", "good", "first",
                    "last", "next", "same", "whole", "main",
                    "great", "important") and not any(
                t[0].lower() in ("did", "do", "does")
                for t in tokens[max(0, idx - 3):idx]) and (
                prev[0].lower() in ("i", "he", "she", "we", "they",
                                    "you", "it")
                or (idx >= 2 and tokens[idx - 2][0].lower() in (
                    "the", "a", "an", "my", "his", "her", "their",
                    "our", "your", "this", "that"))):
            _past = _en_past_of(_base_of)
            if _past and _past != low:
                issues.append(_issue(start, end, w, "tense", "en",
                                     [_cap(_past)]))
        if low in EN_PARTICIPLE and prev is not None and \
                prev[0].lower() in ("have", "has", "had"):
            issues.append(_issue(start, end, w, "tense", "en",
                                 [EN_PARTICIPLE[low]]))
        # did/modal/to + past or 3rd-person form -> base form.
        # did can sit two tokens back in questions (Did you went?)
        _prev_lows = [t[0].lower() for t in tokens[max(0, idx - 2):idx]]
        if low in _EN_PAST_TO_BASE and not (
                low == "found" and nlow in ("a", "an", "the")) and (
                "did" in _prev_lows
                or (prev is not None and prev[0].lower() in (
                    "will", "can", "could", "may", "might", "must",
                    "shall", "should", "would", "to"))):
            issues.append(_issue(start, end, w, "tense", "en",
                                 [_EN_PAST_TO_BASE[low]]))
        elif low in EN_VERB_3SG and "did" in _prev_lows:
            issues.append(_issue(start, end, w, "tense", "en",
                                 [EN_VERB_3SG[low]]))
        # --- Uncountable / ESL ------------------------------------
        if low in ("a", "an") and (nlow in EN_UNCOUNTABLE_BASE
                or EN_UNCOUNTABLE.get(nlow) in
                EN_UNCOUNTABLE_BASE) \
                and not (idx + 2 < len(tokens) and tokens[
                    idx + 2][0].lower() in (
                        "company", "engineer", "developer",
                        "industry", "firm", "product", "system",
                        "application", "tool", "platform",
                        "service", "solution", "business",
                        "shop", "store", "market", "job",
                        "career", "course", "degree", "job")):
            issues.append(_issue(
                start, end, w, "uncountable",
                "en", [_cap("some")], severity="warning"))
        if low == "more" and nlow in EN_COMPARATIVES:
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "collocation",
                "en", [_cap(nlow)], severity="warning"))
        # most + superlative (most tallest), more + short
        # adjective before than (more wide than -> wider),
        # as + adjective + than (-> as).
        if low == "most" and nlow in EN_SUPERLATIVES:
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "comparative",
                "en", [_cap(nlow)], severity="warning"))
        if low == "more" and nlow in EN_MORE_ADJ and (
                (idx + 2 < len(tokens)
                 and tokens[idx + 2][0].lower() == "than")
                or idx + 2 >= len(tokens)
                or text[nxt[2]:nxt[2] + 1] in (".", "!", "?", ",")):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "comparative",
                "en", [_cap(EN_MORE_ADJ[nlow])],
                severity="warning"))
        if low == "than" and prev is not None and idx >= 2 \
                and tokens[idx - 2][0].lower() == "as":
            issues.append(_issue(start, end, w, "comparative",
                                 "en", ["as"], severity="warning"))
        if low in ("did", "do", "does") and nlow == "a" :
            after = tokens[idx + 2] if idx + 2 < len(tokens) else None
            if after is not None and after[0].lower() == "mistake":
                fix = {"did": "made", "do": "make",
                       "does": "makes"}[low]
                issues.append(_issue(start, end, w, "collocation",
                                     "en", [_cap(fix)]))
        if low in ("make", "made") and nlow == "a":
            after = tokens[idx + 2] if idx + 2 < len(tokens) else None
            if after is not None and after[0].lower() in (
                    "photo", "picture"):
                fix = "took" if low == "made" else "take"
                issues.append(_issue(start, end, w, "collocation",
                                     "en", [_cap(fix)],
                                     severity="warning"))
        # Missing article: "I am student" -> "a student"
        # (profession/role nouns only; "go to school" untouched)
        _EN_ROLES = {
            "student", "teacher", "doctor", "engineer", "nurse",
            "driver", "farmer", "writer", "singer", "player",
            "manager", "officer", "lawyer", "judge", "cook",
            "baker", "painter", "actor", "actress", "artist",
            "scientist", "professor", "principal", "guard",
            "worker", "leader", "member", "friend", "boy",
            "girl", "man", "woman", "child", "baby", "king",
            "queen", "prince", "princess", "hero", "poet",
        }
        if low in ("am", "is", "are", "was", "were", "become",
                   "became", "be") and nlow in _EN_ROLES:
            art = "an" if nlow[:1] in "aeiou" else "a"
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "article", "en",
                [art + " " + nxt[0]], severity="warning",
                explanation="পেশা/পরিচয়ের আগে a/an বসে।"))
        # be + adjective + role noun: He is honest teacher.
        _EN_ROLE_ADJ = {
            "honest", "good", "famous", "successful", "kind",
            "old", "brave", "great", "popular", "rich", "poor",
            "young", "new", "wise", "clever", "hardworking",
            "experienced", "skilled", "talented", "senior",
            "junior", "former", "future", "real", "true",
        }
        if low in ("am", "is", "are", "was", "were", "become",
                   "became", "be") and nlow in _EN_ROLE_ADJ \
                and idx + 2 < len(tokens) \
                and tokens[idx + 2][0].lower() in _EN_ROLES:
            role = tokens[idx + 2]
            art = "an" if (nlow[:1] in "aeiou" or nlow.startswith(
                ("honest", "hour", "heir", "honour", "honor"))
                ) else "a"
            issues.append(_issue(
                nxt[1], role[2], text[nxt[1]:role[2]], "article",
                "en", [art + " " + text[nxt[1]:role[2]]],
                severity="warning",
                explanation="পেশা/পরিচয়ের আগে a/an বসে।"))
        # Modal / infinitive + 3rd-person verb: will goes -> go,
        # want to goes -> go (base form after modal/to).
        if low in ("will", "can", "could", "may", "might",
                   "must", "shall", "should", "would", "to") \
                and nlow in EN_VERB_3SG:
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "subject-verb", "en",
                                 [EN_VERB_3SG[nlow]]))
        # did not went -> go (did already carries past tense)
        if low == "not" and prev is not None \
                and prev[0].lower() in ("did", "do", "does") \
                and nlow in EN_PAST.values():
            base = [k for k, v in EN_PAST.items() if v == nlow]
            if base:
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "tense", "en", [base[0]]))
        # many + uncountable -> much; much + plural countable
        if low == "many" and nlow in EN_UNCOUNTABLE_BASE | {
                "money", "water", "rice", "sugar", "salt",
                "milk", "work", "weather", "music", "oil",
                "electricity", "bread", "butter"}:
            issues.append(_issue(start, end, w, "uncountable",
                                 "en", [_cap("much")]))
        if low == "much" and nlow in (
                "books", "people", "students", "children", "days",
                "years", "friends", "cars", "houses", "problems",
                "questions", "words", "things", "members"):
            issues.append(_issue(start, end, w, "uncountable",
                                 "en", [_cap("many")]))
        # since + duration -> for (since two years -> for...)
        if low == "since" and nlow in (
                "two", "three", "four", "five", "six", "seven",
                "eight", "nine", "ten", "many", "several", "a") \
                and idx + 2 < len(tokens) and tokens[idx + 2][0] \
                .lower() in ("years", "months", "weeks", "days",
                             "hours", "year", "month"):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", [_cap("for")],
                                 severity="warning"))
        # cope up with -> cope with (drop up)
        if low == "cope" and nlow == "up" \
                and idx + 2 < len(tokens) \
                and tokens[idx + 2][0].lower() == "with":
            issues.append(_issue(
                prev_end(text, nxt), nxt[2],
                text[prev_end(text, nxt):nxt[2]],
                "preposition", "en", [""], severity="warning"))
        # angry on + pronoun -> angry with
        if low == "angry" and nlow == "on" \
                and idx + 2 < len(tokens) \
                and tokens[idx + 2][0].lower() in (
                    "me", "him", "her", "us", "them", "you"):
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "preposition", "en", ["with"],
                                 severity="warning"))
        # --- Round 4 English ESL rules (guarded, accept-only) ---
        _after = tokens[idx + 2] if idx + 2 < len(tokens) else None
        _alow = _after[0].lower() if _after else ""
        _plow = prev[0].lower() if prev else ""
        # Noun subject agreement: The dog bark / My brother go /
        # The students is / The dog are / parents lives.
        _DET = ("the", "a", "an", "my", "his", "her", "their",
                "our", "your", "this", "that")
        _IRREG_PLURAL = {"children", "men", "women", "people",
                         # plural-only nouns (scissors are)
                         "scissors", "trousers", "glasses",
                         "pants", "clothes", "goods", "stairs",
                         "feet", "teeth", "mice", "geese",
                         "larva", "criteria",
                         "phenomena", "bacteria", "alumni",
                         "fungi", "nuclei", "foci", "indices",
                         "cattle", "police", "people",
                         "matrices", "vertices", "analyses",
                         "appendices", "syllabi", "cacti"}
        _COLLECTIVE = {"team", "family", "government", "police",
                       "committee", "class", "group", "company",
                       "public", "staff", "audience"}
        _pprev = tokens[idx - 2][0].lower() if idx >= 2 else ""
        # Ambiguous-number nouns (sheep/deer/aircraft/fish/
        # series/species): is and are are both correct.
        if _plow in _DET and _pprev != "of" and low not in (
                "sheep", "deer", "aircraft", "fish", "series",
                "species", "data", "media") \
                and _pprev not in (
                    "saw", "see", "sees", "seen", "hear", "heard",
                    "watch", "watched", "let", "make", "made",
                    "help", "helped", "feel", "felt", "notice",
                    "noticed", "want", "wants", "wanted") \
                and low not in EN_VERBS \
                and low not in EN_VERB_3SG \
                and low not in EN_SUPERLATIVES \
                and low not in EN_COMPARATIVES \
                and low not in EN_MORE_ADJ \
                and low not in (
                    "his", "her", "their", "our", "your", "my",
                    "its", "this", "that", "these", "those",
                    "he", "she", "it", "they", "we", "you", "i",
                    "me", "him", "them", "us", "will", "would",
                    "can", "could", "may", "might", "must",
                    "shall", "should", "is", "are", "was",
                    "were", "has", "have", "had", "do", "does",
                    "did", "be", "been", "being", "am"):
            _plural = low in _IRREG_PLURAL or (
                low.endswith("s") and not low.endswith(
                    ("ss", "us", "is"))
                and low not in EN_PLURAL_WAS_GUARD
                and low not in _COLLECTIVE)
            if _plural and nlow in ("is", "has"):
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "subject-verb", "en",
                    [{"is": "are", "has": "have"}[nlow]]))
            elif _plural and nlow in EN_VERB_3SG:
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "subject-verb", "en",
                    [EN_VERB_3SG[nlow]]))
            elif not _plural and low not in _COLLECTIVE \
                    and low not in EN_UNCOUNTABLE_BASE \
                    and nlow in EN_VERBS and not _past_time \
                    and not _pprev.endswith("ed") \
                    and not (nlow in (
                        # noun-verb ambiguous head of a noun
                        # compound: the job offer letter, the
                        # work plan meeting (round 11 FP)
                        "offer", "answer", "question", "plan",
                        "work", "play", "call", "visit",
                        "report", "change", "form", "group",
                        "point", "place", "part", "side",
                        "kind", "case", "number", "order",
                        "level", "rate", "state", "view",
                        "hope", "care", "help", "need", "rest",
                        "show", "sign", "step", "talk", "test",
                        "turn", "use", "watch", "wish",
                        "wonder", "letter", "paper", "book",
                        "rain", "water", "wind", "snow",
                        "flood", "storm", "fire", "light",
                        "sound", "voice", "music", "dance",
                        "song", "game", "match", "race")
                        and _alow and _alow not in (
                            "in", "on", "at", "to", "for", "with",
                            "from", "by", "of", "the", "a", "an",
                            "my", "his", "her", "their", "our",
                            "your", "this", "that", "me", "him",
                            "us", "them", "it", "you", "is",
                            "are", "was", "were", "has", "have",
                            "had", "will", "would", "can",
                            "could", "and", "but", "or", "not",
                            "very", "so", "too", "now", "then",
                            "today", "yesterday", "tomorrow",
                            "here", "there", "well", "fast",
                            "hard", "loudly", "quickly",
                            "slowly", "carefully")) \
                    and _alow not in ("is", "are", "was", "were",
                                      "has", "have") \
                    and not (nlow == "like" and _alow in (
                        # like = preposition (worship like an
                        # idol), round 14 FP.
                        "a", "an", "the", "this", "that", "my",
                        "his", "her", "their", "our", "your")) \
                    and not low.endswith(("able", "ible", "ous",
                                          "ful", "less", "ive",
                                          "ment", "ness", "ity",
                                          "ing", "ed", "ite", "ate",
                                          "ary", "ory", "ent",
                                          "ant", "al", "ic")) \
                    and _pprev not in ("is", "are", "was",
                                       "were", "am", "be",
                                       "been") \
                    and low not in ("vile", "sweet", "sour",
                                    "bitter", "fresh", "stale",
                                    "lovely", "pretty", "ugly",
                                    "nice", "fine", "great",
                                    "terrible", "horrible",
                                    "awful", "pleasant",
                                    "nasty", "dirty", "clean",
                                    "hot", "cold", "warm",
                                    "cool", "bright", "dark",
                                    "loud", "quiet", "soft",
                                    "rough", "smooth", "sharp",
                                    "dull", "heavy", "light",
                                    "thick", "thin", "wide",
                                    "narrow", "deep", "shallow",
                                    "high", "low", "long",
                                    "short", "tall", "fat",
                                    "slim", "brave", "kind",
                                    "cruel", "polite", "rude",
                                    "clever", "foolish", "wise",
                                    "busy", "free", "ready",
                                    "sure", "certain", "true",
                                    "false", "right", "wrong",
                                    "safe", "dangerous",
                                    "careful", "serious") \
                    and low not in ("weird", "strange", "odd",
                                    "funny", "silly", "happy",
                                    "sad", "big", "small", "good",
                                    "bad", "new", "old", "young",
                                    "beautiful", "important",
                                    "different", "difficult",
                                    "easy", "hard", "strong",
                                    "weak", "rich", "poor",
                                    "famous", "popular"):
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "subject-verb", "en",
                    [EN_VERBS[nlow]]))
            elif not _plural and low not in _COLLECTIVE \
                    and nlow in ("are", "have") \
                    and not low.endswith("s"):
                issues.append(_issue(
                    nxt[1], nxt[2], nxt[0], "subject-verb", "en",
                    [{"are": "is", "have": "has"}[nlow]]))
        # Singular -s subjects: Mathematics/Physics/news are -> is
        if low in ("mathematics", "physics", "economics",
                   "politics", "news", "measles", "billiards") \
                and nlow in ("are", "were", "have") \
                and _plow != "and":  # Mathematics and physics are
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "subject-verb", "en",
                [{"are": "is", "were": "was", "have": "has"}[nlow]]))
        # There is + plural / There are + singular
        if low == "there" and nlow in ("is", "are"):
            if nlow == "is" and (_alow in (
                    "many", "several", "few", "two", "three",
                    "four", "five", "six", "seven", "eight",
                    "nine", "ten", "lots")
                    or (_alow.endswith("s") and _alow not in
                        EN_PLURAL_WAS_GUARD and len(_alow) > 3
                        and _alow not in EN_UNCOUNTABLE_BASE
                        and _alow not in (
                            "tennis", "mathematics", "physics",
                            "economics", "politics", "news",
                            "measles", "billiards", "gymnastics",
                            "athletics", "linguistics"))):
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "subject-verb", "en", ["are"]))
            elif nlow == "are" and _alow in ("a", "an", "one"):
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "subject-verb", "en", ["is"]))
        # Head noun + of + noun + plural verb: The list of items
        # are / The number of students are (a number of = plural,
        # left alone) / One of my friends are.
        if low == "of" and _plow in (
                "list", "quality", "number", "price", "amount",
                "quantity", "one", "each", "either", "neither",
                "result", "effect", "cause", "part") and not (
                _plow == "number" and idx >= 2
                and tokens[idx - 2][0].lower() == "a"):
            # verb sits after the of-noun (of the boys are /
            # of items are / of my friends are)
            for _j in (idx + 2, idx + 3):
                if _j < len(tokens) and tokens[_j][0].lower() in (
                        "are", "were", "have"):
                    _v = tokens[_j]
                    issues.append(_issue(
                        _v[1], _v[2], _v[0], "subject-verb", "en",
                        [{"are": "is", "were": "was",
                          "have": "has"}[_v[0].lower()]],
                        severity="warning" if _plow in (
                            "either", "neither") else "error"))
                    break
                if _j < len(tokens) and tokens[_j][0].lower() in \
                        EN_VERBS:
                    break
        # Modal + to + verb: can to swim -> can swim
        if low in ("will", "can", "could", "may", "might",
                   "must", "shall", "should", "would") \
                and nlow == "to" and _alow in EN_VERBS:
            issues.append(_issue(
                nxt[1], _after[2], text[nxt[1]:_after[2]],
                "tense", "en", [_after[0]]))
        # want/need/hope/... + base verb: want go -> want to go
        if low in ("want", "wants", "need", "needs", "hope",
                   "hopes", "wish", "wishes", "plan", "plans",
                   "decide",
                   "decides", "promise", "promises", "learn",
                   "learns") and nlow in EN_VERBS and not (
                nlow == "help" and (_alow in (
                    "with", "from", "in", "for")
                    or idx + 2 >= len(tokens))):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "tense", "en",
                [w + " to " + nxt[0]], severity="warning"))
        # be + base verb (pronoun subject): I am go -> going.
        # Noun subjects skipped (The book is read = passive).
        if low in ("am", "is", "are", "was", "were") \
                and _plow in ("i", "he", "she", "it", "we",
                              "they", "you") and nlow in EN_VERBS \
                and nlow not in ("open", "close", "fit"):
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "tense", "en",
                [_en_ing(nlow)], severity="warning"))
        # look forward to / be used to + base -> -ing;
        # capable to do -> capable of doing
        if low == "to" and _plow == "forward" and nlow in EN_VERBS:
            issues.append(_issue(nxt[1], nxt[2], nxt[0], "tense",
                                 "en", [_en_ing(nlow)],
                                 severity="warning"))
        if low == "to" and _plow == "used" and nlow in EN_VERBS \
                and idx >= 2 and tokens[idx - 2][0].lower() in (
                    "am", "is", "are", "was", "were", "get",
                    "gets", "got", "become", "became"):
            issues.append(_issue(nxt[1], nxt[2], nxt[0], "tense",
                                 "en", [_en_ing(nlow)],
                                 severity="warning"))
        if low == "capable" and nlow == "to" and _alow in EN_VERBS:
            issues.append(_issue(
                nxt[1], _after[2], text[nxt[1]:_after[2]],
                "preposition", "en", ["of " + _en_ing(_alow)],
                severity="warning"))
        # Missing preposition: listen me / wait me
        if low in ("listen", "listens", "listened", "listening") \
                and nlow in ("me", "him", "her", "us", "them",
                             "you", "it"):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "preposition",
                "en", [w + " to " + nxt[0]], severity="warning"))
        if low in ("wait", "waits", "waited", "waiting") \
                and nlow in ("me", "him", "her", "us", "them",
                             "you"):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "preposition",
                "en", [w + " for " + nxt[0]], severity="warning"))
        # arrive to + place: at (station) / in (city, capitalised)
        if low in ("arrive", "arrives", "arrived", "arriving") \
                and nlow == "to" and _after is not None:
            _dest = _alow
            if _dest == "the" and idx + 3 < len(tokens):
                _dest = tokens[idx + 3][0].lower()
            if _dest in ("station", "airport", "office",
                         "school", "college", "hospital",
                         "market", "home", "work", "university"):
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "preposition", "en", ["at"],
                                     severity="warning"))
            elif _after[0][:1].isupper():
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "preposition", "en", ["in"],
                                     severity="warning"))
        # reach at / enter into / order for + place or food noun
        if low in ("reach", "reaches", "reached", "reaching") \
                and nlow == "at":
            issues.append(_issue(
                prev_end(text, nxt), nxt[2],
                text[prev_end(text, nxt):nxt[2]],
                "preposition", "en", [""], severity="warning"))
        if low in ("enter", "enters", "entered", "entering") \
                and nlow == "into":
            _dest = _alow
            if _dest in ("the", "a", "an") and \
                    idx + 3 < len(tokens):
                _dest = tokens[idx + 3][0].lower()
            if _dest not in ("agreement", "contract", "force",
                             "discussion", "negotiation",
                             "negotiations", "partnership",
                             "marriage", "details", "detail"):
                issues.append(_issue(
                    prev_end(text, nxt), nxt[2],
                    text[prev_end(text, nxt):nxt[2]],
                    "preposition", "en", [""], severity="warning"))
        if low in ("order", "orders", "ordered", "ordering") \
                and nlow == "for" and _alow in (
                    "tea", "coffee", "food", "rice", "lunch",
                    "dinner", "breakfast", "biscuits", "cake",
                    "juice", "water", "milk", "bread", "fish",
                    "meat", "chicken", "soup", "salad", "pizza"):
            issues.append(_issue(
                prev_end(text, nxt), nxt[2],
                text[prev_end(text, nxt):nxt[2]],
                "preposition", "en", [""], severity="warning"))
        # Time prepositions: in Monday / on night / at morning /
        # for 2020 (digits are not tokens, check raw text)
        if low == "in" and nlow in (
                "monday", "tuesday", "wednesday", "thursday",
                "friday", "saturday", "sunday"):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", ["on"], severity="warning"))
        if low == "on" and nlow == "night":
            issues.append(_issue(start, end, w, "preposition",
                                 "en", ["at"], severity="warning"))
        if low == "at" and nlow in ("morning", "afternoon",
                                    "evening"):
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "preposition",
                "en", ["in the " + nlow], severity="warning"))
        if low == "for" and re.match(
                r"\s+(19|20)\d\d\b", text[end:end + 8]):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", [_cap("since")],
                                 severity="warning"))
        # prefer X than -> prefer X to
        if low == "than" and any(
                t[0].lower() in ("prefer", "prefers", "preferred")
                for t in tokens[max(0, idx - 3):idx]):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", ["to"], severity="warning"))
        # --- Homophones, round 4 ---
        if low == "you're" and (nlow in EN_POSSESSIVE_NOUNS
                                or nlow in (
                    "book", "bag", "name", "house", "school",
                    "friend", "mother", "father", "brother",
                    "sister", "teacher", "office", "car",
                    "phone", "work", "home", "family", "child",
                    "children", "parents", "village", "town",
                    "city", "country", "hand", "head", "face",
                    "eyes", "hair", "shirt", "dress", "pen",
                    "key", "money", "time", "life", "heart",
                    "mind", "voice", "story", "question",
                    "answer", "problem", "idea", "plan")):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("your")]))
        if low == "its" and nlow.endswith("ing") and len(nlow) > 5:
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("it's")]))
        if low == "it's" and nlow.endswith("s") and _plow in (
                "for", "of", "with") and nlow not in (
                "is", "was", "has", "does", "this"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("its")], severity="warning"))
        if low == "advice" and (_plow in ("please", "to",
                                          "will", "can")
                                or nlow in ("me", "him", "her",
                                            "us", "them", "you")):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("advise")]))
        if low == "advise" and _plow in (
                "your", "my", "his", "her", "their", "our",
                "some", "good", "bad", "useful", "the"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("advice")]))
        if low == "loose" and (_plow in ("not", "never", "will",
                                         "can", "could", "to",
                                         "may", "might", "would")
                               or nlow in ("hope", "money",
                                           "time", "job", "game",
                                           "match", "weight",
                                           "patience", "control",
                                           "interest", "faith")):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("lose")]))
        if low == "lose" and _plow in ("is", "are", "was",
                                       "were", "too", "very",
                                       "so", "quite", "feels",
                                       "looks", "seems"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("loose")], severity="warning"))
        if low == "quite" and _plow in ("keep", "be", "stay",
                                        "remain", "sit", "stand"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("quiet")]))
        if low == "quiet" and nlow in (
                "good", "happy", "big", "small", "well", "sure",
                "right", "wrong", "late", "early", "tired",
                "busy", "difficult", "easy", "long", "short",
                "hot", "cold", "beautiful", "important",
                "different", "similar", "possible", "ready",
                "safe", "lucky", "free", "rich", "poor",
                "young", "old", "new", "great", "nice"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("quite")], severity="warning"))
        if low == "weather" and _plow in (
                "know", "wonder", "ask", "asked", "see", "tell",
                "sure", "decide", "check"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("whether")]))
        if low == "principle" and _plow in (
                "school", "college", "head", "vice"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("principal")]))
        if low == "stationary" and _plow in (
                "buy", "bought", "some", "the", "my", "your",
                "his", "her", "their", "our") and nlow not in (
                "bike", "bicycle", "car", "engine", "object",
                "position", "target", "point", "phase"):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 [_cap("stationery")],
                                 severity="warning"))
        # than + verb after a comma -> then (wash hands, than eat)
        if low == "than" and nlow in EN_VERBS and \
                text[:start].rstrip().endswith(","):
            issues.append(_issue(start, end, w, "homophone", "en",
                                 ["then"], severity="warning"))
        # --- Collocations, round 4 ---
        if low in ("make", "makes", "made", "making") and (
                nlow in ("homework", "exercise", "exercises")
                or (nlow in ("her", "his", "my", "your", "their",
                             "our", "the")
                    and _alow in ("homework", "exercise",
                                  "exercises"))):
            _fix = {"make": "do", "makes": "does", "made": "did",
                    "making": "doing"}[low]
            issues.append(_issue(start, end, w, "collocation",
                                 "en", [_cap(_fix)],
                                 severity="warning"))
        if low in ("do", "does", "did", "doing") and (
                (nlow in ("a", "an", "the") and _alow in (
                    "decision", "plan", "effort", "progress",
                    "difference", "noise", "mistake"))
                or nlow in ("progress", "money", "friends")):
            _fix = {"do": "make", "does": "makes", "did": "made",
                    "doing": "making"}[low]
            if not any(i.start == start for i in issues):
                issues.append(_issue(start, end, w, "collocation",
                                     "en", [_cap(_fix)],
                                     severity="warning"))
        # feel boring / is boring with -> bored (warning: "I am
        # boring" can be a correct self-description, left alone)
        if low == "boring" and (_plow == "feel"
                                or (_plow in ("am", "is", "are",
                                              "was", "were")
                                    and nlow == "with")):
            issues.append(_issue(start, end, w, "collocation",
                                 "en", ["bored"], severity="warning"))
        # Stative progressive: is knowing -> knows
        if low in ("am", "is", "are", "was", "were") \
                and nlow in EN_STATIVE_ING:
            _base = EN_STATIVE_ING[nlow]
            _fix = EN_VERBS.get(_base, _base) if (
                _plow in ("he", "she", "it")
                or low in ("is", "was")) else _base
            issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                 "tense", "en", [_fix],
                                 severity="warning"))
        # having + a/an + possession -> have/has (having lunch /
        # a good time / a baby are correct, noun-guarded)
        if low in ("am", "is", "are", "was", "were") \
                and nlow == "having" and _alow in ("a", "an") \
                and idx + 3 < len(tokens) and tokens[idx + 3][0] \
                .lower() in (
                    "car", "house", "bicycle", "bike", "phone",
                    "computer", "book", "dog", "cat", "garden",
                    "shop", "office", "job", "degree", "sister",
                    "brother", "friend", "pen", "bag", "watch",
                    "camera", "television", "radio", "boat",
                    "cow", "goat", "land", "field", "pond"):
            _fix = "has" if low in ("is", "was") else "have"
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]], "tense", "en",
                [_cap(_fix)], severity="warning"))
        # today morning / yesterday night / can be able to
        if low == "today" and nlow in ("morning", "afternoon",
                                       "evening"):
            issues.append(_issue(
                start, end, w, "collocation",
                "en", [_cap("this")], severity="warning"))
        if low == "yesterday" and nlow == "night":
            issues.append(_issue(
                start, end, w, "collocation",
                "en", [_cap("last")], severity="warning"))
        if low in ("can", "could") and nlow == "be" \
                and _alow == "able" and idx + 3 < len(tokens) \
                and tokens[idx + 3][0].lower() == "to":
            _to = tokens[idx + 3]
            issues.append(_issue(
                start, _to[2], text[start:_to[2]], "collocation",
                "en", [_cap(low)], severity="warning"))
        # Double negative: not/n't/cannot/never ... nothing etc.
        if low in ("nothing", "nobody", "nowhere", "none") and any(
                t[0].lower() in ("not", "cannot", "never",
                                 "can't", "don't", "doesn't",
                                 "didn't", "couldn't", "won't",
                                 "isn't", "aren't", "wasn't",
                                 "weren't", "haven't", "hasn't")
                for t in tokens[:idx]):
            _fix = {"nothing": "anything", "nobody": "anybody",
                    "nowhere": "anywhere", "none": "any"}[low]
            issues.append(_issue(start, end, w, "grammar", "en",
                                 [_fix], severity="warning"))
        # --- Round 6 English syntax (guarded, accept-only) ---
        # X and Y + singular verb -> plural (brother and sister
        # is), except fixed pairs (bread and butter / fish and
        # chips is) where plural verb -> singular.
        if low == "and" and _plow and _alow in (
                "is", "was", "has") and idx + 2 < len(tokens):
            _pair = (_plow, nlow)
            if _pair in (("bread", "butter"), ("fish", "chips"),
                         ("rice", "curry"), ("salt", "pepper"),
                         ("macaroni", "cheese"), ("ham", "eggs"),
                         ("law", "order"), ("peace", "quiet"),
                         ("trial", "error"), ("pros", "cons")):
                pass  # singular verb is correct here
            elif _plow not in ("this", "that", "it",
                               "here", "there", "now", "then",
                               "today", "yesterday") and \
                    nlow not in ("i", "you", "he", "she", "it",
                                 "we", "they", "mine", "yours",
                                 "hers", "ours", "theirs",
                                 "me", "him", "her", "us",
                                 "them") and \
                    _plow not in EN_VERBS and \
                    _plow not in EN_VERB_3SG and \
                    _plow not in _EN_PAST_TO_BASE and \
                    nlow not in ("is", "are", "was", "were"):
                _v = _after
                issues.append(_issue(
                    _v[1], _v[2], _v[0], "subject-verb", "en",
                    [{"is": "are", "was": "were",
                      "has": "have"}[_alow]], severity="warning"))
        if low == "and" and (_plow, nlow) in (
                ("bread", "butter"), ("fish", "chips"),
                ("rice", "curry"), ("salt", "pepper"),
                ("macaroni", "cheese")) and \
                _alow in ("are", "were", "have"):
            _v = _after
            issues.append(_issue(
                _v[1], _v[2], _v[0], "subject-verb", "en",
                [{"are": "is", "were": "was",
                  "have": "has"}[_alow]], severity="warning"))
        # neither/either + noun + plural verb -> singular
        if low in ("neither", "either") and _alow in (
                "are", "were", "have") and nlow not in (
                "is", "are", "was", "were", "of"):
            _v = _after
            issues.append(_issue(
                _v[1], _v[2], _v[0], "subject-verb", "en",
                [{"are": "is", "were": "was",
                  "have": "has"}[_alow]], severity="warning"))
        # Missing article before singular countable object:
        # saw elephant / bought car / wants bicycle.
        _EN_COUNTABLE = {
            "elephant", "car", "bicycle", "book", "pen", "house",
            "dog", "cat", "phone", "computer", "umbrella",
            "notebook", "bag", "watch", "camera", "chair",
            "table", "door", "window", "key", "letter", "ticket",
            "gift", "flower", "tree", "bird", "horse", "cow",
            "goat", "mango", "apple", "orange", "egg", "shirt",
            "dress", "hat", "shoe", "boat", "bus", "train",
            "school", "hospital", "shop", "garden", "room",
            "city", "village", "country", "river", "mountain",
            "picture", "photo", "story", "song", "game", "job",
        }
        if low in ("saw", "see", "sees", "bought", "buy", "buys",
                   "want", "wants", "need", "needs", "has",
                   "have", "got", "get", "gets", "found", "find",
                   "took", "take", "takes", "made", "make",
                   "makes", "wrote", "write", "writes", "read",
                   "reads", "like", "likes", "love", "loves") \
                and nlow in _EN_COUNTABLE:
            _art = "an" if nlow[:1] in "aeiou" else "a"
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "article", "en",
                [_art + " " + nxt[0]], severity="warning",
                explanation="একবচন গণনাযোগ্য শব্দের আগে a/an "
                            "বসে।"))
        # be + adjective + countable noun: is interesting book
        if low in ("am", "is", "are", "was", "were") and \
                nlow in ("interesting", "good", "bad", "big",
                         "small", "new", "old", "beautiful",
                         "important", "difficult", "easy",
                         "happy", "sad", "famous", "popular",
                         "useful", "expensive", "cheap", "long",
                         "short", "great", "nice", "fine",
                         "wonderful", "terrible", "lovely",
                         "strange", "special", "different",
                         "similar", "possible", "necessary") and \
                _alow in _EN_COUNTABLE:
            _art = "an" if nlow[:1] in "aeiou" else "a"
            issues.append(_issue(
                nxt[1], _after[2], text[nxt[1]:_after[2]],
                "article", "en",
                [_art + " " + text[nxt[1]:_after[2]]],
                severity="warning",
                explanation="একবচন গণনাযোগ্য শব্দের আগে a/an "
                            "বসে।"))
        # Homophones: there + noun + be -> their; principle of
        # school/college -> principal; room quite -> quiet;
        # had desert -> dessert.
        if low == "there" and _alow in (
                "is", "are", "was", "were") and nlow not in (
                "is", "are", "was", "were", "a", "an", "the"):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", [_cap("their")],
                                 severity="warning"))
        if low == "principle" and nlow == "of" and (
                _alow in ("school", "college", "university",
                          "madrasa", "institute", "academy")
                or (_alow in ("our", "the", "my", "his", "her",
                              "their", "this", "that")
                    and idx + 3 < len(tokens)
                    and tokens[idx + 3][0].lower() in (
                        "school", "college", "university",
                        "madrasa", "institute", "academy"))):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", [_cap("principal")],
                                 severity="warning"))
        if low == "quite" and _plow in (
                "room", "class", "library", "house", "place",
                "village", "town", "garden", "office") and (
                idx + 1 >= len(tokens)
                or text[end:end + 1] in (".", "!", "?", ",")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["quiet"],
                                 severity="warning"))
        if low == "desert" and (_plow in (
                "had", "have", "has", "eat", "ate", "eats",
                "eating", "served", "serve", "like", "likes")
                or _alow in ("after", "for")):
            issues.append(_issue(start, end, w, "homophone",
                                 "en", ["dessert"],
                                 severity="warning"))
        # Collocations: do a photo -> take; strong rain -> heavy
        if low in ("do", "does", "did", "doing") and \
                nlow in ("a", "an", "the") and _alow in (
                    "photo", "picture", "photograph"):
            _fix = {"do": "take", "does": "takes",
                    "did": "took", "doing": "taking"}[low]
            issues.append(_issue(start, end, w, "collocation",
                                 "en", [_cap(_fix)],
                                 severity="warning"))
        if low == "strong" and nlow in (
                "rain", "snow", "traffic", "heat", "cold"):
            issues.append(_issue(start, end, w, "collocation",
                                 "en", [_cap("heavy")],
                                 severity="warning"))
        # Adverb needed: speaks fluent / drives careful /
        # sings beautiful (linking verbs taste/smell/feel/look
        # keep the adjective; taste/smell + well -> good).
        _EN_ADV_ADJ = {
            "fluent": "fluently", "careful": "carefully",
            "beautiful": "beautifully", "quick": "quickly",
            "graceful": "gracefully",
            "soft": "softly",
            "slow": "slowly", "quiet": "quietly",
            "loud": "loudly", "clear": "clearly",
            "easy": "easily", "happy": "happily",
            "sad": "sadly", "angry": "angrily",
            "polite": "politely", "kind": "kindly",
            "brave": "bravely", "wise": "wisely",
            "serious": "seriously", "proper": "properly",
            "correct": "correctly", "perfect": "perfectly",
            "regular": "regularly", "sudden": "suddenly",
            "gentle": "gently", "rough": "roughly",
            "smooth": "smoothly", "bright": "brightly",
            "dark": "darkly", "warm": "warmly",
            "cool": "coolly", "deep": "deeply",
            "strong": "strongly", "weak": "weakly",
            "fast": "fast", "hard": "hard",
        }
        if low in ("speak", "speaks", "spoke", "speaking",
                   "drive", "drives", "drove", "driving",
                   "sing", "sings", "sang", "singing",
                   "dance", "dances", "danced", "dancing",
                   "run", "runs", "ran", "running",
                   "walk", "walks", "walked", "walking",
                   "write", "writes", "wrote", "writing",
                   "read", "reads", "reading",
                   "work", "works", "worked", "working",
                   "play", "plays", "played", "playing",
                   "talk", "talks", "talked", "talking",
                   "listen", "listens", "listened",
                   "answer", "answers", "answered",
                   "explain", "explains", "explained",
                   "behave", "behaves", "behaved") and \
                nlow in _EN_ADV_ADJ and \
                _EN_ADV_ADJ[nlow] != nlow and not (
                    nlow == "deep" and _alow in (
                        "underground", "inside", "down",
                        "below", "in", "into", "under")):
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "grammar", "en",
                [_EN_ADV_ADJ[nlow]], severity="warning",
                explanation="ক্রিয়ার পরে adverb বসে।"))
        if low in ("speak", "speaks", "spoke", "speaking",
                   "write", "writes", "wrote", "writing",
                   "read", "reads", "reading", "play", "plays",
                   "played", "sing", "sings", "sang") and \
                nlow in ("english", "bangla", "bengali",
                         "hindi", "arabic", "urdu", "french",
                         "german", "spanish", "music",
                         "football", "cricket", "guitar",
                         "piano", "violin") and \
                _alow in _EN_ADV_ADJ and \
                _EN_ADV_ADJ[_alow] != _alow:
            issues.append(_issue(
                _after[1], _after[2], _after[0], "grammar",
                "en", [_EN_ADV_ADJ[_alow]], severity="warning",
                explanation="ক্রিয়ার পরে adverb বসে।"))
        _ADV19 = dict(_EN_ADV_ADJ, good="well", bad="badly")
        _ACT19 = ("speak", "speaks", "spoke", "drive",
                  "drives", "drove", "sing", "sings", "sang",
                  "dance", "dances", "danced", "run", "runs",
                  "ran", "walk", "walks", "walked", "write",
                  "writes", "wrote", "read", "reads", "work",
                  "works", "worked", "play", "plays",
                  "played", "talk", "talks", "talked",
                  "swim", "swims", "swam", "cook", "cooks",
                  "cooked", "teach", "teaches", "taught")
        if low in _ACT19 and nlow in (
                "very", "so", "really", "too") \
                and _alow in _ADV19 \
                and _ADV19[_alow] != _alow:
            issues.append(_issue(
                _after[1], _after[2], _after[0], "grammar",
                "en", [_ADV19[_alow]], severity="warning",
                explanation="ক্রিয়ার পরে adverb বসে।"))
        if low in _ACT19 and nlow in (
                "english", "bangla", "bengali", "hindi",
                "arabic", "music", "football", "cricket") \
                and _alow in ("very", "so", "really") \
                and idx + 3 < len(tokens) \
                and tokens[idx + 3][0].lower() in _ADV19:
            _t19 = tokens[idx + 3]
            issues.append(_issue(
                _t19[1], _t19[2], _t19[0], "grammar", "en",
                [_ADV19[_t19[0].lower()]],
                severity="warning",
                explanation="ক্রিয়ার পরে adverb বসে।"))
        if low in ("open", "close", "opened", "closed",
                   "opens", "closes") and nlow in (
                "the", "a", "an", "this", "that") \
                and idx + 3 < len(tokens) \
                and tokens[idx + 3][0].lower() in (
                    "slow", "quick", "careful", "quiet",
                    "gentle") and idx + 4 >= len(tokens):
            _t19 = tokens[idx + 3]
            issues.append(_issue(
                _t19[1], _t19[2], _t19[0], "grammar", "en",
                [_ADV19[_t19[0].lower()]],
                severity="warning",
                explanation="ক্রিয়ার পরে adverb বসে।"))
        if low in ("tastes", "taste", "smells", "smell") and \
                nlow == "well" and _plow in (
                    "soup", "food", "dish", "curry", "rice",
                    "tea", "coffee", "flower", "rose", "cake",
                    "bread", "mango", "fish", "meat", "it",
                    "this", "that"):
            issues.append(_issue(
                nxt[1], nxt[2], nxt[0], "grammar", "en",
                ["good"], severity="warning",
                explanation="স্বাদ/গন্ধের ক্ষেত্রে good বসে।"))
        # from + year/morning after perfect -> since
        if low == "from" and any(
                t[0].lower() in ("have", "has", "had", "been")
                for t in tokens[max(0, idx - 4):idx]) and (
                re.match(r"\s+(19|20)\d\d\b",
                         text[end:end + 8])
                or nlow in ("morning", "june", "january",
                            "february", "march", "april", "may",
                            "july", "august", "september",
                            "october", "november", "december",
                            "monday", "tuesday", "wednesday",
                            "thursday", "friday", "saturday",
                            "sunday", "yesterday", "childhood")):
            issues.append(_issue(start, end, w, "preposition",
                                 "en", [_cap("since")],
                                 severity="warning"))
        # below of -> under
        if low == "below" and nlow == "of":
            issues.append(_issue(
                start, nxt[2], text[start:nxt[2]],
                "preposition", "en", [_cap("under")],
                severity="warning"))
        # Preposition pairs (curated, safe only)
        if (low, nlow) in EN_PREP_FIX:
            right = EN_PREP_FIX[(low, nlow)]
            if low == "married" and nlow == "with" and \
                    _plow not in ("is", "was", "are", "were",
                                  "get", "gets", "got", "be",
                                  "been", "being"):
                right = ""  # He married with her -> married her
            _sev = "warning" if low in (
                "good", "bad", "weak", "strong", "clever",
                "poor", "excellent", "aware", "engaged",
                "jealous", "scared", "worried", "complain",
                "complains", "accustomed", "addicted",
                "innocent", "absent", "rely", "relies",
                "accused", "deprived", "keen", "similar",
                "responsible", "capable",
                # Round 22 heads with a defensible variant
                # in some register stay amber.
                "apologize", "apologise", "apologized",
                "apologised", "search", "searching", "smile",
                "smiles", "smiled", "focus", "focused",
                "concentrate", "concentrated", "major",
                "majored", "tired", "bored", "satisfied",
                "pleased", "disappointed", "surprised",
                "amazed", "shocked", "famous", "allergic",
                "related", "committed", "ashamed", "guilty",
                "annoyed", "involved", "attached",
                "addicted", "sensitive", "resistant",
                "dependent", "covered", "filled", "composed",
                "lack", "answer", "key", "reason", "solution",
                "access", "impact", "influence", "increase",
                "decrease") else "error"
            if _sev == "warning" and low in (
                    "good", "bad", "weak", "strong",
                    "clever", "poor", "excellent") and not (
                    idx + 2 < len(tokens) and (
                        tokens[idx + 2][0][:1].isupper()
                        or tokens[idx + 2][0].lower() in (
                            "english", "maths", "math", "science",
                            "grammar", "spelling", "football",
                            "cricket", "music", "art", "history",
                            "geography", "physics", "chemistry",
                            "biology", "bangla", "bengali",
                            "hindi", "arabic", "computer",
                            "computers", "sports", "studies",
                            "reading", "writing", "speaking",
                            "drawing", "singing", "dancing",
                            "cooking", "swimming", "driving",
                            "teaching", "business", "politics",
                            "economics", "mathematics",
                            "literature", "language", "languages",
                            "subject", "subjects", "exam",
                            "exams", "school", "class"))):
                right = None  # good in bed / strong in faith
            if low in ("focus", "focused", "concentrate",
                       "concentrated") and nlow == "in" and \
                    _alow == "on":
                right = None  # focus in on = phrasal, correct
            if low in ("increase", "decrease") and nlow == "of" \
                    and (_alow in ("a", "an")
                         or not _alow.isalpha()):
                right = None  # an increase of 10% is correct
            if right is None and _sev == "warning":
                pass
            elif right:
                issues.append(_issue(nxt[1], nxt[2], nxt[0],
                                     "preposition", "en", [right],
                                     severity=_sev))
            else:  # drop the preposition + following space handling
                issues.append(_issue(
                    prev_end(text, nxt), nxt[2],
                    text[prev_end(text, nxt):nxt[2]],
                    "preposition", "en", [""]))

        # --- Round 22 en preposition/adverb/phrasal slots ----
        # General slot mechanisms (warning unless certain):
        # correct member of each pair in its own slot is never
        # flagged (guards beside each rule).
        def _r22(fix, kind="preposition", sev="warning",
                 s0=None, e0=None):
            if any(i.start == (start if s0 is None else s0)
                   for i in issues):
                return
            issues.append(_issue(
                start if s0 is None else s0,
                end if e0 is None else e0,
                text[start if s0 is None else s0:
                     end if e0 is None else e0],
                kind, "en", [_cap(fix) if fix else fix],
                severity=sev))
        _months22 = ("january", "february", "march", "april",
                     "may", "june", "july", "august",
                     "september", "october", "november",
                     "december")
        # Time slots: at/on June -> in June (on June 5 keeps:
        # digit follows), at/on 2020 -> in, in 5 o'clock -> at,
        # in night -> at night, on/at evening -> in the evening.
        if low in ("at", "on") and nlow in _months22 and not (
                low == "on" and re.match(
                    r"\s+\d", text[nxt[2]:nxt[2] + 4])):
            _r22("in")
        if low in ("at", "on") and re.match(
                r"\s+(19|20)\d\d\b", text[end:end + 8]):
            _r22("in")
        if low == "in" and re.match(
                r"\s+\d{1,2}\s*o'clock", text[end:end + 14]):
            _r22("at")
        if low == "in" and nlow == "night":
            _r22("at")
        if low == "on" and nlow in ("morning", "afternoon",
                                    "evening"):
            _r22("in the " + nlow, s0=start, e0=nxt[2])
        # Transport: with bus/train/car -> by (motion context
        # or bare transport noun; with the bus stays).
        if low == "with" and nlow in (
                "bus", "train", "car", "plane", "boat",
                "rickshaw", "cycle", "bicycle", "taxi",
                "launch", "steamer"):
            _r22("by")
        # to home / to abroad / in abroad after motion verbs
        # (close to home, at home stay).
        if low == "to" and nlow in ("home", "abroad",
                                    "overseas") and _plow in (
                "go", "goes", "going", "went", "gone", "come",
                "comes", "coming", "came", "return", "returns",
                "returned", "returning", "get", "gets", "got",
                "getting", "arrive", "arrives", "arrived",
                "reach", "reaches", "reached", "travel",
                "travels", "travelled", "traveled", "fly",
                "flies", "flew", "send", "sends", "sent",
                "bring", "brings", "brought", "take", "takes",
                "took"):
            _r22("", s0=prev_end(text, (w, start, end, lang)),
                 e0=end)
        if low == "in" and nlow in ("abroad", "overseas"):
            _r22("", s0=prev_end(text, (w, start, end, lang)),
                 e0=end)
        # arrive at + city (capitalised) -> in; arrive in +
        # station/airport -> at (arrive at the station stays).
        if low == "at" and _plow in ("arrive", "arrives",
                                     "arrived", "arriving") \
                and nxt is not None and nxt[0][:1].isupper() \
                and nlow not in ("home",):
            _r22("in")
        if low == "in" and _plow in ("arrive", "arrives",
                                     "arrived", "arriving") \
                and nlow in ("station", "airport"):
            _r22("at")
        # among + two -> between; between + all/everyone ->
        # among (between the three is left to the old rule).
        if low == "among" and (nlow == "two" or (
                nlow == "the" and _alow == "two")):
            _r22("between")
        if low == "between" and nlow in ("all", "everyone",
                                         "everybody"):
            _r22("among")
        # besides + pronoun after sit/stand/live -> beside;
        # beside that/this -> besides (beside the house stays).
        if low == "besides" and nlow in (
                "me", "him", "her", "us", "them", "you") \
                and _plow in ("sit", "sits", "sat", "sitting",
                              "stand", "stands", "stood",
                              "standing", "live", "lives",
                              "lived", "lie", "lies", "lay",
                              "put", "place", "placed"):
            _r22("beside")
        if low == "beside" and nlow in ("that", "this",
                                        "these", "those"):
            _r22("besides")
        # Verb + pronoun object slots: explain me -> explain
        # to me; tell/say to + pronoun -> drop to (was told
        # to go stays: next word is a verb, not a pronoun);
        # supply us by water -> with; accuse him for -ing ->
        # of; congratulate you for -> on; join to the club ->
        # drop to (join to form stays: verb follows).
        if low in ("explain", "explains", "explained",
                   "explaining") and nlow in (
                "me", "him", "her", "us", "them", "you"):
            _r22("to " + nxt[0], s0=nxt[1], e0=nxt[2])
        if low == "to" and _plow in ("tell", "tells", "told",
                                     "telling") and nlow in (
                "me", "him", "her", "us", "them", "you"):
            _r22("", s0=prev_end(text, (w, start, end, lang)),
                 e0=end)
        if low == "by" and _plow in ("me", "him", "her",
                                     "us", "them", "you") \
                and idx >= 2 and tokens[idx - 2][0].lower() \
                in ("supply", "supplies", "supplied",
                    "provide", "provides", "provided"):
            _r22("with")
        if low == "for" and nlow.endswith("ing") and any(
                t[0].lower() in ("accuse", "accuses",
                                 "accused", "accusing")
                for t in tokens[max(0, idx - 3):idx]):
            _r22("of")
        if low == "for" and any(
                t[0].lower() in ("congratulate",
                                 "congratulates",
                                 "congratulated")
                for t in tokens[max(0, idx - 3):idx]):
            _r22("on")
        if low == "to" and _plow in ("join", "joins",
                                     "joined", "joining") \
                and nlow in ("the", "a", "an", "our", "my",
                             "his", "her", "their"):
            _r22("", s0=prev_end(text, (w, start, end, lang)),
                 e0=end)
        if low == "to" and _plow in ("visit",) and idx >= 1 \
                and tokens[idx - 1][0].lower() == "visit" \
                and idx >= 2 and tokens[idx - 2][0].lower() \
                in ("i", "we", "you", "they", "he", "she",
                    "will", "can", "to"):
            _r22("", s0=prev_end(text, (w, start, end, lang)),
                 e0=end)
        # look forward for -> to; fed up from -> with;
        # busy in work/studies -> with (busy in the office
        # stays); interest for music -> in (interest for the
        # loan stays); made by leather -> of (made by hand /
        # by the company stays: material noun list).
        if low == "for" and _plow == "forward" and any(
                t[0].lower() in ("look", "looks", "looked",
                                 "looking")
                for t in tokens[max(0, idx - 2):idx]):
            _r22("to")
        if low == "from" and _plow == "up" and idx >= 2 \
                and tokens[idx - 2][0].lower() == "fed":
            _r22("with")
        if low == "in" and _plow == "busy" and nlow in (
                "work", "studies", "study", "reading",
                "writing"):
            _r22("with")
        if low == "for" and _plow == "interest" and nlow \
                not in ("the", "a", "an", "this", "that"):
            _r22("in")
        if low == "by" and _plow == "made" and nlow in (
                "leather", "wood", "gold", "silver", "iron",
                "steel", "plastic", "glass", "paper", "clay",
                "bamboo", "cotton", "silk", "wool", "stone",
                "marble", "bronze", "copper", "tin", "rubber"):
            _r22("of")
        # prevent/stop him to go -> from going; insist to
        # pay -> on paying; worth/busy/object to + verb ->
        # -ing (object to a noun stays).
        if low == "to" and nlow in EN_VERBS and idx >= 2 \
                and tokens[idx - 2][0].lower() in (
                    "prevent", "prevents", "prevented",
                    "stop", "stops", "stopped", "keep",
                    "keeps", "kept") and _plow in (
                    "me", "him", "her", "us", "them", "you",
                    "it"):
            _r22("from " + _en_ing(nlow), s0=start,
                 e0=nxt[2])
        if low == "to" and nlow in EN_VERBS and _plow in (
                "insist", "insists", "insisted",
                "insisting"):
            _r22("on " + _en_ing(nlow), s0=start, e0=nxt[2])
        if low == "to" and nlow in EN_VERBS and _plow in (
                "worth", "busy", "object", "objects",
                "objected"):
            _r22(_en_ing(nlow), kind="grammar", s0=start,
                 e0=nxt[2])
        # Adverb confusables in slot (warning):
        # maybe after subject + prep/adjective -> may be;
        # sentence-start May be + subject -> Maybe;
        # sometime after need/want/take or before ago ->
        # some time; already + to/for after be -> all ready;
        # all ready + past participle -> already;
        # all together + a/the -> altogether;
        # works hardly -> hard (hardly ever/works stays);
        # not seen him late -> lately; nearly the river ->
        # near; high educated / wide known -> -ly;
        # enough big -> big enough; verb + always + object
        # -> always + verb (am always late stays).
        if low == "maybe" and _plow in (
                "i", "you", "he", "she", "it", "we", "they") \
                and (nlow in ("at", "in", "on", "here",
                              "there", "busy", "late",
                              "ready", "sick", "ill", "happy",
                              "tired", "available", "free",
                              "right", "wrong", "true")
                     or nlow.endswith("ing")):
            _r22("may be", kind="grammar")
        if low == "may" and idx == 0 and nlow == "be" \
                and _alow in ("it", "he", "she", "they",
                              "we", "you", "there"):
            _r22("Maybe", kind="grammar", s0=start,
                 e0=nxt[2])
        if low == "sometime" and (_plow in (
                "need", "needs", "want", "wants", "take",
                "takes", "have", "has", "spend", "spends",
                "some") or nlow == "ago"):
            _r22("some time", kind="grammar")
        if low == "already" and nlow in ("to", "for") \
                and any(t[0].lower() in (
                    "am", "is", "are", "was", "were")
                    for t in tokens[max(0, idx - 3):idx]):
            _r22("all ready", kind="grammar")
        if low == "all" and nlow == "ready" and _alow in (
                "finished", "done", "gone", "seen", "eaten",
                "written", "read", "paid", "sent", "taken",
                "given", "made", "started", "reached",
                "arrived", "left", "come", "known"):
            _r22("already", kind="grammar", s0=start,
                 e0=nxt[2])
        if low == "all" and nlow == "together" and _alow \
                in ("a", "an", "the", "different"):
            _r22("altogether", kind="grammar", s0=start,
                 e0=nxt[2])
        if low == "hardly" and _plow in (
                "work", "works", "worked", "working", "try",
                "tries", "tried", "study", "studies",
                "studied") and nlow not in ("ever", "any",
                                            "anything"):
            _r22("hard", kind="grammar")
        if low == "late" and nxt is None and _plow in (
                "me", "him", "her", "them", "us", "you",
                "it") and {t[0].lower() for t in tokens} & {
                "not", "n't", "haven't", "hasn't", "hadn't",
                "never", "don't", "doesn't", "didn't"}:
            _r22("lately", kind="grammar")
        if low == "nearly" and nlow in ("the", "a", "an") \
                and _alow in ("river", "house", "school",
                              "road", "market", "station",
                              "village", "town", "city",
                              "door", "window", "sea", "lake",
                              "bridge", "office", "hospital"):
            _r22("near", kind="grammar")
        if low in ("high", "wide", "deep") and nlow in (
                "educated", "qualified", "skilled", "trained",
                "developed", "known", "used", "accepted",
                "read", "sorry", "concerned", "respected",
                "paid", "placed", "regarded"):
            _r22(low + "ly", kind="grammar")
        if low == "enough" and nlow in (
                "big", "small", "good", "old", "young",
                "tall", "short", "strong", "weak", "fast",
                "slow", "hot", "cold", "warm", "rich",
                "poor", "happy", "easy", "hard", "long",
                "wide", "deep", "high", "low", "clean",
                "bright", "dark", "safe", "sure", "ready",
                "kind", "sweet", "fresh", "soft", "rough",
                "sharp", "cheap", "near", "far", "soon"):
            _r22(nlow + " enough", kind="grammar",
                 s0=start, e0=nxt[2])
        if low in ("always", "usually", "often",
                   "sometimes", "never", "rarely",
                   "seldom") and prev is not None \
                and (_plow in EN_VERBS
                     or _plow in EN_VERB_3SG) \
                and nxt is not None \
                and (nxt[0][:1].isupper()
                     or nlow in ("to", "rice", "tea",
                                 "coffee", "water", "food",
                                 "english", "bangla",
                                 "bengali", "hindi", "music",
                                 "football", "cricket",
                                 "books", "homework")):
            _r22(low + " " + prev[0], kind="grammar",
                 s0=prev[1], e0=end)
        # Phrasal / verb-choice ESL classics (warning):
        # open/close the light/fan/tv -> turn on/off (open
        # the door stays); put off shoes -> take off, take
        # on coat -> put on (put off the meeting, take on
        # responsibility stay); give an exam -> take (teacher
        # in sentence stays); make homework -> do; eat
        # medicine -> take; learn me -> teach me; borrow me
        # -> lend me; beat the match -> won; win him -> beat.
        _dev22 = ("light", "fan", "tv", "television",
                  "radio", "ac")
        if low in ("open", "opens", "opened", "opening",
                   "close", "closes", "closed", "closing") \
                and nlow in ("the", "a", "an") \
                and _alow in _dev22:
            _r22("turn on" if low.startswith("open")
                 else "turn off", kind="grammar")
        if low in ("put", "puts", "putting") and nlow == "off" \
                and _alow in ("your", "his", "her", "my",
                              "their", "the", "a"):
            _obj22 = tokens[idx + 3][0].lower() \
                if idx + 3 < len(tokens) else ""
            if _obj22 in ("shoes", "shoe", "clothes",
                          "coat", "hat", "glasses", "shirt",
                          "dress", "socks", "jacket"):
                _r22("take off" if low == "put" else
                     "takes off", kind="grammar",
                     s0=start, e0=nxt[2])
        if low in ("take", "takes", "taking") \
                and nlow == "on" and _alow in (
                "your", "his", "her", "my", "their", "the",
                "a"):
            _obj22 = tokens[idx + 3][0].lower() \
                if idx + 3 < len(tokens) else ""
            if _obj22 in ("coat", "shirt", "clothes",
                          "shoes", "hat", "dress", "jacket",
                          "socks", "glasses"):
                _r22("put on" if low == "take" else
                     "puts on", kind="grammar",
                     s0=start, e0=nxt[2])
        if low in ("give", "gives", "gave", "giving",
                   "given") and nlow in ("an", "a", "the",
                                         "my", "his", "her",
                                         "their") \
                and _alow in ("exam", "exams", "test",
                              "tests") and not (
                {t[0].lower() for t in tokens} & {
                    "teacher", "professor", "examiner",
                    "sir", "madam"}):
            _r22({"give": "take", "gives": "takes",
                  "gave": "took", "giving": "taking",
                  "given": "taken"}[low], kind="grammar")
        if low in ("make", "makes", "made", "making") \
                and (nlow in ("homework", "exercise",
                              "exercises") or (
                    nlow in ("my", "his", "her", "their",
                             "your", "the") and _alow in (
                        "homework", "exercise",
                        "exercises"))):
            _r22({"make": "do", "makes": "does",
                  "made": "did", "making": "doing"}[low],
                 kind="grammar")
        if low in ("eat", "eats", "ate", "eating") \
                and (nlow in ("medicine", "tablet",
                              "tablets", "pill", "pills")
                     or (nlow in ("this", "the", "a", "an",
                                  "your", "my") and _alow
                         in ("medicine", "tablet",
                             "tablets", "pill", "pills"))):
            _r22({"eat": "take", "eats": "takes",
                  "ate": "took", "eating": "taking"}[low],
                 kind="grammar")
        if low in ("learn", "learns", "learned", "learnt") \
                and nlow in ("me", "him", "her", "us",
                             "them", "you"):
            _r22({"learn": "teach", "learns": "teaches",
                  "learned": "taught",
                  "learnt": "taught"}[low], kind="grammar")
        if low in ("borrow", "borrows", "borrowed") \
                and nlow in ("me", "him", "her", "us",
                             "them", "you"):
            _r22({"borrow": "lend", "borrows": "lends",
                  "borrowed": "lent"}[low], kind="grammar")
        if low in ("beat", "beats", "beaten") \
                and (nlow in ("the", "a", "an") and _alow in (
                    "match", "game", "race", "competition",
                    "tournament", "prize")):
            _past22 = bool({t[0].lower() for t in tokens}
                           & {"yesterday", "ago", "last"})
            _r22("won" if _past22 else
                 {"beat": "win", "beats": "wins",
                  "beaten": "won"}[low], kind="grammar")
        if low in ("win", "wins", "won") and nlow in (
                "me", "him", "her", "us", "them", "you"):
            _r22({"win": "beat", "wins": "beats",
                  "won": "beat"}[low], kind="grammar")
        if low in ("pass", "passes", "passed") \
                and nlow == "in" and _alow in (
                "the", "a", "an", "my", "his", "her"):
            _obj22 = tokens[idx + 3][0].lower() \
                if idx + 3 < len(tokens) else ""
            if _obj22 in ("exam", "exams", "test", "tests"):
                _r22("", kind="grammar",
                     s0=prev_end(text, nxt), e0=nxt[2])
        if low == "up" and _plow in ("cope", "copes",
                                     "coped", "coping") \
                and nlow == "with":
            _r22("", kind="grammar",
                 s0=prev_end(text, (w, start, end, lang)),
                 e0=end)

    # --- Round 13 pronoun-case slots (warning) -------------------
    # আমি বইটা দাও -> আমাকে; তাকে স্কুলে যায় -> সে;
    # আমাকে বইটা কোথায় -> আমার; সে আমি দেখল -> আমাকে.
    # Round 14: same slots inside embedded clauses after a
    # reporting verb / যে / comma (সে বলল যে তাকে আসবে -> সে;
    # মা বললেন, তোমাকে বসবে -> তুমি; আমি জানি সে আমি
    # দেখেছে -> আমাকে). Guards: imperative object (আমাকে
    # বইটা দাও), আমি-form verb with object (তাকে বইটা
    # দিলাম), infinitive+হবে frame (আমাকে যেতে হবে),
    # conditional clause, postpositions are correct.
    _bn_toks13 = [(t[0], t[1], t[2]) for t in tokens
                  if t[3] == "bn"]
    if _bn_toks13 and len(tokens) == len(_bn_toks13):
        _w13all = [_norm_bn(t[0]) for t in _bn_toks13]
        _obj13 = {_norm_bn(k): _norm_bn(v) for k, v in (
            ("আমাকে", "আমি"), ("তাকে", "সে"), ("তাঁকে", "তিনি"),
            ("তোমাকে", "তুমি"), ("আপনাকে", "আপনি"))}
        _poss13 = {_norm_bn(k): _norm_bn(v) for k, v in (
            ("আমাকে", "আমার"), ("তাকে", "তার"),
            ("তাঁকে", "তাঁর"), ("তোমাকে", "তোমার"),
            ("আপনাকে", "আপনার"))}
        _poss_nouns13 = {_norm_bn(x) for x in (
            "নাম", "বাড়ি", "বাবা", "মা", "ভাই", "বোন", "ছেলে",
            "মেয়ে", "মন", "স্কুলের", "বই", "খাতা", "কলম",
            "ব্যাগ", "ঘর", "দেশ", "গ্রাম", "শহর", "কাজ",
            "হাত", "চোখ", "মুখ", "শরীর", "স্বাস্থ্য", "পরিবার")}
        _imper13 = {_norm_bn(x) for x in (
            "দাও", "দিন", "দে", "করো", "করুন", "বলো", "বলুন",
            "শোনো", "শুনুন", "দেখো", "দেখুন", "নাও", "নিন",
            "করুন", "পড়ো", "পড়ুন", "বসো", "বসুন")}
        _ami_forms13 = {_norm_bn(q[0]) for q in _BN_VERB_QUADS} | {
            _norm_bn(t[0]) for t in _BN_FUTURE_TRIPLES}
        _se_forms13 = {_norm_bn(q[2]) for q in _BN_VERB_QUADS} | {
            _norm_bn(t[1]) for t in _BN_FUTURE_TRIPLES}
        _tumi_forms13 = {_norm_bn(q[1])
                         for q in _BN_VERB_QUADS} | _se_forms13
        _hon_forms13 = {_norm_bn(q[3]) for q in _BN_VERB_QUADS} | {
            _norm_bn(t[2]) for t in _BN_FUTURE_TRIPLES}
        _report14 = {_norm_bn(x) for x in (
            "বলল", "বললেন", "বলেছে", "বলেছেন", "বললাম",
            "জানাল", "জানালেন", "জানিয়েছে", "জানিয়েছেন",
            "শুনলাম", "শুনেছি", "শুনল", "জানি", "জানেন",
            "বলবে", "বলবেন", "জিজ্ঞেস",
            # Round 15: thought/report frames without যে
            # (সে ভাবল তাকে আসবে, খবর এলো তাকে পাস করেছে);
            # weak starts, intransitive guard below.
            "ভাবল", "ভাবলেন", "ভেবেছে", "ভাবছে",
            # Round 16: বুঝলেন/দেখলেন frames (মা বুঝলেন তাকে
            # অসুস্থ, বাবা দেখলেন তাকে খেলছে); also weak.
            "বুঝল", "বুঝলেন", "বুঝেছে",
            "দেখল", "দেখলেন", "দেখেছে",
            # Round 17: জানলেন/শুনলেন frames (মা জানলেন
            # তাকে অসুস্থ, বাবা শুনলেন তাকে কাঁদছে); weak.
            "জানল", "জানলেন", "জানলাম", "জেনেছে",
            "শুনলেন", "শুনেছে")}
        _starts14 = [0]
        _weak15 = set()
        for _i14, _w14 in enumerate(_w13all):
            if _w14 in _report14 and _i14 + 1 < len(_w13all):
                _st14 = _i14 + 1
                if _w14 == _norm_bn("জিজ্ঞেস") and _st14 < \
                        len(_w13all) and _w13all[_st14] in {
                        _norm_bn(x) for x in (
                            "করল", "করলেন", "করেছে", "করলাম")}:
                    _st14 += 1
                if _st14 < len(_w13all) and \
                        _w13all[_st14] == _norm_bn("যে"):
                    _st14 += 1
                if _st14 < len(_w13all):
                    _starts14.append(_st14)
                    if _w14 in {_norm_bn(x) for x in (
                            "ভাবল", "ভাবলেন", "ভেবেছে",
                            "ভাবছে", "বুঝল", "বুঝলেন",
                            "বুঝেছে", "দেখল", "দেখলেন",
                            "দেখেছে", "জানল", "জানলেন",
                            "জানলাম", "জেনেছে", "শুনল",
                            "শুনলাম", "শুনলেন", "শুনেছে")}:
                        _weak15.add(_st14)
            # খবর/সংবাদ এলো + clause (round 15)
            if _w14 == _norm_bn("এলো") and _i14 and \
                    _w13all[_i14 - 1] in {_norm_bn(x)
                                          for x in (
                                              "খবর", "সংবাদ",
                                              "চিঠি")} and \
                    _i14 + 1 < len(_w13all):
                _starts14.append(_i14 + 1)
                _weak15.add(_i14 + 1)
            # মনে হলো / শোনা গেল + clause (round 16):
            # আমার মনে হলো তাকে আসবে, শোনা গেল তাকে প্রথম
            # হয়েছে. Weak starts, intransitive guard below.
            if _i14 and _i14 + 1 < len(_w13all) and (
                    (_w14 == _norm_bn("হলো") and
                     _w13all[_i14 - 1] == _norm_bn("মনে")) or
                    (_w14 == _norm_bn("গেল") and
                     _w13all[_i14 - 1] in {
                         _norm_bn("শোনা"),
                         # Round 17: বোঝা গেল তাকে ক্লান্ত.
                         _norm_bn("বোঝা")})):
                _starts14.append(_i14 + 1)
                _weak15.add(_i14 + 1)
            if _w14 == _norm_bn("যে") and _i14 + 1 < len(_w13all):
                _starts14.append(_i14 + 1)
            if _i14 and "," in text[_bn_toks13[_i14 - 1][2]:
                                     _bn_toks13[_i14][1]]:
                _starts14.append(_i14)
        for _seg0 in sorted(set(_starts14)):
            _w13 = _w13all[_seg0:]
            if len(_w13) < 2:
                continue
            _case_fix13 = None
            _case_idx13 = 0
            if _w13[0] in _obj13 and len(_w13) > 1:
                _rest13 = _w13[1:]
                _has_imper13 = any(x in _imper13
                                   for x in _rest13)
                _has_ami13 = any(x in _ami_forms13
                                 for x in _rest13)
                # infinitive+হবে frame only (আমাকে যেতে
                # হবে); purpose infinitive + agreeing verb
                # (তোমাকে পড়তে বসবে) still flags.
                _infin13 = any(x.endswith(_norm_bn("তে"))
                               for x in _rest13) and any(
                    x in {_norm_bn(y) for y in (
                        "হবে", "হয়", "হলো", "হবেন")}
                    for x in _rest13)
                _cond13 = any(x in {_norm_bn(y) for y in (
                    "দিলে", "করলে", "হলে", "গেলে", "বললে",
                    "আসলে", "দেখলে", "শুনলে", "পড়লে", "লিখলে",
                    "খেললে", "থাকলে", "পারলে", "চাইলে", "পেলে",
                    "নিলে", "কিনলে", "বসলে", "উঠলে", "নামলে",
                    "চললে", "ফিরলে", "হাসলে", "কাঁদলে", "নাচলে",
                    "ঘুমালে", "জানলে", "বুঝলে", "শিখলে", "মানলে",
                    "ভাবলে", "ধরলে", "রাখলে", "ডাকলে", "কাটলে",
                    "ছাড়লে", "খেলে", "রাঁধলে", "আঁকলে")}
                    for x in _rest13)
                if _cond13 or _w13[1] in {_norm_bn(x) for x in (
                        "ছাড়া", "বিনা", "নিয়ে", "দিয়ে", "কাছে",
                        "সাথে", "জন্য",
                        # Round 16: object + conjunctive stays
                        # correct (তাকে দেখে মা হাসলেন).
                        "দেখে", "শুনে", "ভেবে", "বুঝে", "পেয়ে",
                        "ছেড়ে", "রেখে", "ধরে")}:
                    pass
                elif _w13[1] in _poss_nouns13 and \
                        not _has_imper13 and not _has_ami13 \
                        and not (_w13[1] == _norm_bn("মন")
                                 and len(_w13) > 2 and
                                 _w13[2] == _norm_bn("দিয়ে")):
                    _case_fix13 = _poss13[_w13[0]]
                elif _seg0 in _weak15 and not any(
                        x in {_norm_bn(y) for y in (
                            "আসবে", "আসে", "আসছি", "জিতবে",
                            "জিতব", "যাবে", "যাব", "হবে",
                            "পাস", "থাকবে", "থাকব", "হব",
                            "আছি", "আছে", "ফিরবে", "ফিরব",
                            # Round 16: state/intransitive
                            # predicates (তাকে অসুস্থ, তাকে
                            # খেলছে, তাকে প্রথম হয়েছে).
                            "অসুস্থ", "খেলছে", "হয়েছে",
                            "হয়েছেন", "কাঁদছে", "হাসছে",
                            "ঘুমাচ্ছে", "করেছি",
                            # Round 17 state predicates.
                            "ক্লান্ত", "ক্ষুধার্ত", "তৃষ্ণার্ত",
                            "ব্যস্ত", "রাগী", "খুশি", "দুঃখী")}
                        for x in _rest13):
                    # সে ভাবল তাকে ডাকবে: তাকে is the object
                    # of a transitive verb, stays correct.
                    pass
                elif _seg0 in _weak15:
                    # Weak frame + intransitive/state predicate:
                    # embedded subject must be nominative
                    # (মা বুঝলেন তাকে অসুস্থ -> সে অসুস্থ).
                    _case_fix13 = _obj13[_w13[0]]
                elif not _has_imper13 and not _infin13:
                    _nom13 = _obj13[_w13[0]]
                    _agree13 = (
                        _ami_forms13
                        if _nom13 == _norm_bn("আমি")
                        else _se_forms13
                        if _nom13 == _norm_bn("সে")
                        else _tumi_forms13
                        if _nom13 == _norm_bn("তুমি")
                        else _hon_forms13)
                    if any(x in _agree13 for x in _rest13) \
                            and not (
                                _nom13 != _norm_bn("আমি")
                                and _has_ami13):
                        _case_fix13 = _nom13
                    elif _w13[1].endswith(
                            tuple(_norm_bn(x) for x in (
                                "টা", "টি", "খানা"))) and any(
                            x in {_norm_bn(y) for y in (
                                "কোথায়", "কী", "কেমন")}
                            for x in _rest13):
                        _case_fix13 = _poss13[_w13[0]]
            elif _w13[0] == _norm_bn("আমি") and len(_w13) > 2 \
                    and any(x in {_norm_bn(y) for y in (
                        "দাও", "দিন")} for x in _w13[1:]) and \
                    _w13[1].endswith(tuple(_norm_bn(x) for x in (
                        "টা", "টি", "খানা", "খানি"))):
                _case_fix13 = _norm_bn("আমাকে")
            elif len(_w13) > 2 and _w13[0] in {
                    _norm_bn(x) for x in (
                        "আমি", "আমরা", "তুমি", "আপনি", "সে",
                        "তিনি", "তারা", "তোমরা", "আপনারা")} \
                    and _w13[1] in {_norm_bn(x) for x in (
                        "আমি", "তুমি", "আপনি")} and \
                    _w13[1] != _w13[0] and not any(
                        x in {_norm_bn(y) for y in (
                            "ও", "এবং", "দুজন", "দুজনেই", "সবাই",
                            "একসাথে")} for x in _w13):
                _case_fix13 = {_norm_bn(k): _norm_bn(v)
                               for k, v in (
                                   ("আমি", "আমাকে"),
                                   ("তুমি", "তোমাকে"),
                                   ("আপনি", "আপনাকে"))}[_w13[1]]
                _case_idx13 = 1
            if _case_fix13:
                _ct = _bn_toks13[_seg0 + _case_idx13]
                if not any(i.start == _ct[1] for i in issues):
                    issues.append(_issue(
                        _ct[1], _ct[2], _ct[0], "grammar", "bn",
                        [_case_fix13], severity="warning",
                        explanation="এই জায়গায় সর্বনামের এই "
                                    "রূপটা বসে না।"))

    # --- Round 23: en article/determiner + verb-pattern frames,
    # bn remaining case/agreement frames ---------------------------
    # General slot mechanisms (warning unless certain, accept-only).
    # Correct member of each frame in its own slot is never flagged:
    # guards sit beside each rule and the round-23 correct set
    # covers them.
    def _r23(tok, fix, kind="grammar", sev="warning"):
        s0, e0 = tok[1], tok[2]
        for i in issues:
            if i.start == s0:
                if fix and (not i.suggestions
                            or i.suggestions[0] != fix):
                    if fix in i.suggestions:
                        i.suggestions.remove(fix)
                    i.suggestions.insert(0, fix)
                return
            if i.start < s0 < i.end:
                return  # already covered by a wider issue
        f = fix
        if f and tok[0][:1].isupper() and f[:1].islower():
            f = f[:1].upper() + f[1:]
        issues.append(_issue(s0, e0, tok[0], kind, tok[3], [f],
                             severity=sev))

    def _r23span(s0, e0, fix, kind="grammar", sev="warning",
                 lang="en"):
        for i in issues:
            if i.start == s0 and i.end == e0:
                if fix and (not i.suggestions
                            or i.suggestions[0] != fix):
                    if fix in i.suggestions:
                        i.suggestions.remove(fix)
                    i.suggestions.insert(0, fix)
                return
            if i.start < e0 and s0 < i.end:
                if s0 <= i.start and i.end <= e0:
                    continue  # contained: replaced below
                return
        issues[:] = [i for i in issues
                     if not (s0 <= i.start and i.end <= e0
                             and not (i.start == s0
                                      and i.end == e0))]
        f = fix
        if f and text[s0:s0 + 1].isupper() and f[:1].islower():
            f = f[:1].upper() + f[1:]
        issues.append(_issue(s0, e0, text[s0:e0], kind, lang, [f],
                             severity=sev))

    def _sent_break(a, b):
        return any(c in ".!?।" for c in text[a[2]:b[1]])

    _R23_IRREG_PL = {"children", "men", "women", "people", "feet",
                     "teeth", "mice", "geese", "oxen", "scissors",
                     "trousers", "glasses", "clothes", "stairs",
                     "criteria", "phenomena", "bacteria", "alumni",
                     "cattle", "police"}
    _R23_SING = {"children": "child", "men": "man",
                 "women": "woman", "people": "person",
                 "feet": "foot", "teeth": "tooth", "mice": "mouse",
                 "geese": "goose", "oxen": "ox"}

    def _r23_plural(w):
        if w in _R23_IRREG_PL:
            return True
        return (len(w) > 2 and w.endswith("s")
                and not w.endswith(("ss", "us", "is"))
                and w not in EN_PLURAL_WAS_GUARD
                and w not in ("this", "yes", "always", "perhaps",
                              "sometimes", "news"))

    def _r23_singularize(w):
        if w in _R23_SING:
            return _R23_SING[w]
        if w.endswith("ies") and len(w) > 3:
            return w[:-3] + "y"
        if w.endswith(("ses", "xes", "zes", "ches", "shes")):
            return w[:-2]
        if w.endswith("s") and not w.endswith("ss"):
            return w[:-1]
        return w

    def _r23_pluralize(w):
        inv = {v: k for k, v in _R23_SING.items()}
        if w in inv:
            return inv[w]
        if w.endswith(("s", "x", "z", "ch", "sh")):
            return w + "es"
        if w.endswith("y") and w[-2:-1] not in "aeiou":
            return w[:-1] + "ies"
        return w + "s"

    _R23_VERBS = set(EN_VERBS) | set(_EN_BASE_VERBS) | {
        "enjoy", "finish", "avoid", "mind", "suggest", "practice",
        "practise", "consider", "imagine", "admit", "deny", "risk",
        "miss", "keep", "cross", "laugh", "cry", "smile", "wait",
        "listen", "look", "watch", "hear", "feel", "notice",
        "decide", "hope", "promise", "agree", "refuse", "manage",
        "afford", "choose", "expect", "offer", "prepare",
        "pretend", "learn", "teach", "help", "thank", "open",
        "close", "wash", "eat", "tell", "say", "speak", "read",
        "write", "play", "go", "come", "see", "make", "let",
        "take", "give", "bring", "buy", "sell", "send", "meet",
        "visit", "travel", "stay", "leave", "arrive", "return",
        "start", "stop", "try", "want", "need", "like", "love",
        "hate", "prefer", "remember", "forget", "begin",
        "continue", "seem", "appear", "happen", "belong",
        "depend", "exist", "matter", "contain", "consist",
        "own", "possess", "understand", "believe", "know",
        "think", "mean", "show", "call", "ask", "answer",
        "explain", "describe", "discuss", "mention", "report",
        "announce", "declare", "admit", "deny", "suggest",
        "recommend", "advise", "warn", "remind", "invite",
        "allow", "permit", "forbid", "prevent", "force",
        "encourage", "persuade", "order", "command", "request",
        "beg", "urge", "instruct", "direct", "lead", "guide",
    }

    def _r23_base_of_ing(w):
        if not w.endswith("ing") or len(w) < 5:
            return None
        stem = w[:-3]
        cands = [stem, stem + "e"]
        if len(stem) >= 2 and stem[-1] == stem[-2]:
            cands.append(stem[:-1])
        if stem.endswith("y"):
            cands.append(stem[:-1] + "ie")
        for c in cands:
            if c in _R23_VERBS:
                return c
        return None

    _R23_GERUND_V = {"enjoy", "finish", "avoid", "mind", "suggest",
                     "practice", "practise", "consider", "imagine",
                     "admit", "deny", "risk", "miss", "keep",
                     "enjoys", "finishes", "avoids", "minds",
                     "suggests", "practices", "practises",
                     "considers", "imagines", "admits", "denies",
                     "risks", "misses", "keeps", "enjoyed",
                     "finished", "avoided", "minded", "suggested",
                     "practiced", "practised", "considered",
                     "imagined", "admitted", "denied", "risked",
                     "missed", "kept"}
    _R23_INF_V = {"want", "hope", "decide", "plan", "promise",
                  "agree", "refuse", "manage", "afford", "choose",
                  "expect", "offer", "prepare", "pretend", "wants",
                  "hopes", "decides", "plans", "promises", "agrees",
                  "refuses", "manages", "affords", "chooses",
                  "expects", "offers", "prepares", "pretends",
                  "wanted", "hoped", "decided", "planned",
                  "promised", "agreed", "refused", "managed",
                  "afforded", "chose", "expected", "offered",
                  "prepared", "pretended"}
    _R23_BE = {"am", "is", "are", "was", "were", "be", "been",
               "being"}
    _R23_PROF = {"teacher", "doctor", "engineer", "nurse",
                 "farmer", "driver", "singer", "writer", "player",
                 "student", "lawyer", "officer", "manager", "cook",
                 "policeman", "policewoman", "artist", "actor",
                 "actress", "scientist", "professor", "headmaster",
                 "principal", "clerk", "worker", "tailor",
                 "carpenter", "pilot", "soldier", "judge",
                 "minister", "leader", "member", "friend",
                 "neighbour", "neighbor", "visitor", "guest",
                 "stranger", "baby", "child", "man", "woman",
                 "boy", "girl", "person", "human", "muslim",
                 "hindu", "christian", "bangladeshi", "indian"}
    _R23_ABSTRACT = {"honesty", "courage", "patience", "kindness",
                     "happiness", "health", "wealth", "education",
                     "knowledge", "truth", "love", "peace",
                     "freedom", "justice", "beauty", "nature",
                     "life", "death", "time", "history", "science",
                     "music", "art", "literature", "poverty",
                     "success", "failure", "wisdom", "anger",
                     "fear", "hope", "faith", "charity", "modesty",
                     "sincerity", "generosity", "humility"}
    _R23_SPORT = {"football", "cricket", "tennis", "badminton",
                  "basketball", "volleyball", "hockey", "chess",
                  "carrom", "kabaddi", "rugby", "golf", "baseball",
                  "table-tennis"}
    _R23_PERSON_N = {"man", "woman", "girl", "boy", "teacher",
                     "student", "friend", "brother", "sister",
                     "father", "mother", "uncle", "aunt", "doctor",
                     "nurse", "player", "singer", "writer",
                     "leader", "member", "person", "child",
                     "baby", "lady", "gentleman", "king", "queen",
                     "prince", "princess", "actor", "actress",
                     "artist", "officer", "worker", "farmer",
                     "driver", "cook", "guest", "visitor",
                     "neighbour", "neighbor", "cousin", "husband",
                     "wife", "son", "daughter", "grandfather",
                     "grandmother", "headmaster", "principal"}

    for _i23, _t23 in enumerate(tokens):
        _w23, _s23, _e23, _l23 = _t23
        _p23 = tokens[_i23 - 1] if _i23 else None
        _n23 = tokens[_i23 + 1] if _i23 + 1 < len(tokens) else None
        _n2_23 = (tokens[_i23 + 2]
                  if _i23 + 2 < len(tokens) else None)
        if _p23 is not None and _sent_break(_p23, _t23):
            _p23 = None
        if _n23 is not None and _sent_break(_t23, _n23):
            _n23 = None
            _n2_23 = None
        elif _n2_23 is not None and _n23 is not None and \
                _sent_break(_n23, _n2_23):
            _n2_23 = None
        _pl23 = _p23[0].lower() if _p23 else ""
        _nl23 = _n23[0].lower() if _n23 else ""
        _n2l23 = _n2_23[0].lower() if _n2_23 else ""
        _low23 = _w23.lower()

        if _l23 == "en":
            # this/that + plural -> these/those; these/those +
            # singular -> this/that (determiner slot only: after
            # be/and/but/prep or sentence start, so relative
            # "the book that boys read" never flags).
            if _low23 in ("this", "that", "these", "those") \
                    and _nl23 and _pl23 in (
                        "", "is", "are", "was", "were", "and",
                        "but", "in", "on", "at", "for", "with",
                        "from", "to", "of", "about", "like") \
                    and _nl23 not in (
                        "morning", "evening", "afternoon", "night",
                        "week", "month", "year", "time", "day",
                        "one", "way") \
                    and _nl23 not in EN_UNCOUNTABLE_BASE \
                    and _nl23 not in EN_VERB_3SG:
                if _low23 in ("this", "that") \
                        and _r23_plural(_nl23):
                    _r23(_t23, "these" if _low23 == "this"
                         else "those", "grammar")
                elif _low23 in ("these", "those") \
                        and not _r23_plural(_nl23) \
                        and _nl23 not in _R23_BE \
                        and _nl23 not in ("days",) \
                        and _n2l23 in _R23_BE | {"has", "have",
                                                 "was", "were"}:
                    _r23(_t23, "this" if _low23 == "these"
                         else "that", "grammar")
            # much/many, few/little by countability of next noun
            if _low23 == "many" and _nl23 in EN_UNCOUNTABLE_BASE:
                _r23(_t23, "much", "grammar")
            if _low23 == "much" and _r23_plural(_nl23) \
                    and _nl23 not in ("better", "more", "less"):
                _r23(_t23, "many", "grammar")
            if _low23 == "few" and _nl23 in EN_UNCOUNTABLE_BASE:
                _r23(_t23, "little", "grammar")
            if _low23 == "little" and _r23_plural(_nl23) \
                    and _pl23 != "a":
                _r23(_t23, "few", "grammar")
            if _low23 == "little" and _pl23 == "a" \
                    and _r23_plural(_nl23):
                _r23(_t23, "few", "grammar")
            # some -> any after negation in the same sentence
            if _low23 == "some" and _nl23 \
                    and not _r23_plural(_nl23) or \
                    (_low23 == "some" and _r23_plural(_nl23)):
                _back23 = [t[0].lower() for t in
                           tokens[max(0, _i23 - 6):_i23]]
                if any(x in ("don't", "doesn't", "didn't", "not",
                             "never", "no", "cannot", "can't",
                             "won't", "isn't", "aren't", "wasn't",
                             "weren't", "haven't", "hasn't",
                             "hadn't", "wouldn't", "shouldn't",
                             "couldn't") for x in _back23) \
                        and _n2l23 != "but":
                    _r23(_t23, "any", "grammar")
            # each/every + plural noun -> singular
            if _low23 in ("each", "every") and _n23 is not None \
                    and _r23_plural(_nl23):
                _r23(_n23, _r23_singularize(_nl23), "grammar")
            # possessive determiner in pronoun slot: my -> mine
            # (before be-verb or clause end; her/his excluded,
            # object "I saw her" is correct).
            if _low23 in ("my", "your", "our", "their") and (
                    _nl23 in _R23_BE or _n23 is None) \
                    and _p23 is not None \
                    and not (_low23 == "their" and _pl23 in (
                        "over", "under", "near", "behind",
                        "beside", "in", "on", "at", "to",
                        "from", "with", "for", "by")):
                _r23(_t23, {"my": "mine", "your": "yours",
                            "our": "ours", "their": "theirs"}[_low23],
                     "grammar")
            # another + plural -> other
            if _low23 == "another" and _r23_plural(_nl23):
                _r23(_t23, "other", "grammar")
            # the/a + possessive or demonstrative -> drop article
            if _low23 in ("the", "a", "an") and _nl23 in (
                    "my", "your", "his", "her", "our", "their",
                    "its", "this", "that", "these", "those"):
                _r23span(_s23, _e23 + 1, "", "article",
                         sev="warning")
            # both of the + singular -> plural
            if _low23 == "both" and _nl23 == "of" \
                    and _n2l23 == "the" and _i23 + 3 < len(tokens):
                _nn23 = tokens[_i23 + 3]
                if not _r23_plural(_nn23[0].lower()) \
                        and _nn23[0].lower() not in (
                            "time", "way", "day", "side", "end"):
                    _r23(_nn23, _r23_pluralize(_nn23[0].lower()),
                         "grammar")
            # most/some/all/none of + bare plural -> of the
            if _low23 in ("most", "some", "all", "none", "many",
                          "much", "few", "several") \
                    and _nl23 == "of" and _r23_plural(_n2l23):
                _r23span(_s23, _n2_23[2],
                         _w23 + " of the " + _n2_23[0], "article")
            # be/become + profession/role noun -> a/an + noun
            if _low23 in _R23_PROF and _pl23 in (
                    "am", "is", "are", "was", "were", "become",
                    "became", "becomes", "becoming", "be"):
                _art23 = "an" if _low23[:1] in "aeiou" else "a"
                _r23(_t23, _art23 + " " + _w23, "article")
            # The + abstract noun + be (generic) -> drop The;
            # "the honesty of..." (specific) never flags.
            if _low23 == "the" and _nl23 in _R23_ABSTRACT \
                    and _n2l23 in _R23_BE \
                    and _i23 + 3 < len(tokens) \
                    and tokens[_i23 + 3][0].lower() == "the":
                _r23span(_s23, _e23 + 1, "", "article")
            # play the + sport -> play sport (instruments keep)
            if _low23 == "the" and _nl23 in _R23_SPORT \
                    and _pl23 in ("play", "plays", "played",
                                  "playing"):
                _r23span(_s23, _e23 + 1, "", "article")
            # by the bus/train (means of transport) -> by bus;
            # "by the bus stop" (place) never flags.
            if _low23 == "the" and _nl23 in (
                    "bus", "train", "car", "plane", "boat",
                    "rickshaw", "taxi", "launch", "steamer",
                    "bicycle", "cycle") and _pl23 == "by" \
                    and _n2l23 not in ("stop", "station",
                                       "stand", "driver"):
                _r23span(_s23, _e23 + 1, "", "article")
            # be + superlative + noun -> the superlative
            # ("is best to..." and "my best friend" never flag)
            if _low23 in EN_SUPERLATIVES and _pl23 in _R23_BE \
                    and _nl23 and _nl23 not in (
                        "to", "of", "in", "at", "for", "and",
                        "but", "") \
                    and not _r23_plural(_nl23):
                _r23(_t23, "the " + _w23, "article")
            # don't/doesn't/didn't + can -> can't (span)
            if _low23 in ("don't", "doesn't", "didn't",
                          "do", "does") and _nl23 == "can" \
                    and not (_low23 in ("do", "does")
                             and _n2l23 in ("you", "he", "she")):
                if _low23 in ("don't", "doesn't", "didn't"):
                    _r23span(_s23, _n23[2], "can't", "grammar")
            # be + base verb -> -ing; habitual marker -> drop be
            if _low23 in ("am", "is", "are", "was", "were") \
                    and _nl23 in _R23_VERBS \
                    and _nl23 not in ("be", "have", "do", "work",
                                      "love", "hope", "help",
                                      "change", "rest", "play",
                                      "open", "close", "free",
                                      "present", "absent",
                                      "sure", "certain", "ready",
                                      "available", "possible",
                                      "necessary", "important",
                                      "different", "similar",
                                      "special", "common",
                                      "general", "public",
                                      "private", "local",
                                      "national", "natural",
                                      "normal", "usual",
                                      "usual") \
                    or (_low23 in ("am", "is", "are", "was",
                                   "were")
                        and _nl23 == "play"
                        and _n2l23 in _R23_SPORT | {"football",
                                                   "cricket",
                                                   "with", "in",
                                                   "outside"}):
                _sent23 = {t[0].lower() for t in tokens
                           if t[3] == "en"}
                if _sent23 & {"every", "always", "usually",
                              "daily", "often", "regularly"} \
                        and _low23 in ("am", "is", "are"):
                    _r23span(_s23, _n23[2], _n23[0], "grammar")
                elif _n23 is not None:
                    _r23(_n23, _en_ing(_nl23), "grammar")
            # infinitive verb + to + -ing -> to + base
            # (look forward to / be used to never flag: prev of
            # "to" is not an infinitive verb there)
            if _low23 == "to" and _pl23 in _R23_INF_V \
                    and _r23_base_of_ing(_nl23):
                _r23(_n23, _r23_base_of_ing(_nl23), "grammar")
            # for to + base -> to + base (drop for)
            if _low23 == "for" and _nl23 == "to" \
                    and _n2l23 in _R23_VERBS and not any(
                        t[0].lower() in ("thank", "thanks",
                                         "sorry", "grateful")
                        for t in tokens[max(0, _i23 - 3):_i23]):
                _r23span(_s23, _n2_23[2], "to " + _n2_23[0],
                         "grammar")
            # had better to / would rather to -> drop to
            if _low23 == "to" and _pl23 in ("better", "rather") \
                    and _nl23 in _R23_VERBS:
                _back23 = [t[0].lower() for t in
                           tokens[max(0, _i23 - 3):_i23]]
                if "had" in _back23 or "would" in _back23 \
                        or "'d" in _back23:
                    _r23span(_s23, _n23[2], _n23[0], "grammar")
            # used to + -ing -> used to + base (be/get used to
            # + -ing is correct and never flags)
            if _low23 == "used" and _nl23 == "to" \
                    and _r23_base_of_ing(_n2l23) \
                    and _pl23 not in ("am", "is", "are", "was",
                                      "were", "be", "get", "gets",
                                      "got", "getting", "become",
                                      "became"):
                _r23(_n2_23, _r23_base_of_ing(_n2l23), "grammar")
            # gerund verb + to + base -> -ing
            if _low23 in _R23_GERUND_V and _nl23 == "to" \
                    and _n2l23 in _R23_VERBS:
                _r23span(_n23[1], _n2_23[2], _en_ing(_n2l23),
                         "grammar")
            # infinitive verb + -ing -> to + base
            if _low23 in _R23_INF_V \
                    and _r23_base_of_ing(_nl23):
                _r23(_n23, "to " + _r23_base_of_ing(_nl23),
                     "grammar")
            # make/let/have/see/hear/watch/feel/notice + object
            # + to + base -> bare infinitive
            if _low23 in ("make", "makes", "made", "let", "lets",
                          "have", "has", "had", "see", "sees",
                          "saw", "hear", "hears", "heard", "watch",
                          "watches", "watched", "feel", "feels",
                          "felt", "notice", "notices", "noticed") \
                    and _nl23 in ("me", "him", "her", "us",
                                  "them", "you", "it") \
                    and _n2l23 == "to" and _i23 + 3 < len(tokens) \
                    and tokens[_i23 + 3][0].lower() in _R23_VERBS:
                _v23 = tokens[_i23 + 3]
                _r23span(_n2_23[1], _v23[2], _v23[0], "grammar")
            # preposition + base verb -> -ing. before/after/
            # without take a clause or noun; noun-homograph
            # verbs (work/help/play) and noun objects guard it.
            if _low23 in ("before", "after", "without") \
                    and _nl23 in _R23_VERBS \
                    and _nl23 not in ("work", "play", "help",
                                      "school", "lunch", "dinner",
                                      "breakfast", "class",
                                      "exam", "meeting"):
                _r23(_n23, _en_ing(_nl23), "grammar")
            if _low23 in ("for", "of", "in", "on", "about",
                          "by", "at") and _nl23 in _R23_VERBS \
                    and _nl23 not in ("work", "play",
                                      "love", "hope", "change",
                                      "rest", "need", "use",
                                      "order", "place", "school",
                                      "home", "time", "fact",
                                      "front", "spite", "case",
                                      "charge", "danger") \
                    and _n2l23 in ("me", "him", "her", "us",
                                   "them", "you", "it", "the",
                                   "a", "an", "my", "his",
                                   "their", "our", "your",
                                   "here", "there", "english",
                                   "bangla", "bengali") \
                    and (_pl23 in ("thank", "thanks", "tired",
                                  "interested", "afraid",
                                  "capable", "fond", "good",
                                  "bad", "sick", "bored",
                                  "excited", "worried", "sorry",
                                  "proud", "ashamed", "guilty",
                                  "responsible", "famous",
                                  "known", "ready", "busy",
                                  "instead", "because",
                                  "without", "before", "after")
                         or any(t[0].lower() in (
                             "thank", "thanks", "tired",
                             "interested", "afraid", "fond",
                             "sick", "bored", "excited",
                             "worried", "sorry", "proud",
                             "ashamed", "guilty", "busy",
                             "instead")
                             for t in tokens[max(0, _i23 - 2):_i23])):
                _r23(_n23, _en_ing(_nl23), "grammar")
            # object pronoun after preposition: to she -> her
            if _low23 in ("to", "for", "with", "from", "by",
                          "at", "about", "before", "after",
                          "without", "between", "among",
                          "beside", "behind", "near") \
                    and _nl23 in ("she", "he", "they", "i",
                                  "we") and _n2l23 != "who":
                _r23(_n23, {"she": "her", "he": "him",
                            "they": "them", "i": "me",
                            "we": "us"}[_nl23], "grammar")
            # between/for/with ... and I -> and me
            if _low23 == "i" and _pl23 == "and" and any(
                    t[0].lower() in ("between", "for", "with",
                                     "to", "from", "by")
                    for t in tokens[max(0, _i23 - 4):_i23]):
                _r23(_t23, "me", "grammar")
            # hisself/theirselves -> himself/themselves
            if _low23 in ("hisself", "theirselves"):
                _r23(_t23, {"hisself": "himself",
                            "theirselves": "themselves"}[_low23],
                     "grammar", sev="error")
            # person noun + which -> who; thing noun + who
            if _low23 == "which" and _pl23 in _R23_PERSON_N:
                _r23(_t23, "who", "grammar")
            # so + a/an -> such; such + adjective (no noun) -> so
            if _low23 == "so" and _nl23 in ("a", "an"):
                _r23(_t23, "such", "grammar")
            if _low23 == "such" and _nl23 in (
                    "happy", "sad", "good", "bad", "big", "small",
                    "beautiful", "nice", "kind", "tired", "busy",
                    "hot", "cold", "easy", "difficult", "hard",
                    "important", "interesting", "famous",
                    "popular", "useful", "expensive", "cheap") \
                    and _n2l23 in ("", "today", "now", "very",
                                   "and", "but", "that"):
                _r23(_t23, "so", "grammar")
            # direct question: wh + subject + be -> wh + be +
            # subject; wh + subject + verb -> wh + do/does +
            # subject + base. Indirect (know/ask/tell + wh +
            # be + subject) -> statement order.
            _WH23 = ("where", "what", "why", "when", "how",
                     "who", "which", "whose")
            _SUBJ23 = ("i", "you", "he", "she", "it", "we",
                       "they")
            if _low23 in _WH23 and _p23 is None \
                    and _nl23 in _SUBJ23 and not (
                    _low23 in ("when", "while", "before",
                               "after", "until", "since")
                    and "," in text):
                if _n2l23 in ("am", "is", "are", "was", "were"):
                    _r23span(_n23[1], _n2_23[2],
                             _n2_23[0] + " " + _n23[0], "grammar")
                elif _n2l23 in EN_VERB_3SG:
                    _r23span(_n23[1], _n2_23[2],
                             "does " + _n23[0] + " "
                             + EN_VERB_3SG[_n2l23], "grammar")
                elif _n2l23 in _R23_VERBS and _nl23 in (
                        "i", "you", "we", "they"):
                    _r23span(_n23[1], _n2_23[2],
                             "do " + _n23[0] + " " + _n2_23[0],
                             "grammar")
            if _low23 in _WH23 and _pl23 in (
                    "know", "ask", "asked", "tell", "told",
                    "wonder", "remember", "forget", "see",
                    "understand", "me", "us", "him", "her",
                    "them", "you") and _nl23 in (
                    "am", "is", "are", "was", "were"):
                if _n2l23 in _SUBJ23:
                    _r23span(_s23, _n2_23[2],
                             _w23 + " " + _n2_23[0] + " "
                             + _n23[0], "grammar")
                elif _n2l23 in ("my", "your", "his", "her",
                                "our", "their", "its") \
                        and _i23 + 3 < len(tokens):
                    _nn23 = tokens[_i23 + 3]
                    _r23span(_s23, _nn23[2],
                             _w23 + " " + _n2_23[0] + " "
                             + _nn23[0] + " " + _n23[0],
                             "grammar")

        if _l23 == "bn":
            _nw23 = _norm_bn(_w23)
            _pw23 = _norm_bn(_p23[0]) if _p23 else ""
            _nw2_23 = _norm_bn(_n23[0]) if _n23 else ""
            _POSS23 = {"আমি": "আমার", "তুমি": "তোমার",
                       "সে": "তার", "তারা": "তাদের",
                       "আমরা": "আমাদের", "আপনি": "আপনার",
                       "তিনি": "তাঁর", "তুই": "তোর",
                       "তোমরা": "তোমাদের",
                       "আপনারা": "আপনাদের"}
            _POSS23 = {_norm_bn(k): _norm_bn(v)
                       for k, v in _POSS23.items()}

            def _gen23(noun):
                kin = {"মা": "মায়ের", "ভাই": "ভাইয়ের",
                       "বোন": "বোনের", "মেয়ে": "মেয়ের",
                       "ছেলে": "ছেলের", "বাবা": "বাবার"}
                kin = {_norm_bn(k): _norm_bn(v)
                       for k, v in kin.items()}
                if noun in kin:
                    return kin[noun]
                if noun.endswith(("া", "ি", "ী", "ু", "ূ", "ো")):
                    return noun + "র"
                return noun + _norm_bn("ের")

            # pronoun + নাম/বাড়ি/বয়স/ঠিকানা + question word
            # later in sentence -> possessive (তুমি নাম কী)
            if _nw23 in _POSS23 and _nw2_23 in {
                    _norm_bn(x) for x in (
                        "নাম", "বাড়ি", "বয়স", "ঠিকানা",
                        "পরিচয়", "পেশা")} and any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "কী", "কোথায়", "কত", "কেমন")}
                    for t in tokens[_i23:_i23 + 5]
                    if t[3] == "bn"):
                _r23(_t23, _POSS23[_nw23], "grammar")
            # name/kinship + kinship/নাম: রহিম বাবা -> রহিমের
            # বাবা; আমার মা নাম -> মায়ের নাম (sentence-initial
            # or after possessive; verb/adjective heads guard)
            if _nw2_23 in {_norm_bn(x) for x in (
                    "বাবা", "মা", "ভাই", "বোন", "ছেলে",
                    "মেয়ে", "বন্ধু", "স্বামী", "স্ত্রী")} \
                    and _p23 is None \
                    and _nw23 not in _POSS23 \
                    and _nw23 not in {_norm_bn(x) for x in (
                        "বাবা", "মা", "ভাই", "বোন", "ছেলে",
                        "মেয়ে", "বন্ধু", "স্বামী", "স্ত্রী",
                        "দাদা", "দাদি", "নানা", "নানি",
                        "চাচা", "মামা", "খালা", "ফুফু",
                        "একজন", "দুজন", "দুইজন", "তিনজন",
                        "চারজন", "পাঁচজন", "কয়েকজন",
                        "অনেক", "সব", "প্রত্যেক", "প্রতিটি",
                        "এক", "দুই", "তিন", "চার", "পাঁচ",
                        "ছয়", "সাত", "আট", "নয়", "দশ",
                        "কয়েক", "কিছু", "কোনো", "কোন",
                        "আমি", "তুমি", "সে", "তারা", "আমরা",
                        "আপনি", "তিনি", "তুই", "তোমরা",
                        "আপনারা", "আজ", "কাল", "এখন",
                        "তখন", "সবাই", "কেউ", "কেউই")} \
                    and _nw23 not in {_norm_bn(x) for x in (
                        "আমার", "তোমার", "তার", "তাদের",
                        "আমাদের", "আপনার", "এই", "ওই",
                        "সেই", "এক", "বড়", "ছোট", "ভালো",
                        "নতুন", "পুরনো", "সুন্দর")} \
                    and not _nw23.endswith(tuple(
                        _norm_bn(x) for x in (
                            "ের", "এর", "ার", "ির", "দের",
                            "কে", "তে", "টা", "টি", "রা",
                            "খানা", "খানি", "জন", "গুলো",
                            "গুলি", "টো", "টে"))):
                _r23(_t23, _gen23(_nw23), "grammar")
            if _nw23 in {_norm_bn(x) for x in (
                    "মা", "বাবা", "ভাই", "বোন", "ছেলে",
                    "মেয়ে")} and _nw2_23 in {
                    _norm_bn(x) for x in (
                        "নাম", "বাড়ি", "বয়স", "কাজ",
                        "ঠিকানা", "কথা")} and _pw23 in {
                    _norm_bn(x) for x in (
                        "আমার", "তোমার", "তার", "তাদের",
                        "আমাদের", "আপনার", "তাঁর")}:
                _r23(_t23, _gen23(_nw23), "grammar")
            # pronoun + থেকে + subject + comparative adjective
            # -> possessive চেয়ে (আমি থেকে সে বড়)
            if _nw23 in _POSS23 and _nw2_23 == _norm_bn("থেকে") \
                    and any(_norm_bn(t[0]) in {
                        _norm_bn(x) for x in (
                            "বড়", "ছোট", "ভালো", "খারাপ",
                            "বেশি", "কম", "লম্বা", "খাটো",
                            "ধনী", "গরিব", "শক্তিশালী",
                            "দুর্বল", "সুন্দর", "বুদ্ধিমান")}
                        for t in tokens[_i23:_i23 + 6]
                        if t[3] == "bn"):
                _r23span(_s23, _n23[2],
                         _POSS23[_nw23] + " "
                         + _norm_bn("চেয়ে"),
                         "grammar", lang="bn")
            # classifier জন with inanimate noun -> টা/টি form
            _CLS23 = {"একজন": "একটি", "দুজন": "দুটো",
                      "তিনজন": "তিনটি", "চারজন": "চারটি",
                      "পাঁচজন": "পাঁচটি", "ছয়জন": "ছয়টি",
                      "সাতজন": "সাতটি", "আটজন": "আটটি",
                      "নয়জন": "নয়টি", "দশজন": "দশটি",
                      "কয়েকজন": "কয়েকটি"}
            _CLS23 = {_norm_bn(k): _norm_bn(v)
                      for k, v in _CLS23.items()}
            if _nw23 in _CLS23 and _nw2_23 in {
                    _norm_bn(x) for x in (
                        "বই", "কলম", "গাড়ি", "মোবাইল", "ঘর",
                        "বাড়ি", "টেবিল", "চেয়ার", "খাতা",
                        "কাগজ", "কম্পিউটার", "ফোন", "ঘড়ি",
                        "জামা", "কাপড়", "আম", "কলা", "আপেল",
                        "কমলা", "ডিম", "মাছ", "গাছ", "ফুল",
                        "দরজা", "জানালা", "ব্যাগ", "ছাতা",
                        "জুতা", "শার্ট", "প্যান্ট", "টাকা",
                        "চাবি", "চিঠি", "ছবি", "গান", "কাজ",
                        "প্রশ্ন", "উত্তর", "সমস্যা", "বিষয়",
                        "কথা", "খবর", "ঘটনা", "জায়গা",
                        "রাস্তা", "দোকান", "স্কুল", "কলেজ",
                        "অফিস", "হাসপাতাল", "বাজার", "গ্রাম",
                        "শহর", "দেশ", "নদী", "পাহাড়", "বন",
                        "মাঠ", "পুকুর", "সাগর", "আকাশ",
                        "বাস", "ট্রেন", "রিকশা", "নৌকা",
                        "সাইকেল", "বিমান", "লঞ্চ", "টিভি",
                        "ফ্রিজ", "কাপ", "বোতল", "গ্লাস",
                        "প্লেট", "বাটি", "বিছানা", "সোফা")}:
                _r23(_t23, _CLS23[_nw23], "grammar")
            # সব/প্রত্যেক/প্রতিটি + plural রা -> singular
            if _nw23 in {_norm_bn(x) for x in (
                    "সব", "প্রত্যেক", "প্রতিটি", "প্রতিটা")} \
                    and _n23 is not None \
                    and _nw2_23.endswith(_norm_bn("রা")) \
                    and len(_nw2_23) > 3:
                _r23(_n23, _nw2_23[:-len(_norm_bn("রা"))],
                     "grammar")
            # নিজের + time/verb -> নিজে; নিজে + noun -> নিজের
            if _nw23 == _norm_bn("নিজের") and _nw2_23 in {
                    _norm_bn(x) for x in (
                        "কাল", "আজ", "এখন", "আগামীকাল",
                        "গতকাল", "সকালে", "বিকালে", "রাতে",
                        "যাব", "যাবে", "আসব", "করব", "খাব",
                        "যাচ্ছি", "আসছি", "করছি")}:
                _r23(_t23, _norm_bn("নিজে"), "grammar")
            if _nw23 == _norm_bn("নিজে") and _nw2_23 in {
                    _norm_bn(x) for x in (
                        "বই", "বাড়ি", "কাজ", "নাম", "ঘর",
                        "গাড়ি", "মোবাইল", "কলম", "খাতা",
                        "জামা", "কাপড়", "টাকা", "হাতে",
                        "চোখে", "কানে", "মনে", "ভাই", "বোন",
                        "মা", "বাবা", "ছেলে", "মেয়ে",
                        "বন্ধু", "পরিবার", "দেশ", "গ্রাম",
                        "শহর", "স্কুল", "অফিস")}:
                _r23(_t23, _norm_bn("নিজের"), "grammar")
            # না + future verb -> verb + না (আমি না যাব);
            # conjunctive না খেয়ে / না গিয়ে never flags.
            if _nw23 == _norm_bn("না") and _n23 is not None \
                    and _nw2_23 in BN_FUTURE_VERBS \
                    and _p23 is not None:
                _r23span(_s23, _n23[2],
                         _n23[0] + " " + _w23,
                         "grammar", lang="bn")
            # bare time word after subject -> locative
            # (আমি সকাল যাব -> সকালে); সকাল বেলা/থেকে/হয়েছে
            # and sentence-initial time never flag.
            _TIME23 = {"সকাল": "সকালে", "বিকাল": "বিকালে",
                       "দুপুর": "দুপুরে", "রাত": "রাতে",
                       "সন্ধ্যা": "সন্ধ্যায়", "ভোর": "ভোরে"}
            _TIME23 = {_norm_bn(k): _norm_bn(v)
                       for k, v in _TIME23.items()}
            if _nw23 in _TIME23 and _pw23 in _POSS23 \
                    and _nw2_23 not in {_norm_bn(x) for x in (
                        "বেলা", "থেকে", "পর্যন্ত", "হয়েছে",
                        "হলো", "কাটল", "জেগে", "জাগা",
                        "সকাল", "বিকাল", "রাত", "দুপুর")}:
                _r23(_t23, _TIME23[_nw23], "grammar")
            # subject + person name + transitive verb ->
            # nameকে (আমি রহিম দেখলাম). Common-name list is
            # bulk data; common nouns never flag.
            _NAMES23 = {_norm_bn(x) for x in (
                "রহিম", "করিম", "সাকিব", "তামিম", "মুশফিক",
                "মাহমুদ", "আরিফ", "হাসান", "হোসেন", "আলী",
                "আহমেদ", "মোহাম্মদ", "মুহাম্মদ", "ইসলাম",
                "রহমান", "খান", "চৌধুরী", "সরকার", "মিয়া",
                "শেখ", "উদ্দিন", "আকতার", "আক্তার", "বেগম",
                "খাতুন", "ফাতেমা", "আয়েশা", "মারিয়াম",
                "সুমাইয়া", "তানিয়া", "রুমা", "শিলা", "মিতা",
                "রিতা", "সবিতা", "অনিতা", "সুনীতা",
                "রবি", "সুমন", "রাজু", "বাবু", "টিপু",
                "শিপু", "দীপু", "নিপু", "রিপন", "লিটন",
                "মিলন", "কিরণ", "অরুণ", "বরুণ", "তরুণ",
                "কমল", "বিমল", "শ্যামল", "নির্মল", "পরিমল",
                "আনিস", "মনির", "নাসির", "জসিম", "কাসেম",
                "হাবিব", "রফিক", "শফিক", "তৌফিক", "আসিফ",
                "নাঈম", "ফাহিম", "সায়েম", "রায়হান", "ইমরান",
                "সালমান", "আরমান", "শাহরিয়ার", "তানভীর",
                "মেহেদী",
                "মিম", "রিমি", "সিমি", "লিমা", "রিমা",
                "শিমা", "হিমা", "নিমা", "পিয়া", "রিয়া",
                "দিয়া", "লিয়া", "টিয়া", "হিয়া")}
            if _nw23 in _NAMES23 and _pw23 in _POSS23 \
                    and _nw2_23 in {_norm_bn(x) for x in (
                        "দেখলাম", "দেখেছি", "দেখল", "দেখেছে",
                        "চেনো", "চিনি", "চেনে", "চিনলাম",
                        "ডাকলাম", "ডাকল", "ডেকেছি", "বললাম",
                        "বলল", "বলেছি", "দিলাম", "দিল",
                        "দিয়েছি", "পাঠালাম", "পাঠাল",
                        "খুঁজছি", "খুঁজছে", "খুঁজলাম",
                        "মারল", "মারলাম", "ধরল", "ধরলাম",
                        "নিলাম", "নিল", "আনলাম", "আনল")}:
                _r23(_t23, _nw23 + _norm_bn("কে"), "grammar")
            # পরতে (wear) in read slot: place/book + পরতে
            if _nw23 == _norm_bn("পরতে") and _pw23 in {
                    _norm_bn(x) for x in (
                        "বিদ্যালয়ে", "স্কুলে", "কলেজে",
                        "বিশ্ববিদ্যালয়ে", "বই", "বইটা",
                        "লাইব্রেরিতে", "ক্লাসে")}:
                _r23(_t23, _norm_bn("পড়তে"), "homophone")
            # সে/তারা + গাই -> গায় (আমি গান গাই stays)
            if _nw23 == _norm_bn("গাই") and any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "সে", "তারা", "তিনি")}
                    for t in tokens[max(0, _i23 - 4):_i23]
                    if t[3] == "bn") and not any(
                    _norm_bn(t[0]) in {_norm_bn(x) for x in (
                        "আমি", "আমরা", "তুমি")}
                    for t in tokens[max(0, _i23 - 4):_i23]
                    if t[3] == "bn"):
                _r23(_t23, _norm_bn("গায়"), "grammar")

    # --- Round 24: bn remaining frames + en tense/aspect ----
    # General slot mechanisms (warning, accept-only). Correct
    # member of each frame in its own slot is never flagged:
    # guards sit beside each rule and the round-24 correct
    # set covers them.
    _POSS24 = {"আমি": "আমার", "তুমি": "তোমার", "সে": "তার",
               "তারা": "তাদের", "আমরা": "আমাদের",
               "আপনি": "আপনার", "তিনি": "তাঁর", "তুই": "তোর",
               "তোমরা": "তোমাদের", "আপনারা": "আপনাদের",
               "ও": "ওর", "এ": "এর", "ওরা": "ওদের",
               "এরা": "এদের"}
    _POSS24 = {_norm_bn(k): _norm_bn(v)
               for k, v in _POSS24.items()}
    _ACC24 = {"আমি": "আমাকে", "তুমি": "তোমাকে", "সে": "তাকে",
              "তারা": "তাদের", "আমরা": "আমাদেরকে",
              "আপনি": "আপনাকে", "তিনি": "তাঁকে",
              "তুই": "তোকে", "তোমরা": "তোমাদেরকে",
              "আপনারা": "আপনাদেরকে", "ও": "ওকে", "এ": "একে",
              "ওরা": "ওদের", "এরা": "এদের"}
    _ACC24 = {_norm_bn(k): _norm_bn(v)
              for k, v in _ACC24.items()}
    _VERB_FORMS24 = set()
    for _q24 in _BN_VERB_QUADS:
        _VERB_FORMS24.update(_norm_bn(x) for x in _q24)
    for _t24 in _BN_FUTURE_TRIPLES:
        _VERB_FORMS24.update(_norm_bn(x) for x in _t24)
    _VERB_FORMS24 |= {_norm_bn(x) for x in (
        "হবে", "হতো", "ছিল", "ছিলাম", "ছিলেন", "আছে",
        "আছি", "আছো", "আছেন", "নেই", "গেছে", "গিয়েছে",
        "এসেছে", "খেয়েছে", "করেছে", "পড়েছে", "দিয়েছে",
        "নিয়েছে", "বলেছে", "দেখেছে", "শুনেছে", "লিখেছে",
        "খেলেছে", "থেকেছে", "বসেছে", "উঠেছে", "কিনেছে",
        "হয়েছে", "গেলাম", "গেলে", "গেল", "গেলেন",
        "আসলাম", "এলে", "এল", "এলেন", "করলাম", "করলে",
        "করল", "করলেন", "খেলাম", "খেলে", "খেল", "খেলেন",
        "পড়লাম", "পড়লে", "পড়ল", "পড়লেন", "দিলাম",
        "দিলে", "দিল", "দিলেন", "নিলাম", "নিলে", "নিল",
        "নিলেন", "বললাম", "বললে", "বলল", "বললেন",
        "দেখলাম", "দেখলে", "দেখল", "দেখলেন", "শুনলাম",
        "শুনলে", "শুনল", "শুনলেন", "লিখলাম", "লিখলে",
        "লিখল", "লিখলেন", "খেললাম", "খেললে", "খেলল",
        "খেললেন", "বসলাম", "বসলে", "বসল", "বসলেন",
        "উঠলাম", "উঠলে", "উঠল", "উঠলেন", "কিনলাম",
        "কিনলে", "কিনল", "কিনলেন", "হলাম", "হলে", "হলো",
        "হলেন", "যাচ্ছি", "যাচ্ছ", "যাচ্ছো", "যাচ্ছে",
        "যাচ্ছেন", "আসছি", "আসছ", "আসছে", "আসছেন",
        "করছি", "করছ", "করছে", "করছেন", "খাচ্ছি",
        "খাচ্ছ", "খাচ্ছে", "খাচ্ছেন", "পড়ছি", "পড়ছ",
        "পড়ছে", "পড়ছেন", "দেখছি", "দেখছ", "দেখছে",
        "দেখছেন", "শুনছি", "শুনছে", "শুনছেন", "লিখছি",
        "লিখছে", "লিখছেন", "খেলছি", "খেলছে", "খেলছেন",
        "থাকছি", "থাকছে", "থাকছেন", "বলছি", "বলছে",
        "বলছেন", "দিচ্ছি", "দিচ্ছে", "দিচ্ছেন", "নিচ্ছি",
        "নিচ্ছে", "নিচ্ছেন", "হচ্ছি", "হচ্ছে", "হচ্ছেন")}
    _INF24 = {_norm_bn(x) for x in (
        "যেতে", "আসতে", "খেতে", "করতে", "পড়তে", "লিখতে",
        "দেখতে", "শুনতে", "খেলতে", "থাকতে", "বলতে", "দিতে",
        "নিতে", "হতে", "বসতে", "উঠতে", "নামতে", "চলতে",
        "ফিরতে", "ভাবতে", "শিখতে", "বুঝতে", "কিনতে",
        "রাঁধতে", "হাঁটতে", "নাচতে", "গাইতে", "চাইতে",
        "পারতে", "জানতে", "মানতে", "ছাড়তে", "ধরতে",
        "রাখতে", "পরতে", "পাঠাতে", "শেখাতে", "দেখাতে",
        "বোঝাতে", "খাওয়াতে", "পড়াতে", "ঘুমাতে", "জাগতে",
        "থামতে", "হারাতে", "জিততে", "বাঁচতে", "ডাকতে",
        "হাসতে", "কাঁদতে", "মরতে", "খুঁজতে", "আনতে",
        "পেতে", "রইতে", "শুতে", "ধুতে", "বাঁধতে", "খুলতে",
        "মোছতে", "বুনতে", "চড়তে", "নামাতে", "তুলতে",
        "ভাঙতে", "গড়তে", "খাটতে", "লড়তে", "ফেলতে")}
    _VN24 = {_norm_bn(x) for x in (
        "যাওয়া", "আসা", "খাওয়া", "করা", "পড়া", "লেখা",
        "দেখা", "শোনা", "খেলা", "থাকা", "বলা", "দেওয়া",
        "নেওয়া", "হওয়া", "বসা", "ওঠা", "নামা", "চলা",
        "ফেরা", "ভাবা", "শেখা", "বোঝা", "কেনা", "রাঁধা",
        "হাঁটা", "নাচা", "গাওয়া", "চাওয়া", "জানা", "মানা",
        "ছাড়া", "ধরা", "রাখা", "পরা", "পাঠানো", "শেখানো",
        "দেখানো", "বোঝানো", "খাওয়ানো", "পড়ানো", "ঘুমানো",
        "জাগা", "থামা", "হারানো", "জেতা", "বাঁচা", "ডাকা",
        "হাসা", "কাঁদা", "মরা", "খোঁজা", "আনা", "পাওয়া",
        "শোওয়া", "ধোয়া", "বাঁধা", "খোলা", "মোছা", "বোনা",
        "চড়া", "নামানো", "তোলা", "ভাঙা", "গড়া", "খাটা",
        "লড়া", "ফেলা", "কমা", "বাড়া", "কাটা", "মারা")}

    def _gen24(noun):
        kin = {"মা": "মায়ের", "ভাই": "ভাইয়ের",
               "বোন": "বোনের", "মেয়ে": "মেয়ের",
               "ছেলে": "ছেলের", "বাবা": "বাবার"}
        kin = {_norm_bn(k): _norm_bn(v)
               for k, v in kin.items()}
        if noun in kin:
            return kin[noun]
        if noun.endswith(("া", "ি", "ী", "ু", "ূ", "ো")):
            return noun + "র"
        return noun + _norm_bn("ের")

    _bn_toks24 = [t for t in tokens if t[3] == "bn"]
    _bn_words24 = [_norm_bn(t[0]) for t in _bn_toks24]

    for _i24, _t24 in enumerate(tokens):
        _w24, _s24, _e24, _l24 = _t24
        _p24 = tokens[_i24 - 1] if _i24 else None
        _n24 = (tokens[_i24 + 1]
                if _i24 + 1 < len(tokens) else None)
        _n2_24 = (tokens[_i24 + 2]
                  if _i24 + 2 < len(tokens) else None)
        _n3_24 = (tokens[_i24 + 3]
                  if _i24 + 3 < len(tokens) else None)
        if _l24 == "bn":
            _nw24 = _norm_bn(_w24)
            _pw24 = _norm_bn(_p24[0]) if _p24 else ""
            _nw2_24 = _norm_bn(_n24[0]) if _n24 else ""
            _nw3_24 = _norm_bn(_n2_24[0]) if _n2_24 else ""
            _nw4_24 = _norm_bn(_n3_24[0]) if _n3_24 else ""
            _after24 = [_norm_bn(t[0])
                        for t in tokens[_i24 + 1:_i24 + 6]
                        if t[3] == "bn"]

            # experiencer genitive: আমি ভালো লাগে -> আমার;
            # সে ঘুম পাচ্ছে -> তার; তিনি মাথা ব্যথা করছে
            # -> তাঁর. আমি ভয় পাই / সে ভয় পায় stay clean
            # (পাই/পায় not in the pattern).
            if _nw24 in _POSS24:
                _exp24 = False
                _feel24 = {_norm_bn(x) for x in (
                    "ভালো", "খারাপ", "মন্দ", "গরম", "ঠান্ডা",
                    "শীত", "ভয়", "ক্ষুধা", "খিদে", "তৃষ্ণা",
                    "লজ্জা", "রাগ", "দুঃখ", "কষ্ট", "আনন্দ",
                    "মজা", "বিরক্তি", "অস্বস্তি", "শান্তি",
                    "ঘুম", "ব্যথা", "জ্বর", "ক্লান্তি",
                    "দুর্বল", "অসুস্থ")}
                _lage24 = {_norm_bn(x) for x in (
                    "লাগে", "লাগছে", "লাগল", "লাগবে",
                    "লাগত", "পাচ্ছে", "পেয়েছে")}
                for _k24 in range(min(3, len(_after24))):
                    if _after24[_k24] in _feel24 and \
                            _k24 + 1 < len(_after24) and \
                            _after24[_k24 + 1] in _lage24:
                        _exp24 = True
                _body24 = {_norm_bn(x) for x in (
                    "মাথা", "পেট", "শরীর", "হাত", "পা",
                    "বুক", "গলা", "কান", "চোখ", "দাঁত",
                    "কোমর", "ঘাড়", "পিঠ")}
                if _nw2_24 in _body24 and _nw3_24 == \
                        _norm_bn("ব্যথা") and _nw4_24 in {
                        _norm_bn(x) for x in (
                            "করছে", "করে", "হচ্ছে", "হয়")}:
                    _exp24 = True
                if _exp24:
                    _r23(_t24, _POSS24[_nw24], "grammar")

            # obligation dative: আমি যেতে হবে -> আমাকে.
            # আমি যা করতে হবে তা করব stays clean (যা guard).
            if _nw24 in _ACC24 and _norm_bn("যা") \
                    not in _after24[:3]:
                for _k24 in range(min(3, len(_after24))):
                    if _after24[_k24] in _INF24 and \
                            _k24 + 1 < len(_after24) and \
                            _after24[_k24 + 1] == \
                            _norm_bn("হবে"):
                        _r23(_t24, _ACC24[_nw24], "grammar")
                        break

            # উচিত genitive: আমি যাওয়া উচিত -> আমার.
            if _nw24 in _POSS24 and (
                    ((_nw2_24 in _VN24 or _nw2_24 in _INF24)
                     and _nw3_24 == _norm_bn("উচিত"))
                    or (_nw2_24 in {_norm_bn(x) for x in (
                        "এখন", "বেশি", "সকালে", "কাল",
                        "আজ", "প্রতিদিন", "আরো", "কম",
                        "বিকালে", "রাতে", "দুপুরে", "ভোরে",
                        "তাড়াতাড়ি", "ধীরে", "ভালো")}
                        and (_nw3_24 in _VN24
                             or _nw3_24 in _INF24)
                        and _nw4_24 == _norm_bn("উচিত"))):
                _r23(_t24, _POSS24[_nw24], "grammar")

            # possessive existential: আমি একটি বই আছে ->
            # আমার; তুমি সময় আছে কি -> তোমার. Locative
            # noun (আমি বাড়িতে আছি) never matches.
            if _nw24 in _POSS24 and _i24 <= 1:
                _cls24 = {_norm_bn(x) for x in (
                    "একটি", "একটা", "দুইটি", "দুটি", "দুটো",
                    "তিনটি", "চারটি", "পাঁচটি", "কয়েকটি",
                    "কয়েকটা", "অনেক", "কিছু", "একজন",
                    "দুজন", "দুইজন")}
                _j24 = 1 if _nw2_24 in _cls24 else 0
                if _j24 + 1 < len(_after24):
                    _noun24 = _after24[_j24]
                    _verb24 = _after24[_j24 + 1]
                    _exist_noun24 = _noun24 in {
                        _norm_bn(x) for x in (
                            "বই", "খাতা", "কলম", "গাড়ি",
                            "বাড়ি", "ঘর", "টাকা", "সময়",
                            "কাজ", "বিষয়", "উপায়", "ভয়",
                            "নাম", "পরিচয়", "ঠিকানা",
                            "বয়স", "পেশা", "বন্ধু", "ভাই",
                            "বোন", "মা", "বাবা", "ছেলে",
                            "মেয়ে", "পরিবার", "গ্রাম",
                            "শহর", "দেশ", "স্কুল", "অফিস",
                            "মোবাইল", "কম্পিউটার", "চাকরি",
                            "ব্যবসা", "দোকান", "জমি",
                            "সম্পত্তি", "অধিকার", "ক্ষমতা",
                            "সুযোগ", "সমস্যা", "প্রশ্ন",
                            "উত্তর", "খবর", "কথা", "গল্প",
                            "ছবি", "গান", "চিঠি", "কাগজ")}
                    if _verb24 in {_norm_bn(x) for x in (
                            "আছে", "নেই", "ছিল")} and (
                            _exist_noun24 or (
                            _noun24 not in _VERB_FORMS24 and \
                            _noun24 not in _POSS24 and \
                            not _noun24.endswith(tuple(
                                _norm_bn(x) for x in (
                                    "তে", "য়ে", "য়", "ে"))))) \
                            and _noun24 not in {
                                _norm_bn(x) for x in (
                                    "কেউ", "কিছু", "সবাই",
                                    "কী", "কোথায়", "কখন",
                                    # adjective predicate:
                                    # সে ভালো নেই / সে সুস্থ আছে
                                    "ভালো", "খারাপ", "সুস্থ",
                                    "অসুস্থ", "ব্যস্ত", "মুক্ত",
                                    "রাজি", "তৈরি", "হাজির",
                                    "উপস্থিত", "অনুপস্থিত",
                                    "খুশি", "দুঃখিত", "রাগী",
                                    "শান্ত", "সুন্দর", "বড়",
                                    "ছোট", "নতুন", "পুরনো",
                                    "ঠিক", "ভুল", "সত্য",
                                    "মিথ্যা", "সম্ভব",
                                    "অসম্ভব", "সহজ", "কঠিন",
                                    "গরম", "ঠান্ডা", "শীতল",
                                    "উষ্ণ", "পরিষ্কার",
                                    "নোংরা", "ভরা", "খালি",
                                    "খোলা", "বন্ধ", "জীবিত",
                                    "মৃত", "ঘুমন্ত", "জাগ্রত")}:
                        _r23(_t24, _POSS24[_nw24], "grammar")

            # pronoun + kinship/name/বাড়ি declarative:
            # আমি বাবা শিক্ষক -> আমার; আমি নাম রহিম ->
            # আমার. আমি বাড়ি যাই / আমি কাজ করি / সে নাম
            # বলল stay clean (agreeing verb follows).
            if _nw24 in _POSS24 and _nw2_24 in {
                    _norm_bn(x) for x in (
                        "বাবা", "মা", "ভাই", "বোন", "ছেলে",
                        "মেয়ে", "স্বামী", "স্ত্রী", "দাদা",
                        "দাদি", "নানা", "নানি", "চাচা",
                        "চাচি", "মামা", "মামি", "খালা",
                        "ফুফু", "বন্ধু", "নাম", "বাড়ি",
                        "বয়স", "ঠিকানা", "পরিচয়", "পেশা",
                        "কাজ", "গ্রাম", "শহর", "দেশ",
                        "স্কুল", "অফিস", "ঘর", "পরিবার")} \
                    and _nw3_24 not in _VERB_FORMS24 \
                    and _nw3_24 not in _INF24 \
                    and not _nw3_24.endswith(tuple(
                        _norm_bn(x) for x in (
                            "ছেন", "ছি", "ছে", "ছো",
                            "লাম", "লেন", "লে", "বেন",
                            "বে", "তাম", "তেন", "তে"))) \
                    and _nw3_24 not in {_norm_bn(x)
                                        for x in (
                                            "জানি", "জানো",
                                            "জানে", "জানেন",
                                            "করি", "করো",
                                            "করে", "করেন")} \
                    and _nw3_24 not in {_norm_bn(x)
                                        for x in (
                                            "থেকে", "দিয়ে",
                                            "কাছে", "জন্য",
                                            "সাথে", "সঙ্গে",
                                            "মতো", "দিকে",
                                            "উপরে", "নিচে",
                                            "ভিতরে", "বাইরে",
                                            "সামনে", "পেছনে",
                                            "মধ্যে", "আগে",
                                            "পরে", "পর্যন্ত",
                                            "প্রতি", "উপর")}:
                _r23(_t24, _POSS24[_nw24], "grammar")

            # honorific possessive + নিজের (coreference):
            # আপনি তোমার নিজের -> আপনার; সে তাঁর নিজের
            # -> তার. তিনি তার নিজের handled above.
            if _nw2_24 == _norm_bn("নিজের"):
                _sent24 = set(_bn_words24)
                if _nw24 == _norm_bn("তোমার") and \
                        _norm_bn("আপনি") in _sent24:
                    _r23(_t24, _norm_bn("আপনার"), "grammar")
                elif _nw24 == _norm_bn("তাঁর") and \
                        _sent24 & {_norm_bn(x) for x in (
                            "সে", "তারা", "ও", "এ")} and \
                        not _sent24 & {_norm_bn(x) for x in (
                            "তিনি", "তাঁরা")}:
                    _r23(_t24, _norm_bn("তার"), "grammar")
                elif _nw24 == _norm_bn("আপনার") and \
                        _norm_bn("তুমি") in _sent24 and \
                        _norm_bn("আপনি") not in _sent24:
                    _r23(_t24, _norm_bn("তোমার"), "grammar")

            # object pronoun nominative: আমি সে দেখলাম ->
            # তাকে; আমরা তারা চিনি -> তাদের. আমি সে কথা
            # জানি (সে = that) and তুমি আমি দুজনেই যাব
            # stay clean (next token is not a finite verb).
            if _nw24 in _ACC24 and _pw24 in _POSS24 and \
                    _pw24 != _nw24 and \
                    _nw2_24 in _VERB_FORMS24:
                _r23(_t24, _ACC24[_nw24], "grammar")

            # postposition case: pronoun + সঙ্গে/জন্য/মতো/
            # কাছে/সম্পর্কে... -> possessive. আমি সঙ্গে
            # যাব (elliptical, verb right after সঙ্গে at
            # sentence start) stays clean.
            _POST24 = {_norm_bn(x) for x in (
                "সঙ্গে", "সাথে", "জন্য", "মতো", "কাছে",
                "সম্পর্কে", "বিষয়ে", "পক্ষে", "বিপক্ষে",
                "দ্বারা", "কারণে", "ফলে", "মতে")}
            if _nw24 in _POSS24 and _nw2_24 in _POST24:
                _ellip24 = _i24 == 0 and _nw2_24 in {
                    _norm_bn(x) for x in ("সঙ্গে", "সাথে")} \
                    and _nw3_24 in _VERB_FORMS24
                # সঙ্গে সঙ্গে / সাথে সাথে = immediately.
                if _nw3_24 == _nw2_24:
                    _ellip24 = True
                # আমি কাছে যাব (go near) stays clean; only
                # existential কাছে (আমি কাছে বই আছে) flags.
                if _nw2_24 == _norm_bn("কাছে") and not any(
                        w in {_norm_bn(x) for x in (
                            "আছে", "নেই", "ছিল")}
                        for w in _after24):
                    _ellip24 = True
                if not _ellip24:
                    _r23(_t24, _POSS24[_nw24], "grammar")

            # name/person noun + দ্বারা/কর্তৃক -> genitive;
            # noun + কারণে -> genitive.
            _PERSON24 = {_norm_bn(x) for x in (
                "শিক্ষক", "ছাত্র", "ছাত্রী", "ডাক্তার",
                "লেখক", "কবি", "গায়ক", "খেলোয়াড়",
                "নেতা", "মন্ত্রী", "সরকার", "প্রতিষ্ঠান",
                "কোম্পানি", "বিশ্ববিদ্যালয়", "কর্তৃপক্ষ",
                "পুলিশ", "সৈনিক", "কৃষক", "শ্রমিক",
                "কর্মচারী", "অধ্যাপক", "বিচারক", "ইমাম",
                "পরিচালক", "অধ্যক্ষ", "চেয়ারম্যান",
                "রহিম", "করিম", "সাকিব", "তামিম", "আরিফ",
                "হাসান", "মাহমুদ", "রফিক", "শফিক", "আসিফ",
                "ইমরান", "সালমান", "ফাতেমা", "আয়েশা",
                "তানিয়া", "রুমা", "শিলা", "মিতা", "রিতা",
                "সুমন", "রাজু", "বাবু", "রিপন", "লিটন",
                "মিলন", "কিরণ", "কমল", "শ্যামল", "আনিস",
                "মনির", "নাসির", "জসিম", "হাবিব", "নাঈম",
                "ফাহিম", "মিম", "রিমি", "লিমা", "রিমা",
                "পিয়া", "রিয়া", "দিয়া", "টিয়া")}
            if _nw2_24 in {_norm_bn(x) for x in (
                    "দ্বারা", "কর্তৃক")} and \
                    _nw24 in _PERSON24:
                _r23(_t24, _gen24(_nw24), "grammar")
            _CAUSE24 = {_norm_bn(x) for x in (
                "বৃষ্টি", "অসুস্থতা", "দেরি", "অভাব",
                "সমস্যা", "ভুল", "অসতর্কতা", "অবহেলা",
                "দুর্ঘটনা", "জ্যাম", "ভিড়", "গরম", "ঠান্ডা",
                "বন্যা", "খরা", "ঝড়", "আগুন", "রোগ",
                "ব্যস্ততা", "ক্লান্তি", "দুর্বলতা", "শীত",
                "কুয়াশা", "ধোঁয়া", "শব্দ", "আলো", "অন্ধকার",
                "ভয়", "রাগ", "দুঃখ", "কষ্ট", "লজ্জা")}
            if _nw2_24 == _norm_bn("কারণে") and \
                    _nw24 in _CAUSE24:
                _r23(_t24, _gen24(_nw24), "grammar")

            # genitive + অনুযায়ী/হিসেবে -> bare noun:
            # নিয়মের অনুযায়ী -> নিয়ম; বন্ধুর হিসেবে ->
            # বন্ধু. Pronoun possessive left alone.
            if _nw2_24 in {_norm_bn(x) for x in (
                    "অনুযায়ী", "হিসেবে")}:
                _stem24 = None
                for _suf24 in ("ের", "র"):
                    _suf24 = _norm_bn(_suf24)
                    if _nw24.endswith(_suf24) and \
                            len(_nw24) > len(_suf24) + 1:
                        _stem24 = _nw24[:-len(_suf24)]
                        break
                _BARE24 = {_norm_bn(x) for x in (
                    "নিয়ম", "আইন", "নির্দেশ", "বন্ধু",
                    "শিক্ষক", "ছাত্র", "ছাত্রী", "ডাক্তার",
                    "নেতা", "সদস্য", "কর্মী", "লেখক", "কবি",
                    "গায়ক", "খেলোয়াড়", "অতিথি", "রোগী",
                    "যাত্রী", "কৃষক", "শ্রমিক", "নারী",
                    "পুরুষ", "মানুষ", "লোক", "ছেলে",
                    "মেয়ে", "ভাই", "বোন", "মা", "বাবা",
                    "সরকার", "প্রতিষ্ঠান", "কথা", "মত",
                    "পরামর্শ", "আদেশ", "হুকুম", "বিধি",
                    "নীতি", "রীতি", "প্রথা", "সূত্র")}
                if _stem24 in _BARE24:
                    _r23(_t24, _stem24, "grammar")

            # duration: number + unit + থেকে -> ধরে.
            _NUM24 = {_norm_bn(x) for x in (
                "এক", "দুই", "তিন", "চার", "পাঁচ", "ছয়",
                "সাত", "আট", "নয়", "দশ", "এগারো", "বারো",
                "পনেরো", "বিশ", "ত্রিশ", "অনেক", "কয়েক")}
            _UNIT24 = {_norm_bn(x) for x in (
                "ঘণ্টা", "দিন", "বছর", "মাস", "সপ্তাহ",
                "মিনিট", "সেকেন্ড", "রাত")}
            if _nw24 == _norm_bn("থেকে") and \
                    _pw24 in _UNIT24 and _i24 >= 2 and \
                    _norm_bn(tokens[_i24 - 2][0]) in _NUM24:
                _r23(_t24, _norm_bn("ধরে"), "grammar")

            # finite future + পারা/চাওয়া -> infinitive:
            # আমি যাব পারি না -> যেতে; সে পড়বে চায় ->
            # পড়তে.
            _FUTINF24 = {
                "যাব": "যেতে", "যাবে": "যেতে",
                "যাবেন": "যেতে", "আসব": "আসতে",
                "আসবে": "আসতে", "আসবেন": "আসতে",
                "খাব": "খেতে", "খাবে": "খেতে",
                "খাবেন": "খেতে", "করব": "করতে",
                "করবে": "করতে", "করবেন": "করতে",
                "পড়ব": "পড়তে", "পড়বে": "পড়তে",
                "পড়বেন": "পড়তে", "লিখব": "লিখতে",
                "লিখবে": "লিখতে", "দেখব": "দেখতে",
                "দেখবে": "দেখতে", "শুনব": "শুনতে",
                "শুনবে": "শুনতে", "খেলব": "খেলতে",
                "খেলবে": "খেলতে", "থাকব": "থাকতে",
                "থাকবে": "থাকতে", "বলব": "বলতে",
                "বলবে": "বলতে", "দেব": "দিতে",
                "দেবে": "দিতে", "নেব": "নিতে",
                "নেবে": "নিতে", "হব": "হতে", "হবে": "হতে",
                "বসব": "বসতে", "উঠব": "উঠতে",
                "নামব": "নামতে", "চলব": "চলতে",
                "ফিরব": "ফিরতে", "ভাবব": "ভাবতে",
                "শিখব": "শিখতে", "বুঝব": "বুঝতে",
                "কিনব": "কিনতে", "রাঁধব": "রাঁধতে",
                "হাঁটব": "হাঁটতে", "নাচব": "নাচতে",
                "গাইব": "গাইতে", "জানব": "জানতে",
                "মানব": "মানতে", "ছাড়ব": "ছাড়তে",
                "ধরব": "ধরতে", "রাখব": "রাখতে",
                "পরব": "পরতে", "পাঠাব": "পাঠাতে",
                "শেখাব": "শেখাতে", "দেখাব": "দেখাতে",
                "ঘুমাব": "ঘুমাতে", "জাগব": "জাগতে",
                "থামব": "থামতে", "হারাব": "হারাতে",
                "জিতব": "জিততে", "বাঁচব": "বাঁচতে",
                "ডাকব": "ডাকতে", "হাসব": "হাসতে",
                "কাঁদব": "কাঁদতে", "খুঁজব": "খুঁজতে",
                "আনব": "আনতে", "পাব": "পেতে",
                "শোব": "শুতে", "ধোব": "ধুতে"}
            _FUTINF24 = {_norm_bn(k): _norm_bn(v)
                         for k, v in _FUTINF24.items()}
            if _nw24 in _FUTINF24 and _nw2_24 in {
                    _norm_bn(x) for x in (
                        "পারি", "পারো", "পারে", "পারেন",
                        "পারব", "পারবে", "পারবেন", "পারলাম",
                        "পারলে", "পারল", "পারলেন", "চাই",
                        "চাও", "চায়", "চান", "চাইলাম",
                        "চাইলে", "চাইল", "চাইলেন",
                        "চেয়েছি", "চেয়েছে", "চেয়েছেন")}:
                _r23(_t24, _FUTINF24[_nw24], "grammar")

            # pronoun + রা wrong joined forms.
            _PRONRA24 = {"তিনিরা": "তাঁরা",
                         "আপনিরা": "আপনারা",
                         "তুমিরা": "তোমরা", "আমিরা": "আমরা",
                         "ওরারা": "ওরা", "এরারা": "এরা",
                         "তুইরা": "তোরা"}
            _PRONRA24 = {_norm_bn(k): _norm_bn(v)
                         for k, v in _PRONRA24.items()}
            if _nw24 in _PRONRA24:
                _r23(_t24, _PRONRA24[_nw24], "grammar")

            # classifier + plural redundancy: তিনটি
            # ছেলেরা -> ছেলে; দুইটি বইগুলো -> বই.
            _CLSPL24 = {_norm_bn(x) for x in (
                "একটি", "একটা", "দুইটি", "দুটি", "দুটো",
                "তিনটি", "চারটি", "পাঁচটি", "ছয়টি",
                "সাতটি", "আটটি", "নয়টি", "দশটি",
                "একজন", "দুজন", "দুইজন", "তিনজন",
                "চারজন", "পাঁচজন", "ছয়জন", "সাতজন",
                "আটজন", "নয়জন", "দশজন", "কয়েকটি",
                "কয়েকজন", "কয়েকটা")}
            if _pw24 in _CLSPL24:
                _stem24 = None
                for _suf24 in ("গুলো", "গুলি", "রা"):
                    _suf24 = _norm_bn(_suf24)
                    if _nw24.endswith(_suf24) and \
                            len(_nw24) > len(_suf24) + 1:
                        _cand24 = _nw24[:-len(_suf24)]
                        if bn_checker is not None and \
                                bn_checker.known(_cand24):
                            _stem24 = _cand24
                        elif _suf24 == _norm_bn("রা") and \
                                _nw24.endswith(
                                    _norm_bn("েরা")):
                            _cand24 = _nw24[:-len(
                                _norm_bn("েরা"))]
                            if bn_checker is not None and \
                                    bn_checker.known(
                                        _cand24):
                                _stem24 = _cand24
                        break
                if _stem24:
                    _r23(_t24, _stem24, "grammar")

            # conditional: যদি + habitual past ... future
            # -> habitual past (আমি যাব -> যেতাম; হবে ->
            # হতো). Only আমি-forms + হবে (unambiguous).
            _HAB24 = {_norm_bn(x) for x in (
                "আসত", "আসতাম", "আসতে", "হতো", "হতাম",
                "পড়ত", "পড়তাম", "করত", "করতাম", "যেত",
                "যেতাম", "খেত", "খেতাম", "দিত", "দিতাম",
                "নিত", "নিতাম", "বলত", "বলতাম", "দেখত",
                "দেখতাম", "শুনত", "শুনতাম", "লিখত",
                "লিখতাম", "খেলত", "খেলতাম", "থাকত",
                "থাকতাম", "বসত", "বসতাম", "উঠত",
                "উঠতাম", "চলত", "চলতাম", "ভাবত",
                "ভাবতাম", "শিখত", "শিখতাম", "বুঝত",
                "বুঝতাম", "কিনত", "কিনতাম", "হাঁটত",
                "হাঁটতাম", "নাচত", "নাচতাম", "গাইত",
                "গাইতাম", "জানত", "জানতাম", "মানত",
                "মানতাম", "ছাড়ত", "ছাড়তাম", "ধরত",
                "ধরতাম", "রাখত", "রাখতাম", "পরত",
                "পরতাম", "পাঠাত", "পাঠাতাম", "শেখাত",
                "শেখাতাম", "ঘুমাত", "ঘুমাতাম", "জাগত",
                "জাগতাম", "থামত", "থামতাম", "হারাত",
                "হারাতাম", "জিতত", "জিততাম", "বাঁচত",
                "বাঁচতাম", "ডাকত", "ডাকতাম", "হাসত",
                "হাসতাম", "কাঁদত", "কাঁদতাম")}
            _FUTHAB24 = {
                "যাব": "যেতাম", "আসব": "আসতাম",
                "খাব": "খেতাম", "করব": "করতাম",
                "পড়ব": "পড়তাম", "লিখব": "লিখতাম",
                "দেখব": "দেখতাম", "শুনব": "শুনতাম",
                "খেলব": "খেলতাম", "থাকব": "থাকতাম",
                "বলব": "বলতাম", "দেব": "দিতাম",
                "নেব": "নিতাম", "হব": "হতাম",
                "হবে": "হতো", "বসব": "বসতাম",
                "উঠব": "উঠতাম", "নামব": "নামতাম",
                "চলব": "চলতাম", "ফিরব": "ফিরতাম",
                "ভাবব": "ভাবতাম", "শিখব": "শিখতাম",
                "বুঝব": "বুঝতাম", "কিনব": "কিনতাম",
                "রাঁধব": "রাঁধতাম", "হাঁটব": "হাঁটতাম",
                "নাচব": "নাচতাম", "গাইব": "গাইতাম",
                "জানব": "জানতাম", "মানব": "মানতাম",
                "ছাড়ব": "ছাড়তাম", "ধরব": "ধরতাম",
                "রাখব": "রাখতাম", "পরব": "পরতাম",
                "পাঠাব": "পাঠাতাম", "শেখাব": "শেখাতাম",
                "ঘুমাব": "ঘুমাতাম", "জাগব": "জাগতাম",
                "থামব": "থামতাম", "হারাব": "হারাতাম",
                "জিতব": "জিততাম", "বাঁচব": "বাঁচতাম",
                "ডাকব": "ডাকতাম", "হাসব": "হাসতাম",
                "কাঁদব": "কাঁদতাম"}
            _FUTHAB24 = {_norm_bn(k): _norm_bn(v)
                         for k, v in _FUTHAB24.items()}
            if _nw24 in _FUTHAB24 and \
                    _norm_bn("যদি") in _bn_words24 and \
                    any(w in _HAB24 for w in _bn_words24):
                _r23(_t24, _FUTHAB24[_nw24], "grammar")

            # aspect: এইমাত্র + future -> perfect;
            # প্রতিদিন/রোজ + past/perfect -> present
            # (past-habit narrative ছিল/হতো guards).
            _JUST24 = {
                "আসবে": "এসেছে", "আসব": "এসেছি",
                "আসবেন": "এসেছেন", "খাব": "খেয়েছি",
                "খাবে": "খেয়েছে", "খাবেন": "খেয়েছেন",
                "যাব": "গিয়েছি", "যাবে": "গিয়েছে",
                "যাবেন": "গিয়েছেন", "করব": "করেছি",
                "করবে": "করেছে", "পড়ব": "পড়েছি",
                "পড়বে": "পড়েছে", "দেব": "দিয়েছি",
                "দেবে": "দিয়েছে", "নেব": "নিয়েছি",
                "নেবে": "নিয়েছে", "বলব": "বলেছি",
                "বলবে": "বলেছে", "দেখব": "দেখেছি",
                "দেখবে": "দেখেছে", "শুনব": "শুনেছি",
                "লিখব": "লিখেছি", "লিখবে": "লিখেছে",
                "খেলব": "খেলেছি", "থাকব": "থেকেছি",
                "বসব": "বসেছি", "উঠব": "উঠেছি",
                "কিনব": "কিনেছি", "হবে": "হয়েছে",
                "হব": "হয়েছি", "ঘুমাব": "ঘুমিয়েছি",
                "ডাকব": "ডেকেছি", "হাসব": "হেসেছি",
                "কাঁদব": "কেঁদেছি", "নাচব": "নেচেছি",
                "ভাবব": "ভেবেছি", "শিখব": "শিখেছি",
                "বুঝব": "বুঝেছি", "জানব": "জেনেছি",
                "মানব": "মেনেছি", "ছাড়ব": "ছেড়েছি",
                "ধরব": "ধরেছি", "রাখব": "রেখেছি",
                "পাঠাব": "পাঠিয়েছি"}
            _JUST24 = {_norm_bn(k): _norm_bn(v)
                       for k, v in _JUST24.items()}
            if _nw24 in _JUST24 and _norm_bn("এইমাত্র") \
                    in _bn_words24:
                _r23(_t24, _JUST24[_nw24], "grammar")
            _HABIT24 = {
                "গেছে": "যায়", "গিয়েছে": "যায়",
                "গেলাম": "যাই", "গেল": "যায়",
                "গেলেন": "যান", "এসেছে": "আসে",
                "আসলাম": "আসি", "আসল": "আসে",
                "পড়েছে": "পড়ে", "পড়লাম": "পড়ি",
                "পড়ল": "পড়ে", "খেয়েছে": "খায়",
                "খেলাম": "খাই", "খেল": "খায়",
                "করেছে": "করে", "করলাম": "করি",
                "করল": "করে", "দেখেছে": "দেখে",
                "দেখলাম": "দেখি", "লিখেছে": "লেখে",
                "লিখলাম": "লিখি", "খেলেছে": "খেলে",
                "খেললাম": "খেলি", "বলেছে": "বলে",
                "বললাম": "বলি", "শুনেছে": "শোনে",
                "শুনলাম": "শুনি", "দিয়েছে": "দেয়",
                "দিলাম": "দিই", "নিয়েছে": "নেয়",
                "নিলাম": "নিই", "হয়েছে": "হয়",
                "বসেছে": "বসে", "বসলাম": "বসি",
                "উঠেছে": "ওঠে", "উঠলাম": "উঠি",
                "কিনেছে": "কেনে", "কিনলাম": "কিনি",
                "থেকেছে": "থাকে", "ঘুমিয়েছে": "ঘুমায়",
                "ডেকেছে": "ডাকে", "হেসেছে": "হাসে",
                "কেঁদেছে": "কাঁদে", "নেচেছে": "নাচে",
                "ভেবেছে": "ভাবে", "শিখেছে": "শেখে",
                "বুঝেছে": "বোঝে", "জেনেছে": "জানে",
                "মেনেছে": "মানে", "ছেড়েছে": "ছাড়ে",
                "ধরেছে": "ধরে", "রেখেছে": "রাখে",
                "পাঠিয়েছে": "পাঠায়", "গিয়েছি": "যাই",
                "এসেছি": "আসি", "পড়েছি": "পড়ি",
                "খেয়েছি": "খাই", "করেছি": "করি",
                "দেখেছি": "দেখি", "লিখেছি": "লিখি",
                "খেলেছি": "খেলি", "বলেছি": "বলি",
                "শুনেছি": "শুনি", "দিয়েছি": "দিই",
                "নিয়েছি": "নিই", "হয়েছি": "হই",
                "বসেছি": "বসি", "উঠেছি": "উঠি",
                "কিনেছি": "কিনি"}
            _HABIT24 = {_norm_bn(k): _norm_bn(v)
                        for k, v in _HABIT24.items()}
            if _nw24 in _HABIT24 and any(
                    w in {_norm_bn(x) for x in (
                        "প্রতিদিন", "রোজ", "প্রতিরাতে",
                        "প্রতিসকালে", "প্রতিবছর", "প্রতিমাসে",
                        "প্রতিসপ্তাহে")}
                    for w in _bn_words24) and not any(
                    w in {_norm_bn(x) for x in (
                        "ছিল", "ছিলাম", "ছিলেন", "হতো",
                        "করতাম", "যেতাম", "খেতাম")}
                    for w in _bn_words24):
                _r23(_t24, _HABIT24[_nw24], "grammar")

            # comparative চেয়ে: সবার থেকে লম্বা -> চেয়ে;
            # রহিম করিম থেকে বড় -> করিমের চেয়ে.
            _COMP24 = {_norm_bn(x) for x in (
                "বড়", "ছোট", "ভালো", "খারাপ", "বেশি",
                "কম", "লম্বা", "খাটো", "ধনী", "গরিব",
                "শক্তিশালী", "দুর্বল", "সুন্দর", "বুদ্ধিমান",
                "মোটা", "চিকন", "ভারী", "হালকা", "দ্রুত",
                "ধীর", "কঠিন", "সহজ", "উঁচু", "নিচু",
                "গভীর", "অগভীর", "চওড়া", "সরু", "মিষ্টি",
                "ঝাল", "টক", "তিতা", "নোনা", "গরম",
                "ঠান্ডা", "শক্ত", "নরম", "পুরনো", "নতুন")}
            if _nw2_24 == _norm_bn("থেকে") and \
                    _nw3_24 in _COMP24:
                if _nw24 in {_norm_bn(x) for x in (
                        "সবার", "সকলের", "সবকিছুর",
                        "সবারই")} or _nw24.endswith(
                        _norm_bn("ের")):
                    _r23(_n24, _norm_bn("চেয়ে"), "grammar")
                elif _nw24 in _PERSON24:
                    _r23span(_s24, _n24[2],
                             _gen24(_nw24) + " "
                             + _norm_bn("চেয়ে"),
                             "grammar", lang="bn")

            # না + infinitive + চাওয়া/পারা -> infinitive
            # + চাই না (আমি না যেতে চাই).
            if _nw24 == _norm_bn("না") and \
                    _nw2_24 in _INF24 and _nw3_24 in {
                        _norm_bn(x) for x in (
                            "চাই", "চাও", "চায়", "চান",
                            "পারি", "পারো", "পারে", "পারেন",
                            "পারব", "পারবে", "পারবেন")} \
                    and _n2_24 is not None:
                _r23span(_s24, _n2_24[2],
                         _n24[0] + " " + _n2_24[0]
                         + " " + _w24,
                         "grammar", lang="bn")

        if _l24 == "en":
            _low24 = _w24.lower()
            _pl24 = _p24[0].lower() if _p24 else ""
            _nl24 = _n24[0].lower() if _n24 else ""
            _n2l24 = _n2_24[0].lower() if _n2_24 else ""
            _n3l24 = _n3_24[0].lower() if _n3_24 else ""
            _lows24 = [t[0].lower() for t in tokens]
            _VERBS24 = _R23_VERBS | set(EN_VERBS) | {
                "reach", "rain", "snow", "arrive", "live",
                "stay", "wait", "work", "study", "teach",
                "learn", "speak", "read", "write", "play",
                "go", "come", "see", "make", "take", "give",
                "bring", "buy", "sell", "send", "meet",
                "visit", "travel", "leave", "return",
                "start", "stop", "try", "want", "need",
                "like", "love", "hate", "prefer", "remember",
                "forget", "begin", "continue", "seem",
                "appear", "happen", "belong", "depend",
                "exist", "matter", "contain", "consist",
                "own", "possess", "understand", "believe",
                "know", "think", "mean", "show", "call",
                "ask", "answer", "explain", "describe",
                "discuss", "mention", "report", "announce",
                "declare", "admit", "deny", "suggest",
                "recommend", "advise", "warn", "remind",
                "invite", "allow", "permit", "forbid",
                "prevent", "force", "encourage", "persuade",
                "order", "command", "request", "beg",
                "urge", "instruct", "direct", "lead",
                "guide", "agree", "disagree", "hope",
                "wish", "decide", "plan", "promise",
                "refuse", "manage", "afford", "choose",
                "expect", "offer", "prepare", "pretend",
                "finish", "enjoy", "avoid", "mind",
                "practice", "practise", "consider",
                "imagine", "risk", "miss", "keep", "cross",
                "laugh", "cry", "smile", "listen", "look",
                "watch", "hear", "feel", "notice", "help",
                "thank", "open", "close", "wash", "eat",
                "tell", "say", "fly", "swim", "sing",
                "drink", "drive", "ride", "break", "grow",
                "throw", "wear", "tear", "steal", "wake",
                "freeze", "hide", "bite", "shake", "draw",
                "become", "build", "spend", "lend", "bend",
                "fight", "seek", "shine", "shoot", "stick",
                "strike", "sweep", "weep", "deal", "hang",
                "slide", "hold", "sit", "stand", "lose",
                "win", "sleep", "catch", "run", "get",
                "find", "pay", "have", "do", "be", "repair",
                "paint", "clean", "fix", "check", "print",
                "copy", "cut", "put", "set", "hit", "shut",
                "let", "cost", "hurt", "split", "spread",
                "cook", "dance", "walk", "talk", "speak",
                "jump", "climb", "fall", "rise", "die",
                "live", "born", "marry", "pass", "fail",
                "join", "enter", "reach", "arrive", "leave",
                "return", "follow", "answer", "question",
                "believe", "belong", "matter", "seem",
                "appear", "sound", "smell", "taste",
                "look", "feel", "become", "remain", "stay",
                "grow", "turn", "prove", "happen", "occur",
                "exist", "depend", "consist", "contain",
                "include", "involve", "require", "deserve",
                "lack", "fit", "suit", "match", "equal",
                "weigh", "measure", "cost", "last"}

            def _past24(base):
                if base in EN_PAST:
                    return EN_PAST[base]
                if base == "be":
                    return "was"
                if base.endswith("e"):
                    return base + "d"
                if base.endswith("y") and \
                        base[-2:-1] not in "aeiou":
                    return base[:-1] + "ied"
                if len(base) >= 3 and \
                        base[-1] not in "aeiouwxy" and \
                        base[-2] in "aeiou" and \
                        base[-3] not in "aeiou" and \
                        base not in ("open", "listen",
                                     "visit", "answer",
                                     "follow", "happen",
                                     "offer", "enter",
                                     "remember", "imagine",
                                     "prepare", "travel"):
                    return base + base[-1] + "ed"
                return base + "ed"

            def _sg24(base):
                if base in EN_VERBS:
                    return EN_VERBS[base]
                if base.endswith(("s", "x", "z", "ch", "sh")):
                    return base + "es"
                if base.endswith("y") and \
                        base[-2:-1] not in "aeiou":
                    return base[:-1] + "ies"
                return base + "s"

            _PART24 = {
                "seen": "saw", "gone": "went",
                "written": "wrote", "done": "did",
                "eaten": "ate", "taken": "took",
                "given": "gave", "spoken": "spoke",
                "broken": "broke", "chosen": "chose",
                "driven": "drove", "forgotten": "forgot",
                "known": "knew", "grown": "grew",
                "thrown": "threw", "flown": "flew",
                "drawn": "drew", "fallen": "fell",
                "hidden": "hid", "bitten": "bit",
                "ridden": "rode", "shaken": "shook",
                "stolen": "stole", "woken": "woke",
                "frozen": "froze", "beaten": "beat",
                "sung": "sang", "begun": "began",
                "drunk": "drank", "swum": "swam",
                "worn": "wore", "torn": "tore", "run": "ran",
                "come": "came", "become": "became",
                "been": "was", "born": "was born"}
            _BASEPART24 = {
                "repair": "repaired", "paint": "painted",
                "clean": "cleaned", "wash": "washed",
                "cut": "cut", "fix": "fixed",
                "check": "checked", "print": "printed",
                "copy": "copied", "build": "built",
                "make": "made", "do": "done",
                "write": "written", "read": "read",
                "take": "taken", "give": "given",
                "send": "sent", "bring": "brought",
                "buy": "bought", "sell": "sold",
                "teach": "taught", "catch": "caught",
                "leave": "left", "keep": "kept",
                "hold": "held", "pay": "paid",
                "say": "said", "tell": "told",
                "find": "found", "hear": "heard",
                "meet": "met", "sit": "sat",
                "stand": "stood", "win": "won",
                "lose": "lost", "spend": "spent",
                "lend": "lent", "bend": "bent",
                "break": "broken", "choose": "chosen",
                "drive": "driven", "eat": "eaten",
                "see": "seen", "go": "gone",
                "come": "come", "speak": "spoken",
                "know": "known", "grow": "grown",
                "throw": "thrown", "wear": "worn",
                "steal": "stolen", "wake": "woken",
                "freeze": "frozen", "hide": "hidden",
                "bite": "bitten", "shake": "shaken",
                "fly": "flown", "draw": "drawn",
                "sing": "sung", "swim": "swum",
                "drink": "drunk", "begin": "begun",
                "forget": "forgotten", "fall": "fallen",
                "ride": "ridden", "beat": "beaten",
                "tear": "torn", "become": "become",
                "run": "run", "get": "got", "have": "had",
                "be": "been", "put": "put", "set": "set",
                "hit": "hit", "shut": "shut", "let": "let",
                "cost": "cost", "hurt": "hurt"}
            _PASTTIME24 = ("yesterday" in _lows24
                           or "ago" in _lows24
                           or any(a == "last" and b in (
                               "night", "week", "month",
                               "year", "evening", "morning",
                               "monday", "tuesday",
                               "wednesday", "thursday",
                               "friday", "saturday",
                               "sunday")
                               for a, b in zip(
                                   _lows24, _lows24[1:])))
            _SINCE24 = "since" in _lows24[_i24 + 1:]

            # present perfect + past-time marker:
            # I have seen him yesterday -> saw.
            _marker24 = [k for k, w in enumerate(_lows24)
                         if w in ("yesterday", "ago")
                         or (w == "last" and k + 1 < len(
                             _lows24) and _lows24[k + 1]
                             in ("night", "week", "month",
                                 "year", "evening",
                                 "morning"))]
            _same_clause24 = any(
                not any(w in ("and", "but", "or")
                        for w in _lows24[min(k, _i24):
                                         max(k, _i24)])
                and "," not in text[
                    min(tokens[k][1], _s24):
                    max(tokens[k][1], _s24)]
                for k in _marker24)
            if _low24 in ("have", "has") and _n24 \
                    and _PASTTIME24 and _same_clause24 \
                    and "since" not in _lows24 and not (
                        _i24 and _lows24[_i24 - 1] in (
                            "could", "would", "should", "might",
                            "must")):
                _part24 = _nl24
                if _part24 in _PART24:
                    _r23span(_s24, _n24[2],
                             _PART24[_part24], "grammar")
                elif _part24.endswith("ed") and \
                        len(_part24) > 3:
                    _r23span(_s24, _n24[2], _part24,
                             "grammar")

            # be + -ing + since -> have/has been -ing.
            if _low24 in ("am", "is", "are") and _n24 \
                    and _nl24.endswith("ing") and _SINCE24 \
                    and _r23_base_of_ing(_nl24):
                _aux24 = "has" if _low24 == "is" else "have"
                _r23span(_s24, _n24[2],
                         _aux24 + " been " + _nl24,
                         "grammar")

            # present stative + since -> have/has + part.
            _STATIVE24 = {
                "know": "known", "knows": "known",
                "like": "liked", "likes": "liked",
                "love": "loved", "loves": "loved",
                "hate": "hated", "hates": "hated",
                "want": "wanted", "wants": "wanted",
                "need": "needed", "needs": "needed",
                "believe": "believed",
                "believes": "believed",
                "understand": "understood",
                "understands": "understood",
                "remember": "remembered",
                "remembers": "remembered",
                "own": "owned", "owns": "owned",
                "belong": "belonged", "belongs": "belonged"}
            if _low24 in _STATIVE24 and _SINCE24 and \
                    "since" in _lows24[_i24 + 1:_i24 + 5]:
                _aux24 = "has" if _low24.endswith("s") \
                    else "have"
                _r23(_t24, _aux24 + " " + _STATIVE24[_low24],
                     "grammar")
            # has/have + noun + since -> has had.
            if _low24 in ("has", "have") and _SINCE24 \
                    and _nl24 in ("a", "an", "the", "my",
                                  "his", "her", "their",
                                  "our", "your", "this",
                                  "that"):
                _r23(_t24, _low24 + " had", "grammar")
            # be + noun/adj + since + time point ->
            # have/has been. I am happy since you came
            # (because-clause) stays clean.
            if _low24 in ("am", "is", "are") and _SINCE24 \
                    and not _nl24.endswith("ing"):
                _si24 = _lows24.index(
                    "since", _i24 + 1) \
                    if "since" in _lows24[_i24 + 1:] \
                    else -1
                _after_since24 = ""
                if _si24 >= 0:
                    _stok24 = tokens[_si24]
                    _after_since24 = text[
                        _stok24[2]:_stok24[2] + 30]
                _timepoint24 = bool(
                    _si24 >= 0 and (
                        (_si24 + 1 < len(_lows24) and
                         _lows24[_si24 + 1] in (
                             "morning", "noon", "evening",
                             "night", "childhood", "school",
                             "monday", "tuesday",
                             "wednesday", "thursday",
                             "friday", "saturday", "sunday",
                             "january", "february", "march",
                             "april", "may", "june", "july",
                             "august", "september",
                             "october", "november",
                             "december", "yesterday",
                             "then", "birth", "last"))
                        or any(ch.isdigit() for ch in
                               _after_since24[:8])))
                if _timepoint24:
                    _aux24 = "has" if _low24 == "is" \
                        else "have"
                    _r23(_t24, _aux24 + " been", "grammar")

            # if/when/as soon as + subject + will + base
            # -> present. Whether-reading (know if...)
            # and questions stay clean.
            if _low24 == "will" and _n24 and \
                    _nl24 in _VERBS24 and "?" not in text:
                _subj24 = _pl24
                _conj24 = ""
                if _i24 >= 2:
                    _conj24 = tokens[_i24 - 2][0].lower()
                _conj2_24 = ""
                if _i24 >= 3:
                    _conj2_24 = " ".join(
                        t[0].lower()
                        for t in tokens[_i24 - 3:_i24 - 1])
                _whether24 = any(
                    w in ("know", "knows", "knew", "wonder",
                          "wonders", "wondered", "ask",
                          "asks", "asked", "sure", "see",
                          "tell", "tells", "told",
                          "remember", "forget", "check",
                          "decide", "understand")
                    for w in _lows24[max(0, _i24 - 5):
                                     _i24])
                if (_conj24 in ("if", "when", "unless",
                                "after", "before", "until")
                        or _conj2_24 == "soon as") and \
                        _subj24 in ("i", "you", "we",
                                    "they", "he", "she",
                                    "it") and not _whether24:
                    _verb24 = _sg24(_nl24) if _subj24 in (
                        "he", "she", "it") else _nl24
                    _r23span(_s24, _n24[2], _verb24,
                             "grammar")

            # if + subject + would + base -> past.
            # Polite you / would like stay clean.
            if _low24 == "would" and _n24 and \
                    _nl24 in _VERBS24 and \
                    _nl24 not in ("like", "love", "prefer",
                                  "mind", "rather") and \
                    _pl24 in ("i", "he", "she", "we",
                              "they", "it") and _i24 >= 2 \
                    and tokens[_i24 - 2][0].lower() == "if":
                _r23span(_s24, _n24[2], _past24(_nl24),
                         "grammar")

            # wish + subject + can/will/be -> could/
            # would/were.
            if _low24 in ("can", "will", "am", "is",
                          "are") and _pl24 in (
                    "i", "you", "he", "she", "we", "they",
                    "it") and "wish" in _lows24[
                    max(0, _i24 - 3):_i24]:
                _fix24 = {"can": "could", "will": "would",
                          "am": "were", "is": "were",
                          "are": "were"}[_low24]
                _r23(_t24, _fix24, "grammar")

            # it's time + subject + base -> past;
            # would rather + subject + base -> past.
            if _low24 in _VERBS24 and _pl24 in (
                    "i", "you", "he", "she", "we", "they",
                    "it"):
                _before24 = _lows24[max(0, _i24 - 5):_i24]
                if ("time" in _before24 and (
                        "is" in _before24
                        or "it's" in _before24
                        or "its" in _before24)) or (
                        "rather" in _before24
                        and "would" in _before24):
                    _r23(_t24, _past24(_low24), "grammar")

            # used to: didn't used to -> use; subject +
            # use to + base + past marker -> used.
            if _low24 == "used" and (_pl24 in (
                    "didn't", "didnt") or (
                    _pl24 == "not" and _i24 >= 2 and
                    tokens[_i24 - 2][0].lower() == "did")):
                _r23(_t24, "use", "grammar")
            if _low24 == "use" and _nl24 == "to" and \
                    _pl24 in ("i", "you", "he", "she",
                              "we", "they", "it") and any(
                    w in ("childhood", "before",
                          "previously", "ago")
                    for w in _lows24):
                _r23(_t24, "used", "grammar")

            # stative -ing: I am knowing -> know;
            # she is having a pen -> has. Having lunch
            # stays clean.
            if _low24 in ("am", "is", "are") and _n24:
                _base24 = _r23_base_of_ing(_nl24) \
                    if _nl24.endswith("ing") else None
                _stative_ing24 = {
                    "know", "understand", "belong", "own",
                    "possess", "contain", "consist",
                    "matter", "seem", "appear", "believe",
                    "remember", "forget", "love", "hate",
                    "like", "want", "need", "prefer",
                    "mean", "depend", "exist", "deserve",
                    "lack", "fit", "suit", "match",
                    "equal", "weigh", "measure", "cost",
                    "last", "include", "involve",
                    "require"}
                if _base24 in _stative_ing24:
                    _fix24 = _sg24(_base24) \
                        if _low24 == "is" else _base24
                    _r23span(_s24, _n24[2], _fix24,
                             "grammar")
                elif _nl24 == "having" and _n2l24 in (
                        "a", "an", "the", "my", "his",
                        "her", "their", "our", "your") \
                        and _n3l24 in (
                        "pen", "car", "house", "book",
                        "bag", "phone", "computer",
                        "bicycle", "watch", "key",
                        "umbrella", "camera", "wallet",
                        "passport", "ticket", "visa",
                        "job", "degree", "certificate"):
                    _fix24 = "has" if _low24 == "is" \
                        else "have"
                    _r23span(_s24, _n24[2], _fix24,
                             "grammar")
                # be + base stative: I am agree -> agree.
                elif _nl24 in (
                        "agree", "seem", "appear", "belong",
                        "know", "understand", "like",
                        "love", "hate", "want", "need",
                        "believe", "remember", "forget",
                        "own", "possess", "contain",
                        "consist", "matter", "depend",
                        "exist", "mean", "deserve",
                        "lack", "fit", "suit", "match"):
                    _fix24 = _sg24(_nl24) \
                        if _low24 == "is" else _nl24
                    _r23span(_s24, _n24[2], _fix24,
                             "grammar")

            # modal + -ing / modal + 3sg -> base.
            if _low24 in ("will", "can", "could", "may",
                          "might", "must", "should",
                          "would", "shall") and _n24:
                _base24 = _r23_base_of_ing(_nl24) \
                    if _nl24.endswith("ing") else None
                if _base24:
                    _r23span(_s24, _n24[2],
                             _low24 + " " + _base24,
                             "grammar")
                elif _nl24 in EN_VERB_3SG:
                    _r23(_n24, EN_VERB_3SG[_nl24],
                         "grammar")

            # tomorrow/next + past -> will + base.
            # the next day he came (narrative) clean.
            _future24 = ("tomorrow" in _lows24 or any(
                a == "next" and b in (
                    "week", "month", "year", "monday",
                    "tuesday", "wednesday", "thursday",
                    "friday", "saturday", "sunday")
                for a, b in zip(_lows24, _lows24[1:])))
            if _future24 and _low24 in _EN_PAST_TO_BASE \
                    and _pl24 in ("i", "you", "he", "she",
                                  "we", "they", "it") and \
                    not (_nl24 == "to" and _low24 in (
                        "promised", "agreed", "decided",
                        "planned", "hoped", "wanted",
                        "offered", "refused", "managed",
                        "pretended", "expected", "asked",
                        "told", "said")):
                _r23(_t24,
                     "will " + _EN_PAST_TO_BASE[_low24],
                     "grammar")

            # yesterday/last + be + -ing -> past simple.
            if _low24 in ("am", "is", "are") and _n24 \
                    and _PASTTIME24 and \
                    _nl24.endswith("ing"):
                _base24 = _r23_base_of_ing(_nl24)
                if _base24:
                    _r23span(_s24, _n24[2],
                             _past24(_base24), "grammar")

            # for + point in time in perfect sentence
            # -> since. Rent for January stays clean
            # (no have/has).
            if _low24 == "for" and any(
                    w in ("have", "has", "had")
                    for w in _lows24) and (
                    _nl24 in ("january", "february",
                              "march", "april", "may",
                              "june", "july", "august",
                              "september", "october",
                              "november", "december",
                              "monday", "tuesday",
                              "wednesday", "thursday",
                              "friday", "saturday",
                              "sunday")
                    or (_nl24 == "last" and _n2l24 in (
                        "year", "month", "week"))):
                _r23(_t24, "since", "grammar")

            # causative have/get + thing + base ->
            # participle. I had him repair stays clean.
            if _low24 in ("have", "has", "had", "get",
                          "gets", "got") and _n24 \
                    and _n2_24 and _n3_24:
                _obj24 = _n2l24
                _verb24 = _n3l24
                _person24 = {
                    "him", "her", "me", "us", "them",
                    "you", "brother", "sister", "father",
                    "mother", "friend", "mechanic",
                    "teacher", "student", "doctor",
                    "driver", "worker", "man", "woman",
                    "boy", "girl", "son", "daughter",
                    "husband", "wife", "uncle", "aunt",
                    "cousin", "neighbour", "neighbor",
                    "servant", "tailor", "carpenter",
                    "electrician", "plumber", "painter"}
                if _nl24 in ("a", "an", "the", "my",
                             "his", "her", "their", "our",
                             "your", "this", "that") \
                        and _obj24 not in _person24 \
                        and _verb24 in _VERBS24:
                    _part24 = _BASEPART24.get(
                        _verb24, _past24(_verb24))
                    _r23(_n3_24, _part24, "grammar")

            # -ing/-ed adjectives: person + be/feel +
            # -ing adj + prep -> -ed; thing + be + -ed
            # adj -> -ing.
            _INGED24 = {
                "interesting": "interested",
                "boring": "bored", "tiring": "tired",
                "exciting": "excited",
                "confusing": "confused",
                "surprising": "surprised",
                "disappointing": "disappointed",
                "satisfying": "satisfied",
                "amazing": "amazed",
                "shocking": "shocked",
                "embarrassing": "embarrassed",
                "frightening": "frightened",
                "relaxing": "relaxed",
                "annoying": "annoyed",
                "worrying": "worried",
                "pleasing": "pleased",
                "thrilling": "thrilled",
                "depressing": "depressed",
                "exhausting": "exhausted",
                "fascinating": "fascinated",
                "disgusting": "disgusted",
                "terrifying": "terrified",
                "horrifying": "horrified",
                "astonishing": "astonished",
                "bewildering": "bewildered",
                "overwhelming": "overwhelmed"}
            _EDING24 = {v: k for k, v in _INGED24.items()}
            if _low24 in _INGED24 and _pl24 in (
                    "am", "is", "are", "was", "were",
                    "feel", "feels", "felt", "get", "gets",
                    "got", "look", "looks", "seem",
                    "seems") and (
                    _pl24 in ("feel", "feels", "felt")
                    or _nl24 in ("in", "about", "with",
                                 "at", "of", "by", "for")):
                _subj24 = _lows24[max(0, _i24 - 3):_i24]
                if any(w in ("i", "you", "he", "she",
                             "we", "they")
                       for w in _subj24):
                    _r23(_t24, _INGED24[_low24], "grammar")
            if _low24 in _EDING24 and _pl24 in (
                    "is", "was", "are", "were", "seems",
                    "seemed", "looks", "looked"):
                _subj24 = _lows24[max(0, _i24 - 4):_i24]
                if any(w in (
                        "book", "movie", "film", "lesson",
                        "story", "news", "weather", "work",
                        "job", "class", "game", "song",
                        "picture", "result", "day", "trip",
                        "journey", "meeting", "life", "it",
                        "this", "that", "exam", "test",
                        "question", "problem", "idea",
                        "plan", "place", "city", "village",
                        "school", "office", "house",
                        "room", "food", "music", "speech",
                        "lecture", "programme", "program")
                       for w in _subj24):
                    _r23(_t24, _EDING24[_low24], "grammar")

            # there agreement.
            if _low24 == "there" and _n24 and _n2_24:
                if _nl24 in ("is", "was"):
                    _noun24 = _n3l24 if _n2l24 in (
                        "many", "few", "several", "two",
                        "three", "four", "five", "six",
                        "seven", "eight", "nine", "ten",
                        "some", "any", "no", "a") else _n2l24
                    if _n2l24 in ("many", "few",
                                  "several", "two",
                                  "three", "four", "five",
                                  "six", "seven", "eight",
                                  "nine", "ten") or \
                            _r23_plural(_n2l24):
                        _r23(_n24,
                             "are" if _nl24 == "is"
                             else "were", "grammar")
                elif _nl24 in ("are", "were") and \
                        _n2l24 in ("a", "an"):
                    _r23(_n24,
                         "is" if _nl24 == "are" else "was",
                         "grammar")

            # don't/doesn't agreement.
            if _low24 == "don't" and _pl24 in (
                    "he", "she", "it"):
                _r23(_t24, "doesn't", "grammar")
            if _low24 == "doesn't" and _pl24 in (
                    "i", "we", "they", "you"):
                _r23(_t24, "don't", "grammar")

            # double negative.
            if _low24 in ("nothing", "nobody", "nowhere",
                          "none") and any(
                    w in ("don't", "doesn't", "didn't",
                          "never", "not", "no", "cannot",
                          "can't", "won't", "isn't",
                          "aren't", "wasn't", "weren't",
                          "haven't", "hasn't", "hadn't")
                    for w in _lows24[max(0, _i24 - 5):
                                     _i24]):
                _fix24 = {"nothing": "anything",
                          "nobody": "anybody",
                          "nowhere": "anywhere",
                          "none": "any"}[_low24]
                _r23(_t24, _fix24, "grammar")

            # each/either/one of ... + plural verb.
            if _low24 in ("each", "either", "neither",
                          "one") and _nl24 == "of":
                for _k24 in range(_i24 + 2,
                                  min(len(tokens),
                                      _i24 + 7)):
                    _vw24 = tokens[_k24][0].lower()
                    if _vw24 == "who":
                        break
                    if _vw24 in ("have", "are", "were",
                                 "do"):
                        _fix24 = {"have": "has",
                                  "are": "is",
                                  "were": "was",
                                  "do": "does"}[_vw24]
                        _r23(tokens[_k24], _fix24,
                             "grammar")
                        break
                    if _vw24 in EN_VERBS and _k24 > \
                            _i24 + 2:
                        _r23(tokens[_k24],
                             _sg24(_vw24), "grammar")
                        break
                    if _vw24 in ("has", "is", "was",
                                 "does"):
                        break

            # a/the number of agreement.
            if _low24 == "number" and _nl24 == "of":
                for _k24 in range(_i24 + 2,
                                  min(len(tokens),
                                      _i24 + 6)):
                    _vw24 = tokens[_k24][0].lower()
                    if _pl24 == "a" and _vw24 in (
                            "was", "is", "has"):
                        _fix24 = {"was": "were",
                                  "is": "are",
                                  "has": "have"}[_vw24]
                        _r23(tokens[_k24], _fix24,
                             "grammar")
                        break
                    if _pl24 == "the" and _vw24 in (
                            "were", "are", "have"):
                        _fix24 = {"were": "was",
                                  "are": "is",
                                  "have": "has"}[_vw24]
                        _r23(tokens[_k24], _fix24,
                             "grammar")
                        break
                    if _vw24 in ("was", "is", "has",
                                 "were", "are", "have"):
                        break

            # too much / very much + adjective.
            _ADJ24 = {
                "big", "small", "happy", "sad", "glad",
                "tired", "sorry", "angry", "hungry",
                "proud", "afraid", "busy", "ill", "sick",
                "weak", "strong", "beautiful",
                "difficult", "easy", "important",
                "careful", "heavy", "light", "hot",
                "cold", "warm", "cool", "fast", "slow",
                "hard", "soft", "good", "bad", "nice",
                "kind", "clever", "foolish", "brave",
                "shy", "polite", "rude", "rich", "poor",
                "young", "old", "new", "clean", "dirty",
                "full", "empty", "ready", "late",
                "early", "far", "near", "high", "low",
                "long", "short", "wide", "narrow",
                "thick", "thin", "deep", "shallow"}
            if _low24 == "too" and \
                    _nl24 == "much" and _n2l24 in _ADJ24:
                issues[:] = [i for i in issues
                             if not (_s24 <= i.start
                                     < _n2_24[2])]
                _r23span(_s24, _n24[2], _low24, "grammar")

            # comparative + then -> than.
            if _low24 == "then" and _pl24 in (
                    EN_COMPARATIVES | {"more", "less",
                                       "better", "worse",
                                       "rather", "other"}):
                _r23(_t24, "than", "grammar")

            # ESL prepositions: good at, afraid of...
            if _low24 == "in" and _pl24 in (
                    "good", "bad", "weak", "strong",
                    "excellent", "poor") and _nl24 in (
                    "english", "mathematics", "math",
                    "maths", "science", "history",
                    "geography", "physics", "chemistry",
                    "biology", "computers", "computer",
                    "sports", "football", "cricket",
                    "studies", "grammar", "spelling",
                    "reading", "writing", "speaking",
                    "listening", "drawing", "singing",
                    "dancing", "cooking", "driving"):
                _r23(_t24, "at", "grammar")
            if _low24 == "from" and _pl24 in (
                    "afraid", "proud", "ashamed", "scared",
                    "jealous", "independent", "free"):
                _r23(_t24, "of", "grammar")
            if _low24 == "with" and _pl24 in (
                    "full", "fond", "satisfied", "pleased",
                    "bored", "tired"):
                # tired with = fed up variant; only
                # full/fond are certain.
                if _pl24 in ("full", "fond"):
                    _r23(_t24, "of", "grammar")
            if _low24 == "with" and _pl24 == "different":
                _r23(_t24, "from", "grammar")
            if _low24 == "with" and _pl24 == "similar":
                _r23(_t24, "to", "grammar")
            if _low24 == "for" and _pl24 == "interested":
                _r23(_t24, "in", "grammar")
            if _low24 == "in" and _pl24 == "keen":
                _r23(_t24, "on", "grammar")

            # transitive drop-prep: discuss about,
            # reach at, explain about; arrive to place.
            if _low24 in ("discuss", "discussed",
                          "discusses", "describe",
                          "described", "describes",
                          "explain", "explained",
                          "explains", "mention",
                          "mentioned", "mentions") and \
                    _nl24 == "about" and _n24:
                _r23span(prev_end(text, _n24), _n24[2], "",
                         "preposition")
            if _low24 in ("reach", "reached", "reaches") \
                    and _nl24 in ("at", "to") and _n24:
                _r23span(prev_end(text, _n24), _n24[2], "",
                         "preposition")
            if _low24 in ("arrive", "arrived",
                          "arrives") and _nl24 == "to" \
                    and _n24 and _n2_24:
                if _n2_24[0][:1].isupper():
                    _r23(_n24, "in", "grammar")
                elif _n2l24 == "the" and _n3l24 in (
                        "station", "airport", "office",
                        "hotel", "school", "hospital",
                        "market", "village", "town",
                        "city", "country"):
                    _r23(_n24, "at", "grammar")

            # redundancy: returned back, repeat again.
            if _low24 in ("return", "returned",
                          "returns", "revert", "reverted") \
                    and _nl24 == "back" and _n24:
                _r23span(_s24, _n24[2], _w24, "grammar")
            if _low24 in ("repeat", "repeated",
                          "repeats") and _nl24 == "again" \
                    and _n24:
                _r23span(_s24, _n24[2], _w24, "grammar")

            # sentence-initial Me and X -> X and I.
            if _low24 == "me" and _i24 == 0 and \
                    _nl24 == "and" and _n2_24:
                if _n2_24[0][:1].isupper() and \
                        _n2l24 not in ("i",):
                    _r23span(_s24, _n2_24[2],
                             _n2_24[0] + " and I",
                             "grammar")
                elif _n2l24 in ("my", "your", "his",
                                "her", "our", "their") \
                        and _n3_24:
                    _r23span(
                        _s24, _n3_24[2],
                        _n2l24[:1].upper() + _n2l24[1:]
                        + " " + _n3_24[0] + " and I",
                        "grammar")

            # look forward to / be used to + base.
            if _low24 in _VERBS24 and _pl24 == "to" \
                    and _i24 >= 3:
                _before24 = _lows24[_i24 - 3:_i24]
                if _before24[-3:] == ["look", "forward",
                                      "to"] or \
                        _before24[-3:] == ["looking",
                                           "forward",
                                           "to"] or (
                        _before24[-2] == "used"
                        and _before24[-3] in (
                            "am", "is", "are", "was",
                            "were", "get", "gets", "got",
                            "be", "been")) or \
                        _before24[-2] == "accustomed":
                    _r23(_t24, _en_ing(_low24), "grammar")

            # conjunctions: despite of, in spite + noun,
            # because of + clause, although...but,
            # because...so, reason is because.
            if _low24 == "despite" and _nl24 == "of" \
                    and _n24:
                _r23span(_s24, _n24[2], _w24, "grammar")
            if _low24 == "in" and _nl24 == "spite" \
                    and _n2l24 != "of" and _n24:
                _r23span(_s24, _n24[2],
                         _w24 + " " + _n24[0] + " of",
                         "grammar")
            if _low24 in ("because", "due") and \
                    _nl24 in ("of", "to") and \
                    _n2l24 in ("i", "you", "he", "she",
                               "we", "they", "it") and (
                    _n3l24 in ("am", "is", "are", "was",
                               "were", "has", "have",
                               "had")
                    or _n3l24 in _VERBS24) and _n24:
                _r23span(_s24, _n24[2], "Because",
                         "grammar")
            if _low24 == "but" and any(
                    w in ("although", "though")
                    for w in _lows24[:_i24]):
                _r23(_t24, "", "grammar")
            if _low24 == "so" and _pl24 not in (
                    "am", "is", "are", "was", "were",
                    "do", "does", "did", "have", "has",
                    "had", "will", "would", "can",
                    "could", "very", "too") and \
                    "because" in _lows24[:_i24] and \
                    "," in text[:_s24]:
                _r23(_t24, "", "grammar")
            if _low24 == "because" and _pl24 == "is" \
                    and _i24 >= 2 and tokens[
                    _i24 - 2][0].lower() == "reason":
                _r23(_t24, "that", "grammar")

            # ESL classics: watch, table, transport,
            # by foot, same like, according to me.
            if _low24 == "in" and _nl24 in (
                    "your", "my", "his", "her", "the",
                    "their", "our") and _n2l24 in (
                    "watch", "clock") and "time" in \
                    _lows24[max(0, _i24 - 4):_i24]:
                _r23(_t24, "by", "grammar")
            if _low24 == "on" and _nl24 == "the" and \
                    _n2l24 == "table" and any(
                    w in ("sat", "sit", "sits", "sitting",
                          "seated")
                    for w in _lows24[max(0, _i24 - 3):
                                     _i24]) and any(
                    w in ("dinner", "lunch", "breakfast",
                          "meal", "supper")
                    for w in _lows24[_i24:]):
                _r23(_t24, "at", "grammar")
            if _low24 == "in" and _nl24 in (
                    "the", "a", "an") and _n2l24 in (
                    "bus", "train", "plane", "ship",
                    "boat", "tram", "coach", "flight"):
                _r23(_t24, "on", "grammar")
            if _low24 == "on" and _nl24 in (
                    "the", "a", "an") and _n2l24 in (
                    "car", "taxi", "cab"):
                _r23(_t24, "in", "grammar")
            if _low24 == "by" and _nl24 == "foot" \
                    and _n24:
                _r23span(_s24, _n24[2], "on foot",
                         "grammar")
            if _low24 == "same" and _nl24 == "like" \
                    and _n24:
                _r23span(_s24, _n24[2], "the same as",
                         "grammar")
            if _low24 == "according" and \
                    _nl24 == "to" and _n2l24 in (
                    "me", "us") and _n2_24:
                _fix24 = "In my opinion" \
                    if _n2l24 == "me" else "In our opinion"
                _r23span(_s24, _n2_24[2], _fix24,
                         "grammar")

    # --- Round 13 চন্দ্রবিন্দু slots: গাঁয়ে/গাঁদা/হাঁক ------------
    for _i13, (_w, _st, _en, _lang) in enumerate(tokens):
        if _lang != "bn":
            continue
        _nw13 = _norm_bn(_w)
        _all13 = {_norm_bn(t[0]) for t in tokens if t[3] == "bn"}
        _prev13 = (_norm_bn(tokens[_i13 - 1][0])
                   if _i13 else "")
        _next13 = (_norm_bn(tokens[_i13 + 1][0])
                   if _i13 + 1 < len(tokens) else "")
        _fix13 = None
        if _nw13 == _norm_bn("গায়ে") and _prev13 in {
                _norm_bn(x) for x in (
                    "আমাদের", "তাদের", "গ্রামের", "নিজের")} and \
                _all13 & {_norm_bn(x) for x in (
                    "পুকুর", "লোক", "মানুষ", "ঘর", "মাঠ",
                    "নদী", "গাছ", "বাজার")} and not _all13 & {
                    _norm_bn(x) for x in (
                        "জ্বর", "তেল", "ব্যথা", "কাপড়",
                        "হাত", "গরম", "ঠান্ডা")}:
            _fix13 = "গাঁয়ে"
        elif _nw13 == _norm_bn("গাদা") and (
                _next13 == _norm_bn("ফুল")
                or _prev13 in {_norm_bn(x) for x in (
                    "বাগানে", "বাগানের")}) and _prev13 != \
                _norm_bn("এক"):
            _fix13 = "গাঁদা"
        elif _nw13 == _norm_bn("হাক") and (
                _next13 in {_norm_bn(x) for x in (
                    "দিল", "দিয়ে", "ডাক", "দিলেন", "দিলাম")}
                or _prev13 == _norm_bn("জোরে")):
            _fix13 = "হাঁক"
        if _fix13:
            _exist13 = [i for i in issues if i.start == _st]
            if _exist13:
                if _fix13 in _exist13[0].suggestions:
                    _exist13[0].suggestions.remove(_fix13)
                _exist13[0].suggestions.insert(0, _fix13)
            else:
                issues.append(_issue(
                    _st, _en, _w, "confusable", "bn", [_fix13],
                    severity="warning",
                    explanation="এই জায়গায় অন্য শব্দটা বসে — "
                                "বানান কাছাকাছি হলেও অর্থ "
                                "আলাদা।"))

    # --- সাধু/চলিত mixing ------------------------------------------
    # চলিত marker: curated forms or চলিত verb endings on a
    # non-সাধু token (ফিরল/পাঠালাম/করেছে...). A consistently
    # সাধু text (তিনি করিয়া বলিলেন) has no such marker.
    def _cholito_marker(tw):
        if tw in BN_CHOLITO_MARKERS:
            return True
        if tw in BN_SADHU_TO_CHOLITO:
            return False
        if tw.endswith(("য়াছে", "য়াছি", "য়াছেন", "য়াছিল",
                        "য়াছিলাম")):
            return False  # সাধু perfect, not a চলিত marker
        if tw.endswith(("লিল", "লিলাম", "লিলেন", "তেছি", "তেছে",
                        "তেছেন", "ইবে", "ইল", "ইয়া", "ইলাম",
                        "ইলেন", "ইলে", "ছিলাম", "ছিলেন")):
            return False
        if tw == _norm_bn("সত্যি"):
            return True
        if tw in {_norm_bn(x) for x in (
                "আজ", "এখন", "না", "নেই")}:
            # Weak markers: also occur in সাধু prose
            # (ইহারা কেহই আসিল না), so they only count when
            # no সাধু verb form is present.
            return not any(
                x in BN_SADHU_TO_CHOLITO and x.endswith(
                    ("িল", "িলেন", "িলাম", "িয়া", "িবে",
                     "তেছে", "তেছি", "তেছেন"))
                for x in bn_words)
        if tw.endswith(_norm_bn("নি")) and len(tw) >= 4 and \
                tw not in {_norm_bn(x) for x in (
                    "তিনি", "যিনি", "ইনি", "উনি")}:
            return True  # negative -নি (আসেনি), সাধু: আসে নাই
        return tw.endswith(("লাম", "লেন", "ছি", "ছে", "ছেন", "ছো"))
    _sadhu_count = sum(
        1 for w in bn_words
        if w in BN_SADHU_TO_CHOLITO
        or _bn_sadhu_causative_fix(w))
    _marker = any(_cholito_marker(w) for w in bn_words)
    _weak_sadhu = {_norm_bn(x) for x in (
        "ইহা", "উহা", "কেহ", "কেহই", "তাহা", "যাহা")}
    if _marker or _sadhu_count == 1:
        for w, start, end, lang in tokens:
            if lang == "bn" and not (
                    _norm_bn(w) in _weak_sadhu and not _marker) \
                    and not (
                    _norm_bn(w) not in _weak_sadhu
                    and bn_checker is not None
                    and _norm_bn(w) in bn_checker.extra
                    and bn_checker.freq_rank.get(
                        _norm_bn(w), 99999) < 10000) and (
                    _norm_bn(w) in BN_SADHU_TO_CHOLITO
                    or _bn_sadhu_causative_fix(_norm_bn(w))):
                fix = BN_SADHU_TO_CHOLITO.get(
                    _norm_bn(w)) or _bn_sadhu_causative_fix(
                    _norm_bn(w))
                # সাধু ভবিষ্যৎ (যাইবে/আসিবে) follows the subject:
                # আমি যাইবে -> যাব, আপনি যাইবে -> যাবেন.
                if _norm_bn(w).endswith(_norm_bn("ইবে")):
                    subj = next(
                        (_norm_bn(t[0]) for t in tokens
                         if t[3] == "bn"
                         and _norm_bn(t[0]) in BN_PERSON_VERB),
                        None)
                    if subj in (_norm_bn("আমি"), _norm_bn("আমরা")):
                        fix = fix[:-2] + _norm_bn("ব")
                    elif subj in (_norm_bn("আপনি"),
                                  _norm_bn("আপনারা")):
                        fix = fix + _norm_bn("ন")
                issues.append(_issue(
                    start, end, w, "sadhu-cholito", "bn",
                    [fix], severity="warning"))

    # --- তুমি/আপনি/তুই consistency ----------------------------------
    present = []
    for si, forms in enumerate(BN_PRONOUN_SETS):
        hits = [t for t in tokens
                if t[3] == "bn" and _norm_bn(t[0]) in forms]
        if hits:
            present.append((si, hits))
    if len(present) > 1:
        # Majority register wins; tie -> first appearing register.
        counts = {si: len(hits) for si, hits in present}
        first_si = min(present, key=lambda p: p[1][0][1])[0]
        keep = max(counts, key=lambda si: (counts[si],
                                           si == first_si))
        for si, hits in present:
            if si == keep:
                continue
            for w, start, end, _lang in hits:
                role = BN_PRONOUN_SETS[si].index(_norm_bn(w))
                issues.append(_issue(
                    start, end, w, "pronoun-mix", "bn",
                    [BN_PRONOUN_SETS[keep][role]],
                    severity="warning"))

    # --- Tense vs time-word -----------------------------------------
    # আগামীকাল/আগামী সপ্তাহে + অতীত ক্রিয়া, গতকাল/গত সপ্তাহে +
    # ভবিষ্যৎ ক্রিয়া: warning with the matching-tense form of the
    # same verb (round 4; আগে suggestion ছিল না).
    def _sentence_words(pos):
        lo = max(text.rfind(c, 0, pos) for c in "।.!?") + 1
        ends = [text.find(c, pos) for c in "।.!?"]
        hi = min([e for e in ends if e >= 0] or [len(text)])
        return {_norm_bn(t[0]) for t in tokens
                if t[3] == "bn" and lo <= t[1] < hi}
    for w, start, end, lang in tokens:
        if lang != "bn":
            continue
        nw = _norm_bn(w)
        if nw not in BN_PAST_TO_FUTURE and \
                nw not in BN_FUTURE_TO_PAST:
            continue
        bn_set = _sentence_words(start)
        future_time = _norm_bn("আগামীকাল") in bn_set or (
            _norm_bn("আগামী") in bn_set and bn_set & {
                _norm_bn(x) for x in ("সপ্তাহে", "মাসে", "বছরে",
                                       "সপ্তাহ", "মাস", "বছর")})
        past_time = bool(bn_set & {_norm_bn("গতকাল"),
                                   _norm_bn("গতরাতে")}) or (
            _norm_bn("গত") in bn_set and bn_set & {
                _norm_bn(x) for x in ("সপ্তাহে", "মাসে", "বছরে",
                                       "সপ্তাহ", "মাস", "বছর",
                                       "রাতে", "রাত")})
        if future_time and nw in BN_PAST_TO_FUTURE and not (
                # reported frame: আগামী সপ্তাহে হবে বলে
                # জানানো হয়েছে (round 14 FP audit).
                bn_set & {_norm_bn(x) for x in (
                    "বলে", "জানানো", "ঘোষণা", "বলা")}):
            issues.append(_issue(
                start, end, w, "tense-mix", "bn",
                [BN_PAST_TO_FUTURE[nw]], severity="warning",
                explanation="আগামী সময়ের সঙ্গে ভবিষ্যৎ ক্রিয়া হয়।"))
        elif past_time and nw in BN_FUTURE_TO_PAST:
            issues.append(_issue(
                start, end, w, "tense-mix", "bn",
                [BN_FUTURE_TO_PAST[nw]], severity="warning",
                explanation="গত সময়ের সঙ্গে অতীত ক্রিয়া হয়।"))

    # --- Wordiness phrases ------------------------------------------
    low_text = text.lower()
    for phrase, shorter in WORDINESS.items():
        for m in re.finditer(re.escape(phrase), low_text):
            if m.start() and (text[m.start() - 1].isalnum()):
                continue
            sug = shorter
            if text[m.start():m.start() + 1].isupper() and sug:
                sug = sug[:1].upper() + sug[1:]
            issues.append(_issue(m.start(), m.end(),
                                 text[m.start():m.end()],
                                 "wordiness",
                                 "bn" if BN_WORD_RE.search(phrase)
                                 else "en",
                                 [sug], severity="warning"))

    # --- Long sentences ---------------------------------------------
    if long_sentence_words and long_sentence_words > 0:
        for m in re.finditer(r"[^।.!?]+[।.!?]*", text):
            seg = m.group()
            count = len(TOKEN_RE.findall(seg))
            if count > long_sentence_words:
                s = m.start() + (len(seg) - len(seg.lstrip()))
                e = m.start() + len(seg.rstrip())
                issues.append(_issue(
                    s, e, text[s:e], "long-sentence", "bn", [],
                    severity="warning",
                    explanation=(
                        f"বাক্যটায় {count}টা শব্দ — ভেঙে লিখলে "
                        "পড়তে সহজ হবে।")))

    # --- Bracket / quote balance ------------------------------------
    pairs = {"(": ")", "[": "]", "{": "}", "“": "”", "‘": "’"}
    closers = {v: k for k, v in pairs.items()}
    stack: list[tuple[str, int]] = []
    for i, ch in enumerate(text):
        if ch in pairs:
            stack.append((ch, i))
        elif ch in closers:
            if stack and stack[-1][0] == closers[ch]:
                stack.pop()
            else:
                issues.append(_issue(i, i + 1, ch, "bracket", "bn",
                                     [""], severity="warning"))
    for ch, i in stack:
        issues.append(_issue(i, len(text), text[i:], "bracket", "bn",
                             [text[i:] + pairs[ch]],
                             severity="warning"))
    if text.count('"') % 2 == 1:
        i = text.rindex('"')
        issues.append(_issue(i, len(text), text[i:], "bracket", "bn",
                             [text[i:] + '"'], severity="warning"))

    # --- Bracket spacing --------------------------------------------
    for m in re.finditer(r"([(\[{“‘]) +(?=\S)", text):
        issues.append(_issue(m.start(), m.end(), m.group(),
                             "punct-nospace", "bn", [m.group(1)],
                             severity="warning"))
    for m in re.finditer(r"(?<=\S) +([)\]}”’])", text):
        issues.append(_issue(m.start(), m.end(), m.group(),
                             "punct-space", "bn", [m.group(1)],
                             severity="warning"))

    # --- Offline teaching round (2026-12-22, Muse as teacher) ---
    # Fresh dev probe families: office/notice Bengali + workplace
    # English. General classes only; accepted colloquial forms
    # (নাই, যাচ্ছো, কি for কী) deliberately NOT flagged.
    _covered = {i.start for i in issues}
    _bn_toks = [(i, _norm_bn(t[0]), t) for i, t in enumerate(tokens)
                if t[3] == "bn"]
    _person_subj = {_norm_bn(x) for x in (
        "তিনি", "আপনি", "আপনারা", "তাঁরা", "স্যার", "ম্যাডাম",
        "শিক্ষক", "ছাত্র", "ছাত্রী", "কর্মকর্তা", "মন্ত্রী",
        "সভাপতি", "অতিথি", "বাবা", "মা", "ভাই", "বোন")}
    _inanimate = {_norm_bn(x) for x in (
        "সভা", "সভাটি", "কাজ", "কাজটি", "অনুষ্ঠান", "অনুষ্ঠানটি",
        "কার্যক্রম", "প্রকল্প", "প্রকল্পটি", "পরীক্ষা", "পরীক্ষাটি",
        "খেলা", "খেলাটি", "বৈঠক", "বৈঠকটি", "আলোচনা", "সিদ্ধান্ত",
        "ফলাফল", "ঘোষণা", "বিজ্ঞপ্তি", "নোটিশ", "চিঠি", "রিপোর্ট",
        "প্রতিবেদন", "আবেদন", "আবেদনটি", "বাজেট", "পরিকল্পনা")}
    _hon_fix = {_norm_bn("হবেন"): "হবে",
                _norm_bn("হয়েছেন"): "হয়েছে",
                _norm_bn("ছিলেন"): "ছিল",
                _norm_bn("হচ্ছেন"): "হচ্ছে"}
    _bn_set = {nw for _i, nw, _t in _bn_toks}
    for _i, _nw, _t in _bn_toks:
        if _t[1] in _covered:
            continue
        if _nw in _hon_fix and (_bn_set & _inanimate) \
                and not (_bn_set & _person_subj):
            issues.append(_issue(
                _t[1], _t[2], _t[0], "grammar", "bn",
                [_hon_fix[_nw]], severity="warning",
                explanation="অপ্রাণীবাচক কর্তার সঙ্গে সম্মানসূচক "
                            "ক্রিয়ারূপ বসে না।"))
        elif _nw.endswith(_norm_bn("দেরকে")) and len(_nw) > 5:
            issues.append(_issue(
                _t[1], _t[2], _t[0], "grammar", "bn",
                [_t[0][:-len("কে")]], severity="warning",
                explanation="‘দের’-এর পরে আবার ‘কে’ বসে না — "
                            "দ্বৈত বিভক্তি হয়েছে।"))
        elif _nw.startswith(_norm_bn("পড়াশুনা")):
            _suf = _nw[len(_norm_bn("পড়াশুনা")):]
            issues.append(_issue(
                _t[1], _t[2], _t[0], "variant", "bn",
                ["পড়াশোনা" + _suf], severity="warning",
                explanation="প্রমিত রূপ ‘পড়াশোনা’।"))
    # English double comparative/superlative: more smarter,
    # most smartest, more better. Adverbs (more beautifully)
    # and more + noun are never touched.
    _comp = {"better", "worse", "best", "worst", "smarter",
             "easier", "bigger", "smaller", "faster", "slower",
             "happier", "stronger", "weaker", "higher", "lower",
             "greater", "larger", "longer", "shorter", "older",
             "younger", "richer", "poorer", "busier", "prettier",
             "smartest", "easiest", "biggest", "smallest",
             "fastest", "slowest", "happiest", "strongest",
             "weakest", "highest", "lowest", "greatest",
             "largest", "longest", "shortest", "oldest",
             "youngest", "richest", "poorest", "busiest",
             "prettiest"}
    for _i in range(len(tokens) - 1):
        _w, _st, _en, _lang = tokens[_i]
        _w2, _st2, _en2, _lang2 = tokens[_i + 1]
        if _lang != "en" or _lang2 != "en" or _st in _covered:
            continue
        if _w.lower() in ("more", "most") \
                and _w2.lower() in _comp:
            issues.append(_issue(
                _st, _en2, text[_st:_en2], "grammar", "en",
                [_w2], severity="warning",
                explanation="Comparative/superlative-এর আগে "
                            "more/most বসে না।"))
    return issues


def prev_end(text: str, tok) -> int:
    """Start of the whitespace before *tok* (for drop-prep fixes)."""
    i = tok[1]
    while i > 0 and text[i - 1] == " ":
        i -= 1
    return i


def text_stats(text: str) -> dict:
    """Word/sentence counts + a rough readability label (offline)."""
    tokens = TOKEN_RE.findall(text)
    sentences = [s for s in re.split(r"[।.!?]+", text) if s.strip()]
    words = len(tokens)
    n_sent = max(len(sentences), 1) if words else 0
    avg = words / n_sent if n_sent else 0.0
    long_words = sum(1 for w in tokens if len(w) >= 8)
    long_ratio = long_words / words if words else 0.0
    if not words:
        label = "—"
    elif words < 20:
        label = "সহজ" if avg <= 20 else "মাঝারি"
    elif avg <= 12 and long_ratio < 0.25:
        label = "সহজ"
    elif avg <= 20 and long_ratio < 0.4:
        label = "মাঝারি"
    else:
        label = "কঠিন"
    return {"words": words, "sentences": n_sent,
            "avg_sentence_words": round(avg, 1),
            "chars": len(text), "readability": label}


def synonyms(word: str) -> list[str]:
    return list(BN_SYNONYMS.get(_norm_bn(word),
                                EN_SYNONYMS.get(word.lower(), [])))



_BN_NAME_NEXT = {_norm_bn(x) for x in (
    "সাহেব", "বেগম", "খান", "জেলা", "উপজেলা", "নদী",
    "বিশ্ববিদ্যালয়", "কলেজ", "স্কুল", "মাদ্রাসা", "মসজিদ",
    "গ্রাম", "শহর", "রাজ্য", "প্রদেশ", "দ্বীপ", "পর্বত",
    "হ্রদ", "ভাষা", "বংশ", "সাম্রাজ্য")}


def _unknown_severity(lang, w, sugs, checker, sentence_start,
                      same_count, next_w, prev_w=None):
    """(severity, explanation) for an unknown word.

    Round-2 measurement on fresh Wikipedia sentences (2026-12-21):
    most unknown CORRECT words are proper names / rare loanwords
    (en: 67% capitalised mid-sentence; bn: 28% have no suggestion
    at all, ~50% no close suggestion), while planted typos almost
    always have a close (distance-1) common suggestion. So a
    likely-name unknown word is a WARNING (amber, still shown,
    suggestions kept, accept-only) instead of a red error; a
    close common suggestion keeps it an error. Nothing is hidden
    and nothing is auto-fixed either way.
    """
    if lang == "bn":
        nw = _norm_bn(w)
        d = _damerau(nw, _norm_bn(sugs[0])) if sugs else 99
        top_rank = checker.freq_rank.get(
            _norm_bn(sugs[0]), 99999) if sugs else 99999
        likely_name = (
            not sugs
            # Round 3: one edit from only a RARE word is the
            # foreign-name pattern (বেনারস->বেনারসি, ফ্রেডেরিক->
            # ফ্রেড্রিক): most dev red flags were this class,
            # while planted typos usually neighbour a common
            # word. Amber warning, still shown with suggestions.
            or (d == 1 and len(nw) >= 5 and top_rank >= 30000
                and _norm_bn(sugs[0]) not in checker.words
                and _norm_bn(sugs[0]) not in checker.extra
                and _norm_bn(sugs[0]) not in BN_COMMON)
            or (d == 1 and len(nw) >= 7 and top_rank >= 30000
                and _norm_bn(sugs[0]) not in BN_COMMON)
            or (d >= 2 and len(nw) >= 5)
            or (same_count >= 2
                and not (d == 1 and top_rank < 3000))
            or (next_w is not None
                and _norm_bn(next_w) in _BN_NAME_NEXT)
            # Unknown word beside another unknown word is a
            # name phrase (সোনু গৌড়া, রন গিসিন), not a typo —
            # planted typos sit beside known words. A close
            # common suggestion still keeps it red.
            or (any(_n and len(_n) >= 3 and not checker.known(_n)
                    for _n in (prev_w, next_w))
                and not (d == 1 and top_rank < 3000))
            # Round 22 raw audit: unknown word whose closest
            # suggestion needs an unrelated-letter change
            # (দুধনই->দুজনই, ওলেভ->ওয়েভ, কপিচ->কপি) is a
            # name/loanword, amber; confusion typos
            # (আনুমাণিক, দীর্ঘদীন, রাজ্যর) cost <=0.6, stay red.
            or (sugs and len(nw) >= 4
                and _bn_cost(nw, _norm_bn(sugs[0])) >= 0.95))
    else:
        d = _damerau(w.lower(), sugs[0].lower()) if sugs else 99
        top_rank = checker.freq_rank.get(
            sugs[0].lower(), 99999) if sugs else 99999
        likely_name = (
            # Mixed-case brand/acronym (iHeartMedia, iHM).
            (any(ch.isupper() for ch in w[1:])
             and any(ch.islower() for ch in w))
            or (w.isupper() and len(w) >= 2)
            or (w[:1].isupper() and not sentence_start)
            or (w[:1].isupper() and sentence_start
                and (d >= 2 or top_rank > 3000
                     # Siti Kasim: capitalised neighbour = name
                     or (next_w is not None
                         and next_w[:1].isupper())
                     # Round 21: capitalised unknown whose
                     # closest word is itself a name (Kamilla->
                     # Camilla, Jamei->Jamie) is a name, amber.
                     or (sugs and sugs[0][:1].isupper()
                         and sugs[0].lower()
                         not in EN_COMMON)))
            or (w.islower() and len(w) >= 6 and d >= 2)
            or (len(w) >= 7 and prev_w is not None
                and prev_w[:1].isupper()
                and not checker.known(prev_w)))
    if likely_name:
        return "warning", (
            "নাম / বিদেশি শব্দ হতে পারে — অভিধানে পাওয়া যায়নি। "
            "বানান ঠিক থাকলে personal dictionary-তে যোগ করে "
            "নিতে পারেন।")
    return "error", ""


# Hindi grammar (Tier-1, conservative slot rules; warning only,
# correct sentences must stay clean — probe-tested).
_HI_MASC_NOUNS = {"लड़का", "बेटा", "भाई", "पिता", "राजा", "घर",
                  "स्कूल", "समय", "काम", "दिन", "पानी", "खाना",
                  "आदमी", "दोस्त", "शहर", "देश", "साल", "महीना",
                  "बच्चा", "घोड़ा", "कुत्ता", "कमरा", "दरवाज़ा",
                  "दरवाजा", "केला", "संतरा", "कपड़ा", "जूता",
                  "रास्ता", "पैसा", "हफ़्ता", "हफ्ता", "नेता",
                  "अभिनेता", "अध्यापक", "शिक्षक", "छात्र",
                  "डॉक्टर", "इंजीनियर", "किसान", "मज़दूर",
                  "दुकानदार", "पत्र", "सवाल", "जवाब", "नाम",
                  "गाँव", "बाज़ार", "बाजार", "खेल", "मैच",
                  "बिस्तर", "भोजन", "नाश्ता", "फल", "सेब",
                  "आम", "दूध", "चावल", "आटा", "नमक", "तेल",
                  "घी", "पेड़", "फूल", "पत्ता", "हाथ", "पैर",
                  "सिर", "मुँह", "कान", "दिल", "शरीर", "मन",
                  "सप्ताह", "मौसम", "सूरज", "चाँद", "तारा",
                  "पहाड़", "समुद्र", "जंगल", "मैदान", "पुल",
                  "स्टेशन", "कार्यालय", "विद्यालय",
                  "महाविद्यालय", "विश्वविद्यालय", "अस्पताल",
                  "मंदिर", "गिरजाघर", "पंखा", "चश्मा", "शीशा",
                  "मोबाइल", "कंप्यूटर", "कम्प्यूटर", "फ़ोन",
                  "फोन", "टेलीविज़न", "रेडियो", "कैमरा"}
_HI_FEM_NOUNS = {"लड़की", "बेटी", "बहन", "माँ", "किताब", "रात",
                 "बात", "भाषा", "हिंदी", "हिन्दी", "गाड़ी", "नदी",
                 "औरत", "महिला", "दुनिया", "ज़िंदगी", "जिंदगी",
                 "कहानी", "कविता", "तस्वीर", "खिड़की", "दुकान",
                 "बच्ची", "छात्रा", "अध्यापिका", "शिक्षिका",
                 "माता", "दादी", "नानी", "चाची", "मामी", "बुआ",
                 "मौसी", "पत्नी", "शादी", "मौत", "नींद", "भूख",
                 "प्यास", "गर्मी", "सर्दी", "बारिश", "हवा", "ठंड",
                 "धूप", "मिट्टी", "ज़मीन", "जमीन", "छत",
                 "दीवार", "कुर्सी", "मेज़", "मेज", "अलमारी",
                 "चाबी", "घड़ी", "साइकिल", "बस", "ट्रेन", "नाव",
                 "कॉपी", "कलम", "पेंसिल", "अंग्रेज़ी", "उर्दू",
                 "बंगला", "फ़िल्म", "फिल्म", "परीक्षा", "कक्षा",
                 "पाठशाला", "सड़क", "गली", "झील", "चाय",
                 "कॉफ़ी", "रोटी", "सब्ज़ी", "सब्जी", "दाल",
                 "मिठाई", "चीनी", "ख़बर", "खबर", "समस्या",
                 "मदद", "कोशिश", "मेहनत", "सफलता", "खुशी",
                 "ख़ुशी", "आवाज़", "आवाज", "मुस्कान", "हँसी",
                 "आँख", "नाक", "जीभ", "गर्दन", "कमर",
                 "सुबह", "शाम", "दोपहर", "उम्र", "कीमत",
                 "क़ीमत", "नौकरी", "मस्जिद"}
# Common given names by gender (subject-agreement only, and only
# in sentence-initial subject position).
_HI_MASC_NAMES = {"राम", "श्याम", "मोहन", "सोहन", "अर्जुन",
                  "कृष्ण", "राहुल", "अमित", "राज", "विजय",
                  "सुरेश", "रमेश", "महेश", "दिनेश", "राजेश",
                  "मुकेश", "अनिल", "सुनील", "संजय", "अजय",
                  "विक्रम", "रोहित", "सचिन", "गौरव", "निखिल",
                  "आदित्य", "कबीर", "अहमद", "मोहम्मद", "अली",
                  "हसन", "इमरान", "सलमान", "अर्जुन", "वरुण",
                  "करण", "अरुण", "तरुण", "मनोज", "पंकज"}
_HI_FEM_NAMES = {"सीता", "गीता", "राधा", "मीरा", "प्रिया",
                 "अनीता", "सुनीता", "पूजा", "नेहा", "स्नेहा",
                 "रेखा", "उषा", "आशा", "लता", "ममता", "सरिता",
                 "रानी", "लक्ष्मी", "पार्वती", "दुर्गा",
                 "फातिमा", "आयशा", "किरण", "शालिनी", "दिव्या",
                 "पायल", "काजल", "रिया", "सानिया", "प्रेरणा"}
# -आ adjectives inflect for gender (अच्छा/अच्छी); invariant
# adjectives (सुंदर/कठिन/गरम) are deliberately absent.
_HI_ADJ_PAIRS = {"अच्छा": "अच्छी", "बड़ा": "बड़ी", "छोटा": "छोटी",
                 "नया": "नई", "पुराना": "पुरानी", "लंबा": "लंबी",
                 "मोटा": "मोटी", "पतला": "पतली", "सस्ता": "सस्ती",
                 "महँगा": "महँगी", "महंगा": "महंगी",
                 "काला": "काली", "गोरा": "गोरी", "मीठा": "मीठी",
                 "खट्टा": "खट्टी", "ठंडा": "ठंडी", "भरा": "भरी",
                 "खुला": "खुली", "गंदा": "गंदी", "धीमा": "धीमी",
                 "ऊँचा": "ऊँची", "नीचा": "नीची", "गहरा": "गहरी",
                 "हल्का": "हल्की", "कच्चा": "कच्ची",
                 "पक्का": "पक्की", "सच्चा": "सच्ची",
                 "झूठा": "झूठी", "पहला": "पहली",
                 "दूसरा": "दूसरी", "तीसरा": "तीसरी",
                 "अपना": "अपनी", "मेरा": "मेरी",
                 "तुम्हारा": "तुम्हारी", "उसका": "उसकी",
                 "इसका": "इसकी", "आपका": "आपकी",
                 "हमारा": "हमारी", "किसका": "किसकी",
                 "जिसका": "जिसकी", "तेरा": "तेरी"}
_HI_ADJ_FEM = {v: k for k, v in _HI_ADJ_PAIRS.items()}
# Habitual verb stems: stem+ता/ती/ते.
_HI_VERB_STEMS = ("जा", "आ", "खा", "पी", "कर", "पढ़", "लिख",
                  "खेल", "देख", "सुन", "बोल", "रह", "सो", "उठ",
                  "बैठ", "दौड़", "हँस", "हंस", "रो", "चल", "भाग",
                  "बना", "खरीद", "बेच", "दे", "ले", "चाह", "जान",
                  "समझ", "सोच", "मिल", "रख", "धो", "पहन", "नहा",
                  "गिन", "तैर", "कूद", "नाच", "गा", "बजा", "रुक",
                  "पहुँच", "लौट", "घूम", "फिर", "तोड़", "जोड़",
                  "छोड़", "पकड़", "भूल", "हो", "सीख", "सिखा",
                  "पका", "काट", "पीट", "मार", "जीत", "हार",
                  "चढ़", "उतर", "गिर", "बढ़", "घट", "माँग")
_HI_HAB_M = {s + "ता" for s in _HI_VERB_STEMS}
_HI_HAB_F = {s + "ती" for s in _HI_VERB_STEMS}
_HI_HAB_P = {s + "ते" for s in _HI_VERB_STEMS}
# Singular perfective pairs (masc, fem); plural/honorific forms
# (गए/आए) are never flagged against a singular subject.
_HI_PERF_PAIRS = {"गया": "गई", "आया": "आई", "बैठा": "बैठी",
                  "उठा": "उठी", "सोया": "सोई", "हँसा": "हँसी",
                  "रोया": "रोई", "भागा": "भागी", "पहुँचा": "पहुँची",
                  "चला": "चली", "रुका": "रुकी", "हुआ": "हुई",
                  "था": "थी", "रहा": "रही", "खड़ा": "खड़ी",
                  "लौटा": "लौटी", "गिरा": "गिरी", "चढ़ा": "चढ़ी",
                  "उतरा": "उतरी", "बढ़ा": "बढ़ी", "तैरा": "तैरी"}
_HI_PERF_F = {v: k for k, v in _HI_PERF_PAIRS.items()}
# Transitive perfectives that require ने with a past subject.
_HI_TRANS_PERF = {"खाया", "खाई", "खाए", "पढ़ा", "पढ़ी", "पढ़े",
                  "लिखा", "लिखी", "लिखे", "देखा", "देखी", "देखे",
                  "किया", "की", "किए", "बनाया", "बनाई", "बनाए",
                  "खरीदा", "खरीदी", "बेचा", "बेची", "दिया", "दी",
                  "दिए", "लिया", "ली", "लिए", "कहा", "कही",
                  "सुना", "सुनी", "पिया", "पी", "धोया", "धोई",
                  "पहना", "पहनी", "रखा", "रखी", "तोड़ा",
                  "तोड़ी", "जोड़ा", "जोड़ी", "छोड़ा", "छोड़ी",
                  "पकड़ा", "पकड़ी", "गाया", "गाई", "बजाया",
                  "चलाया", "उठाया", "गिराया", "बुलाया", "भेजा",
                  "भेजी", "माँगा", "माँगी", "चाहा", "चाही",
                  "खेला", "खेली", "काटा", "काटी", "मारा",
                  "मारी", "पीटा", "पीटी", "गिना", "गिनी",
                  "पकाया", "पकाई", "सिखाया", "सिखाई", "बताया",
                  "बताई", "दिखाया", "दिखाई", "पढ़ाया", "पढ़ाई"}
# Intransitive perfectives that forbid ने.
_HI_INTRANS_PERF = set(_HI_PERF_PAIRS) | set(_HI_PERF_F) | {
    "गए", "आए", "बैठे", "उठे", "सोए", "हँसे", "रोए", "भागे",
    "पहुँचे", "चले", "रुके", "हुए", "थे", "रहे", "लौटे", "गिरे"}
_HI_ERGATIVE = {"मैंने": "मैं", "उसने": "वह", "इसने": "यह",
                "तुमने": "तुम", "हमने": "हम", "आपने": "आप",
                "किसने": "कौन", "जिसने": "जो", "तूने": "तू",
                "उन्होंने": "वे", "इन्होंने": "ये"}
_HI_PRON_NE = {"मैं": "मैंने", "वह": "उसने", "यह": "इसने",
               "तुम": "तुमने", "हम": "हमने", "आप": "आपने",
               "तू": "तूने", "कौन": "किसने", "जो": "जिसने",
               "वे": "उन्होंने", "ये": "इन्होंने"}
_HI_DATIVE = {"मुझे", "तुम्हें", "उसे", "इसे", "हमें", "आपको",
              "उन्हें", "इन्हें", "तुझे", "किसे", "जिसे"}
# Masc -आ nouns whose oblique/plural form ends -ए (लड़का->लड़के).
# Kinship/title -आ nouns (राजा/पिता/चाचा/नेता) never change and
# are deliberately absent.
_HI_OBLIQUE = {"लड़का": "लड़के", "बच्चा": "बच्चे", "बेटा": "बेटे",
               "घोड़ा": "घोड़े", "कुत्ता": "कुत्ते", "कमरा": "कमरे",
               "दरवाज़ा": "दरवाज़े", "दरवाजा": "दरवाजे",
               "केला": "केले", "संतरा": "संतरे", "कपड़ा": "कपड़े",
               "जूता": "जूते", "रास्ता": "रास्ते", "पैसा": "पैसे",
               "महीना": "महीने", "हफ़्ता": "हफ़्ते",
               "हफ्ता": "हफ्ते", "खाना": "खाने", "नाश्ता": "नाश्ते",
               "पंखा": "पंखे", "चश्मा": "चश्मे", "शीशा": "शीशे",
               "पत्ता": "पत्ते", "अंडा": "अंडे", "गन्ना": "गन्ने",
               "ताला": "ताले", "झूला": "झूले", "मेला": "मेले"}
_HI_VARIANT_FIXES = {  # older/colloquial -> standard (warning)
    "क्यूंकि": "क्योंकि", "क्यूँकि": "क्योंकि", "इसलिये": "इसलिए",
    "चाहिये": "चाहिए", "लीजिये": "लीजिए", "कीजिये": "कीजिए",
    "दीजिये": "दीजिए", "जायेगा": "जाएगा", "आयेगा": "आएगा",
    "गये": "गए", "हुये": "हुए", "नयी": "नई", "गयी": "गई",
    # Nukta dropped (2026-12-22 teaching round): the non-nukta
    # spellings are not standard words, so warning is safe.
    "बडा": "बड़ा", "बडी": "बड़ी", "बडे": "बड़े", "लडका": "लड़का",
    "लडकी": "लड़की", "लडके": "लड़के", "पढना": "पढ़ना",
    "पढता": "पढ़ता", "पढती": "पढ़ती", "पढते": "पढ़ते",
    "पढा": "पढ़ा", "पढी": "पढ़ी", "पढाई": "पढ़ाई",
    "खडा": "खड़ा", "खडी": "खड़ी", "थोडा": "थोड़ा",
    "थोडी": "थोड़ी", "घोडा": "घोड़ा", "कपडा": "कपड़ा",
    "पेड": "पेड़", "सडक": "सड़क", "लडाई": "लड़ाई",
    "बढना": "बढ़ना", "चढना": "चढ़ना", "गाडी": "गाड़ी",
    "साडी": "साड़ी", "बुढा": "बूढ़ा", "बुढी": "बूढ़ी",
    "छोडना": "छोड़ना", "तोडना": "तोड़ना", "जोडना": "जोड़ना",
    "पकडना": "पकड़ना", "दौडना": "दौड़ना", "उडना": "उड़ना",
    "कुडता": "कुर्ता", "झगडा": "झगड़ा", "टुकडा": "टुकड़ा",
    # Chandrabindu written as anusvara (standard is ँ).
    "गांव": "गाँव", "चांद": "चाँद", "हां": "हाँ", "कहां": "कहाँ",
    "वहां": "वहाँ", "यहां": "यहाँ", "आंख": "आँख", "मुंह": "मुँह",
    "पांच": "पाँच", "सांप": "साँप", "हंसना": "हँसना",
    "हसना": "हँसना", "कांपना": "काँपना", "बांस": "बाँस",
    "फांसी": "फाँसी", "आंधी": "आँधी", "चांदी": "चाँदी",
    # Common matra/spelling errors with one standard form.
    "परिक्षा": "परीक्षा", "विद्यार्थि": "विद्यार्थी",
    "क्योकि": "क्योंकि", "क्योंकी": "क्योंकि", "बिमारी": "बीमारी",
    "पुजा": "पूजा", "सुरज": "सूरज", "अछा": "अच्छा",
    "अछी": "अच्छी", "अछे": "अच्छे", "सचा": "सच्चा",
    "किताबे": "किताबें", "लडकियां": "लड़कियाँ",
    "धनयवाद": "धन्यवाद", "सवागत": "स्वागत", "परनाम": "प्रणाम",
    "आर्शीवाद": "आशीर्वाद", "दिवार": "दीवार", "बजार": "बाज़ार",
    "स्कुल": "स्कूल", "कालेज": "कॉलेज", "डाक्टर": "डॉक्टर",
    "हस्पताल": "अस्पताल", "परीवार": "परिवार",
    "जीवनि": "जीवनी", "कहानीया": "कहानियाँ",
    # 2026-12-23a: क्ष/ज्ञ/शृ conjuncts written as heard,
    # स्वास्थ्य/उज्ज्वल/कवयित्री classes. One standard form.
    "छमा": "क्षमा", "ग्यान": "ज्ञान", "श्रृंगार": "शृंगार",
    "स्वास्थ": "स्वास्थ्य", "उज्वल": "उज्ज्वल",
    "कवियत्री": "कवयित्री", "उदेश्य": "उद्देश्य",
    "दृष्टी": "दृष्टि", "सृष्टी": "सृष्टि", "बृक्ष": "वृक्ष",
    "ऋषी": "ऋषि", "श्रीमति": "श्रीमती", "अंर्तगत": "अंतर्गत",
}
_HI_POSTPOSITIONS = ("में", "को", "से", "पर", "का", "की", "के",
                     "ने", "तक", "लिए")


def _hi_grammar_issues(text, tokens):
    """Hindi slot rules (warning severity throughout): standard
    variants, joined postposition, gender/number agreement
    (subject noun/name + verb/adjective, possessive, का/की),
    pronoun-auxiliary agreement, ने with transitive perfectives
    only, oblique -आ nouns, कि/की, और/ओर, अपना, comparative
    से. Subject = sentence-initial noun/name/pronoun only, so an
    object noun (सीता खाना खाती है) never drives agreement."""
    issues = []
    hi = [(w, st, en) for w, st, en, lang in tokens if lang == "hi"]
    words = [w for w, _s, _e in hi]
    # Sentence index per token (gap punctuation ।.?! resets).
    sent = []
    cur = 0
    prev_end = 0
    for _w, st, en in hi:
        if any(c in text[prev_end:st] for c in "।.?!"):
            cur += 1
        sent.append(cur)
        prev_end = en

    def same_sent(i, j):
        return 0 <= j < len(words) and sent[i] == sent[j]

    def sent_words(i):
        return [words[j] for j in range(len(words))
                if sent[j] == sent[i]]

    def subject_gender(i):
        """Gender of the sentence-initial subject before token i:
        first gendered noun/name within the first three tokens
        (वह लड़की..., मेरी बहन..., सीता...), else None."""
        idx = [j for j in range(i) if sent[j] == sent[i]][:4]
        for n, j in enumerate(idx):
            if words[j] in _HI_FEM_NOUNS | _HI_FEM_NAMES or \
                    words[j] in _HI_MASC_NOUNS | _HI_MASC_NAMES:
                # राम की बहन: head noun after का/की/के wins.
                if n + 2 < len(idx) and \
                        words[idx[n + 1]] in ("का", "की", "के") \
                        and (words[idx[n + 2]] in
                             _HI_FEM_NOUNS | _HI_FEM_NAMES
                             or words[idx[n + 2]] in
                             _HI_MASC_NOUNS | _HI_MASC_NAMES):
                    head = words[idx[n + 2]]
                    return "f" if head in \
                        _HI_FEM_NOUNS | _HI_FEM_NAMES else "m"
                return "f" if words[j] in \
                    _HI_FEM_NOUNS | _HI_FEM_NAMES else "m"
            if words[j] in ("ने", "को", "से", "में", "पर"):
                return None
        return None

    def subject_pronoun(i):
        idx = [j for j in range(i) if sent[j] == sent[i]][:2]
        for j in idx:
            if words[j] in ("मैं", "हम", "तुम", "आप", "वह", "यह",
                            "वे", "ये", "तू"):
                return words[j]
        return None

    def add(st, en, word, fix, why):
        issues.append(_issue(st, en, word, "grammar", "hi",
                             [fix], severity="warning",
                             explanation=why))

    for i, (w, st, en) in enumerate(hi):
        prev = words[i - 1] if same_sent(i, i - 1) else ""
        prev2 = words[i - 2] if same_sent(i, i - 2) else ""
        nxt = words[i + 1] if same_sent(i, i + 1) else ""
        nxt2 = words[i + 2] if same_sent(i, i + 2) else ""
        sw = sent_words(i)
        fix = None
        why = ""
        span = (st, en, w)
        if w in _HI_VARIANT_FIXES:
            fix, why = _HI_VARIANT_FIXES[w], \
                "प्रामाणिक वर्तनी यह है (मानक हिन्दी)।"
        elif len(w) >= 4 and w not in HI_COMMON:
            # Joined postposition: घरमें -> घर में, स्कूलको -> स्कूल को.
            # Stem must be a known noun-ish word to avoid flagging
            # correct joined forms (उसमें/इसमें/जिसमें are standard).
            if w not in ("उसमें", "इसमें", "जिसमें", "किसमें",
                         "उसको", "इसको", "जिसको", "किसको",
                         "उससे", "इससे", "उसपर", "इसपर"):
                for post in ("में", "को", "से", "पर"):
                    if w.endswith(post) and len(w) >= len(post) + 2:
                        stem = w[: -len(post)]
                        if stem in _HI_MASC_NOUNS | _HI_FEM_NOUNS:
                            fix = stem + " " + post
                            why = "परसर्ग अलग लिखा जाता है।"
                        break
        # हंस (swan) vs हँस (laugh): verb context only.
        if fix is None and w == "हंस" and nxt in (
                "रहा", "रही", "रहे", "पड़ा", "पड़ी", "कर"):
            fix, why = "हँस", "हँसना में चंद्रबिंदु आता है।"
        # Pronoun + separate ने -> joined ergative (वह ने -> उसने).
        if fix is None and w == "ने" and prev in _HI_PRON_NE:
            span = (hi[i - 1][1], en, prev + " " + w)
            fix, why = _HI_PRON_NE[prev], \
                "सर्वनाम के साथ ने जुड़कर लिखा जाता है।"
        # Dative pronoun + को is double marking (मुझे को -> मुझे).
        if fix is None and w == "को" and prev in _HI_DATIVE:
            span = (hi[i - 1][1], en, prev + " " + w)
            fix, why = prev, "मुझे/उसे के साथ को नहीं लगता।"
        # Ergative + intransitive perfective: मैंने घर गया -> मैं.
        # Skip when a transitive perfective/conjunctive justifies ने
        # (उसने खाना खाकर स्कूल गया).
        if fix is None and (w in _HI_ERGATIVE or
                            (w == "ने" and prev and
                             prev not in _HI_PRON_NE)):
            rest = [words[j] for j in range(i + 1, len(words))
                    if sent[j] == sent[i]]
            if rest and rest[-1] in _HI_INTRANS_PERF | {"है", "हैं"} \
                    and any(x in _HI_INTRANS_PERF for x in rest) \
                    and not any(x in _HI_TRANS_PERF for x in rest) \
                    and not any(len(x) > 3 and x.endswith("कर")
                                for x in rest):
                if w in _HI_ERGATIVE:
                    fix, why = _HI_ERGATIVE[w], \
                        "अकर्मक क्रिया (गया/आया) के साथ ने नहीं लगता।"
                else:
                    span = (hi[i - 1][1], en, prev + " " + w)
                    fix, why = prev, \
                        "अकर्मक क्रिया (गया/आया) के साथ ने नहीं लगता।"
        # Missing ने: मैं खाना खाया -> मैंने खाना खाया. Sentence-
        # initial subject, object between, transitive perfective,
        # no ने anywhere in the sentence.
        if fix is None and w in _HI_TRANS_PERF and "ने" not in sw \
                and "कि" not in sw \
                and not any(x in _HI_ERGATIVE for x in sw) \
                and not (w in ("की", "दी", "ली", "पी") and nxt
                         not in ("है", "हैं", "था", "थी", "")) \
                and not (w == "लिए" and prev in (
                    "मेरे", "तुम्हारे", "उसके", "इसके", "हमारे",
                    "आपके", "किसके", "जिसके", "उनके", "इनके")):
            idx = [j for j in range(i) if sent[j] == sent[i]]
            if idx and len(idx) >= 2 and nxt not in (
                    "गया", "गई", "गए") and not (
                    words[idx[0]] in ("यह", "वह", "ये", "वे")
                    and len(idx) >= 2 and words[idx[1]] in
                    _HI_MASC_NOUNS | _HI_FEM_NOUNS):
                subj = words[idx[0]]
                if subj in ("मैं", "तुम", "हम", "आप", "वह", "यह",
                            "वे", "ये", "तू"):
                    j0 = idx[0]
                    span = (hi[j0][1], hi[j0][2], subj)
                    fix, why = _HI_PRON_NE[subj], \
                        "भूतकाल की सकर्मक क्रिया के साथ ने लगता है।"
                elif subj in _HI_MASC_NAMES | _HI_FEM_NAMES | {
                        "लड़का", "लड़की", "बच्चा", "बच्ची", "आदमी",
                        "औरत", "महिला", "छात्र", "छात्रा", "शिक्षक",
                        "अध्यापक", "किसान", "मज़दूर", "डॉक्टर",
                        "दोस्त", "भाई", "बहन", "बेटा", "बेटी"}:
                    j0 = idx[0]
                    span = (hi[j0][1], hi[j0][2], subj)
                    fix, why = subj + " ने", \
                        "भूतकाल की सकर्मक क्रिया के साथ ने लगता है।"
        # Oblique -आ noun before postposition (लड़का ने -> लड़के ने)
        # and after a number (दो लड़का -> दो लड़के).
        if fix is None and w in _HI_OBLIQUE and (
                nxt in _HI_POSTPOSITIONS or prev in (
                    "दो", "तीन", "चार", "पाँच", "पांच", "छह",
                    "सात", "आठ", "नौ", "दस", "कई", "बहुत",
                    "कितने")):
            fix, why = _HI_OBLIQUE[w], \
                "परसर्ग/संख्या से पहले पुल्लिंग -आ संज्ञा -ए हो जाती है।"
        # का/की/के agreement with the following noun.
        if fix is None and w == "का" and nxt in _HI_FEM_NOUNS:
            fix, why = "की", "संबंधवाचक शब्द संज्ञा के लिंग के अनुसार बदलता है।"
        if fix is None and w == "की" and nxt in _HI_MASC_NOUNS \
                and prev not in ("कहा", "बोला", "सोचा", "माना",
                                 "सुना", "लिखा", "बताया", "पूछा",
                                 "देखा", "है"):
            fix, why = "का", "संबंधवाचक शब्द संज्ञा के लिंग के अनुसार बदलता है।"
        if fix is None and w == "के" and nxt in _HI_FEM_NOUNS \
                and prev not in ("लड़कों", "बच्चों", "लोगों",
                                 "छात्रों", "घरों", "किताबों"):
            fix, why = "की", "स्त्रीलिंग संज्ञा से पहले की आता है।"
        # Honorific kin (पिता/दादा/मामा...) take oblique मेरे/उसके,
        # never feminine मेरी/उसकी. मेरा पिता stays unflagged.
        if fix is None and nxt in (
                "पिता", "दादा", "नाना", "मामा", "चाचा", "ताऊ",
                "फूफा", "जीजा", "ससुर") and w in (
                "मेरी", "तेरी", "उसकी", "इसकी", "आपकी",
                "हमारी", "तुम्हारी", "किसकी", "जिसकी", "अपनी"):
            fix = {"मेरी": "मेरे", "तेरी": "तेरे",
                   "उसकी": "उसके", "इसकी": "इसके",
                   "आपकी": "आपके", "हमारी": "हमारे",
                   "तुम्हारी": "तुम्हारे", "किसकी": "किसके",
                   "जिसकी": "जिसके", "अपनी": "अपने"}[w]
            why = "बड़ों के लिए मेरे/उसके जैसा सम्मानजनक रूप आता है।"
        # Feminine plural noun: उसका किताबें -> उसकी किताबें.
        if fix is None and w in _HI_ADJ_PAIRS and nxt in (
                "किताबें", "लड़कियाँ", "गाड़ियाँ", "कहानियाँ",
                "बातें", "रातें", "औरतें", "महिलाएँ", "बेटियाँ",
                "बहनें", "कविताएँ", "तस्वीरें", "खिड़कियाँ",
                "दुकानें", "समस्याएँ", "ख़बरें", "खबरें"):
            fix, why = _HI_ADJ_PAIRS[w], \
                "स्त्रीलिंग बहुवचन संज्ञा से पहले स्त्रीलिंग रूप आता है।"
        # Attributive adjective/possessive + noun gender.
        if fix is None and w in _HI_ADJ_PAIRS and nxt in _HI_FEM_NOUNS:
            fix, why = _HI_ADJ_PAIRS[w], \
                "विशेषण संज्ञा के लिंग के अनुसार बदलता है।"
        if fix is None and w in _HI_ADJ_FEM and nxt in _HI_MASC_NOUNS:
            fix, why = _HI_ADJ_FEM[w], \
                "विशेषण संज्ञा के लिंग के अनुसार बदलता है।"
        # Predicate adjective: लड़की बहुत अच्छा है -> अच्छी.
        if fix is None and w in _HI_ADJ_PAIRS and nxt in (
                "है", "हैं", "था", "थी", "होगा", "होगी") \
                and subject_gender(i) == "f":
            fix, why = _HI_ADJ_PAIRS[w], \
                "विशेषण कर्ता के लिंग के अनुसार बदलता है।"
        if fix is None and w in _HI_ADJ_FEM and nxt in (
                "है", "हैं", "था", "थी", "होगा", "होगी") \
                and subject_gender(i) == "m":
            fix, why = _HI_ADJ_FEM[w], \
                "विशेषण कर्ता के लिंग के अनुसार बदलता है।"
        # Subject-verb gender: habitual -ता/-ती and perfective
        # गया/गई against a sentence-initial subject.
        if fix is None and (w in _HI_HAB_M or w in _HI_PERF_PAIRS) \
                and subject_gender(i) == "f" \
                and subject_pronoun(i) is None:
            fix = (_HI_HAB_F and w[:-1] + "ी") if w in _HI_HAB_M \
                else _HI_PERF_PAIRS[w]
            why = "स्त्रीलिंग कर्ता के साथ क्रिया भी स्त्रीलिंग होती है।"
        if fix is None and (w in _HI_HAB_F or w in _HI_PERF_F) \
                and subject_gender(i) == "m" \
                and subject_pronoun(i) is None:
            fix = (w[:-1] + "ा") if w in _HI_HAB_F \
                else _HI_PERF_F[w]
            why = "पुल्लिंग कर्ता के साथ क्रिया भी पुल्लिंग होती है।"
        # Honorific subject: पिताजी आया -> आए, पिताजी करता है ->
        # करते हैं.
        if fix is None and prev in ("पिताजी", "माताजी", "दादाजी",
                                   "दादीजी", "नानाजी", "गुरुजी",
                                   "चाचाजी", "मामाजी") or (
                fix is None and prev2 in (
                    "पिताजी", "माताजी", "दादाजी", "गुरुजी")):
            hon = {"आया": "आए", "गया": "गए", "बैठा": "बैठे",
                   "उठा": "उठे", "सोया": "सोए", "रहा": "रहे"}
            if w in hon and (prev in ("पिताजी", "माताजी",
                                      "दादाजी", "दादीजी",
                                      "नानाजी", "गुरुजी",
                                      "चाचाजी", "मामाजी")
                             or prev2 in ("पिताजी", "माताजी",
                                          "दादाजी", "गुरुजी")):
                fix, why = hon[w], \
                    "आदरसूचक कर्ता के साथ बहुवचन क्रिया आती है।"
        # Pronoun + habitual/continuous ending + auxiliary.
        # तुम जाता है -> तुम जाते हो; हम जाता हूँ -> हम जाते हैं;
        # मैं जाता है -> मैं जाता हूँ; लड़के खेल रहा है -> रहे हैं.
        if fix is None and nxt in ("है", "हैं", "हूँ", "हो") and (
                w in _HI_HAB_M | _HI_HAB_F | _HI_HAB_P or
                w in ("रहा", "रही", "रहे")) and not (
                # चाहता है कि तुम जाते हो: subjunctive
                # rule (2026-12-23f) owns this slot.
                "कि" in sw and any(x in sw for x in (
                    "चाहता", "चाहती", "चाहते"))):
            pron = subject_pronoun(i)
            stem = w[:-1] if w in _HI_HAB_M | _HI_HAB_F | \
                _HI_HAB_P else None
            want = None  # (verb form, auxiliary)
            if pron == "मैं" and nxt != "हूँ":
                want = (w if w not in _HI_HAB_P else stem + "ा",
                        "हूँ")
            elif pron in ("हम", "आप", "वे", "ये") and (
                    w not in _HI_HAB_P and w != "रहे"
                    or nxt != "हैं"):
                want = ((stem + "े") if stem else "रहे", "हैं")
            elif pron == "तुम" and (w not in _HI_HAB_P
                                    and w != "रहे" or nxt != "हो"):
                want = ((stem + "े") if stem else "रहे", "हो")
            elif pron in ("वह", "यह") and nxt in ("हूँ", "हो"):
                want = (w, "है")
            elif pron is None and prev in (
                    "लड़के", "बच्चे", "लोग", "छात्र", "मज़दूर") \
                    or (pron is None and any(
                        x in ("लड़के", "बच्चे", "लोग")
                        for x in sw[:3])):
                if w != "रहे" and w not in _HI_HAB_P \
                        or nxt != "हैं":
                    want = ((stem + "े") if stem else "रहे", "हैं")
            if want and want != (w, nxt):
                span = (st, hi[i + 1][2], w + " " + nxt)
                fix, why = want[0] + " " + want[1], \
                    "कर्ता के अनुसार क्रिया और सहायक क्रिया बदलती है।"
        # है/हैं number agreement (narrow, unambiguous slots).
        if fix is None and w == "है" and any(
                x in ("वे", "ये", "लोग", "लड़के", "बच्चे",
                      "किताबें", "लड़कियाँ") for x in sw):
            fix, why = "हैं", "बहुवचन के साथ हैं आता है।"
        if fix is None and w == "हैं" and "और" not in sw and (
                "नाम" in sw[:3] or prev2 == "एक" or
                (prev in _HI_MASC_NOUNS | _HI_FEM_NOUNS and
                 prev not in ("लोग",) and
                 not any(x in ("आप", "वे", "ये", "लोग", "हम",
                                "पिताजी", "माताजी")
                         for x in sw))):
            fix, why = "है", "एकवचन के साथ है आता है।"
        if fix is None and w == "हैं" and "मैं" in sw \
                and not any(x in ("हम", "वे", "ये", "लोग", "आप")
                            for x in sw):
            fix, why = "हूँ", "मैं के साथ हूँ आता है।"
        # कि (that) vs की (possessive): कहा की -> कहा कि,
        # पता है की -> पता है कि.
        if fix is None and w == "की" and (
                prev in ("कहा", "बोला", "सोचा", "माना", "सुना",
                         "लिखा", "बताया", "पूछा", "देखा") or
                (prev == "है" and prev2 in (
                    "पता", "मालूम", "याद", "ख़बर", "खबर"))):
            fix, why = "कि", "वाक्य जोड़ने के लिए कि आता है, की नहीं।"
        # और (and) vs ओर (direction): घर की और गया -> की ओर;
        # राम ओर श्याम -> राम और श्याम.
        if fix is None and w == "और" and prev in ("की", "के") \
                and nxt in ("गया", "गई", "आया", "आई", "बढ़ा",
                            "चला", "देखा", "मुड़ा", "भागा"):
            fix, why = "ओर", "दिशा के लिए ओर आता है।"
        if fix is None and w == "ओर" and prev and nxt and \
                prev not in ("की", "के", "मेरी", "तेरी", "उसकी",
                             "इसकी", "दूसरी", "इस", "उस", "किस",
                             "जिस", "एक", "हर", "चारों", "दोनों",
                             "अपनी", "हमारी", "तुम्हारी", "आपकी") \
                and nxt not in _HI_POSTPOSITIONS:
            fix, why = "और", "दो शब्द जोड़ने के लिए और आता है।"
        # Reflexive अपना: मैं मेरा काम करता हूँ -> मैं अपना काम.
        if fix is None and w in ("मेरा", "मेरी", "हमारा",
                                 "हमारी", "तुम्हारा", "तुम्हारी",
                                 "आपका", "आपकी") and nxt:
            pron = subject_pronoun(i)
            own = {"मैं": ("मेरा", "मेरी"), "हम": ("हमारा",
                   "हमारी"), "तुम": ("तुम्हारा", "तुम्हारी"),
                   "आप": ("आपका", "आपकी")}
            if pron in own and w in own[pron] and any(
                    x in _HI_HAB_M | _HI_HAB_F | _HI_HAB_P
                    or x.endswith(("ूँगा", "ूँगी", "ोगे", "ेंगे",
                                   "ेगा", "ेगी"))
                    or x in ("करो", "बताओ", "देखो", "सुनो",
                             "पढ़ो", "लिखो", "खेलो", "खाओ",
                             "पियो", "जाओ", "आओ", "बैठो",
                             "उठो", "रखो", "बनाओ", "सीखो",
                             "समझो", "सोचो", "मिलो", "चलो",
                             "दौड़ो", "गाओ", "नाचो", "खरीदो",
                             "बेचो", "पहनो", "खोलो", "करिए",
                             "बताइए", "देखिए", "सुनिए")
                    for x in sw):
                fix, why = ("अपनी" if w.endswith("ी")
                            else "अपना"), \
                    "अपने काम/चीज़ के लिए अपना आता है।"
        # Comparative: राम श्याम को बड़ा है -> श्याम से बड़ा.
        if fix is None and w == "को" and nxt in (
                "बड़ा", "बड़ी", "छोटा", "छोटी", "अच्छा", "अच्छी",
                "लंबा", "लंबी", "ऊँचा", "ऊँची", "मोटा", "मोटी",
                "तेज़", "धीमा", "धीमी") and nxt2 in (
                "है", "हैं", "था", "थी"):
            fix, why = "से", "तुलना में से आता है, को नहीं।"
        # Surface noun + में + रखा/रखी -> पर; city + पर + रहता -> में.
        if fix is None and w == "में" and prev in (
                "मेज़", "मेज", "कुर्सी", "ज़मीन", "जमीन", "छत") \
                and nxt in ("रखा", "रखी", "रखे", "रखकर"):
            fix, why = "पर", "सतह के ऊपर के लिए पर आता है।"
        if fix is None and w == "पर" and prev in (
                "दिल्ली", "मुंबई", "मुम्बई", "कोलकाता", "चेन्नई",
                "बेंगलुरु", "हैदराबाद", "पुणे", "जयपुर", "लखनऊ",
                "पटना", "गाँव", "शहर", "ढाका") and nxt in (
                "रहता", "रहती", "रहते", "रहा", "रही", "रहे"):
            fix, why = "में", "शहर/गाँव में रहते हैं, पर नहीं।"
        # --- 2026-12-23a teaching round (hi fresh frames) ---
        _sent_idx = [j for j in range(len(words))
                     if sent[j] == sent[i]]
        _first = words[_sent_idx[0]] if _sent_idx else ""
        _before = [words[j] for j in _sent_idx if j < i]
        # Future agreement: sentence-initial pronoun + future
        # ending (मैं जाएगा -> जाऊँगा, आप आओगे -> आएँगे).
        # Gender of the original ending is preserved.
        if fix is None and _first in (
                "मैं", "हम", "तुम", "आप", "वह", "यह",
                "वे", "ये") and i > _sent_idx[0]:
            _fut = None
            for _end in ("ऊँगा", "ऊँगी", "एँगे", "एँगी",
                         "ओगे", "ओगी", "एगा", "एगी",
                         "ूँगा", "ूँगी", "ेंगे", "ेंगी",
                         "ोगे", "ोगी", "ेगा", "ेगी"):
                if w.endswith(_end) and len(w) > len(_end):
                    _fut = (w[:-len(_end)], _end)
                    break
            if _fut and _first in ("मैं", "हम", "तुम", "आप",
                                   "वह", "यह", "वे", "ये") \
                    and not any(x in ("ने", "को", "कि")
                                for x in _before):
                _stem, _end = _fut
                _fem = _end.endswith("गी")
                # Vowel-final stems (जा/खा/धो) take independent
                # vowel endings (जाएगा); consonant stems take
                # matra endings (करेगा, देगा from stem द).
                _vf = _stem.endswith(("ा", "ी", "ू", "ो", "े",
                                     "आ", "ई", "ऊ", "ए", "ओ"))
                _cls = {"मैं": "me", "हम": "pl", "आप": "pl",
                        "वे": "pl", "ये": "pl", "तुम": "tum",
                        "वह": "sg", "यह": "sg"}[_first]
                _want = {
                    ("me", True, False): "ऊँगा",
                    ("me", True, True): "ऊँगी",
                    ("me", False, False): "ूँगा",
                    ("me", False, True): "ूँगी",
                    ("pl", True, False): "एँगे",
                    ("pl", True, True): "एँगी",
                    ("pl", False, False): "ेंगे",
                    ("pl", False, True): "ेंगी",
                    ("tum", True, False): "ओगे",
                    ("tum", True, True): "ओगी",
                    ("tum", False, False): "ोगे",
                    ("tum", False, True): "ोगी",
                    ("sg", True, False): "एगा",
                    ("sg", True, True): "एगी",
                    ("sg", False, False): "ेगा",
                    ("sg", False, True): "ेगी",
                }[(_cls, _vf, _fem)]
                _form = _stem + _want
                # पी (stem प) and हो (stem ह) change shape.
                if _stem == "प":
                    _form = {("me", False): "पिऊँगा",
                             ("me", True): "पिऊँगी",
                             ("pl", False): "पिएँगे",
                             ("pl", True): "पिएँगी",
                             ("tum", False): "पियोगे",
                             ("tum", True): "पियोगी",
                             ("sg", False): "पिएगा",
                             ("sg", True): "पिएगी"}[(_cls, _fem)]
                elif _stem == "ह":
                    _form = {("me", False): "हूँगा",
                             ("me", True): "हूँगी",
                             ("pl", False): "होंगे",
                             ("pl", True): "होंगी",
                             ("tum", False): "होगे",
                             ("tum", True): "होगी",
                             ("sg", False): "होगा",
                             ("sg", True): "होगी"}[(_cls, _fem)]
                if _form != w:
                    fix, why = _form, \
                        "कर्ता के अनुसार भविष्य काल का रूप बदलता है।"
        # Imperative honorific: आप बैठो -> बैठिए,
        # तुम बैठिए -> बैठो (explicit verb pairs only).
        _imp = {"बैठो": "बैठिए", "जाओ": "जाइए", "आओ": "आइए",
                "करो": "कीजिए", "देखो": "देखिए",
                "सुनो": "सुनिए", "पढ़ो": "पढ़िए",
                "लिखो": "लिखिए", "खाओ": "खाइए",
                "पियो": "पीजिए", "खेलो": "खेलिए",
                "बताओ": "बताइए", "रखो": "रखिए",
                "बनाओ": "बनाइए", "सीखो": "सीखिए",
                "समझो": "समझिए", "सोचो": "सोचिए",
                "चलो": "चलिए", "दौड़ो": "दौड़िए",
                "गाओ": "गाइए", "नाचो": "नाचिए",
                "खरीदो": "खरीदिए", "बेचो": "बेचिए",
                "पहनो": "पहनिए", "खोलो": "खोलिए",
                "उठो": "उठिए", "मिलो": "मिलिए",
                "दो": "दीजिए", "लो": "लीजिए", "सोओ": "सोइए",
                "हँसो": "हँसिए", "रुको": "रुकिए",
                "भागो": "भागिए"}
        if fix is None and w in _imp and "आप" in _before \
                and "तुम" not in _before:
            fix, why = _imp[w], \
                "आप के साथ आदरसूचक रूप (बैठिए) आता है।"
        _imp_rev = {v: k for k, v in _imp.items()}
        if fix is None and w in _imp_rev and "तुम" in _before \
                and "आप" not in _before:
            fix, why = _imp_rev[w], \
                "तुम के साथ बैठो/जाओ रूप आता है।"
        # Experiencer: dative + feminine noun + masculine
        # verb (मुझे भूख लगा -> लगी, मुझे हिंदी आता -> आती,
        # उसे नौकरी मिला -> मिली).
        if fix is None and prev in _HI_FEM_NOUNS and any(
                x in _HI_DATIVE for x in _before):
            _exp = {"लगा": "लगी", "मिला": "मिली",
                    "आता": "आती", "हुआ": "हुई",
                    "रहा": "रही", "गया": "गई"}
            if w in _exp:
                fix, why = _exp[w], \
                    "स्त्रीलिंग संज्ञा के साथ क्रिया स्त्रीलिंग होती है।"
        # मैं/तुम/हम/आप/वह + infinitive + चाहिए -> dative
        # (मैं जाना चाहिए -> मुझे जाना चाहिए).
        if fix is None and w == "चाहिए" and prev in (
                "जाना", "करना", "पढ़ना", "खाना", "पीना",
                "देखना", "लिखना", "खेलना", "सोना", "उठना",
                "बैठना", "आना", "रहना", "सीखना", "बनाना",
                "खरीदना", "बेचना", "चलना", "दौड़ना") and \
                _first in ("मैं", "तुम", "हम", "आप", "वह",
                           "यह", "तू"):
            _dat = {"मैं": "मुझे", "तुम": "तुम्हें",
                    "हम": "हमें", "आप": "आपको", "वह": "उसे",
                    "यह": "इसे", "तू": "तुझे"}[_first]
            _j0 = _sent_idx[0]
            span = (hi[_j0][1], hi[_j0][2], _first)
            fix, why = _dat, \
                "चाहिए के साथ मुझे/तुम्हें आता है।"
        # Passive gender: subject noun + participle + गया/गई
        # (किताब पढ़ा गया -> पढ़ी गई; काम किया गई -> किया
        # गया). Subject = known noun in first three tokens.
        _part_pairs = {"पढ़ा": "पढ़ी", "लिखा": "लिखी",
                       "किया": "की", "बनाया": "बनाई",
                       "खरीदा": "खरीदी", "देखा": "देखी",
                       "दिया": "दी", "लिया": "ली",
                       "खाया": "खाई", "पिया": "पी",
                       "रखा": "रखी", "भेजा": "भेजी",
                       "बुलाया": "बुलाई", "खोला": "खोली",
                       "तोड़ा": "तोड़ी", "जोड़ा": "जोड़ी",
                       "छोड़ा": "छोड़ी", "पकड़ा": "पकड़ी",
                       "गाया": "गाई", "बजाया": "बजाई",
                       "चलाया": "चलाई", "उठाया": "उठाई",
                       "गिराया": "गिराई", "माँगा": "माँगी",
                       "चाहा": "चाही", "खेला": "खेली",
                       "काटा": "काटी", "मारा": "मारी",
                       "पहना": "पहनी", "धोया": "धोई",
                       "सुना": "सुनी", "कहा": "कही",
                       "बताया": "बताई", "दिखाया": "दिखाई",
                       "पढ़ाया": "पढ़ाई", "सिखाया": "सिखाई",
                       "पकाया": "पकाई", "बेचा": "बेची"}
        _part_rev = {v: k for k, v in _part_pairs.items()}
        if fix is None and nxt in ("गया", "गई") and \
                (w in _part_pairs or w in _part_rev):
            _subj_words = [words[j] for j in _sent_idx[:3]
                           if j < i]
            _sg = None
            for _x in _subj_words:
                if _x in _HI_FEM_NOUNS:
                    _sg = "f"
                elif _x in _HI_MASC_NOUNS:
                    _sg = "m"
            if _sg == "f" and w in _part_pairs and nxt == "गया":
                span = (st, hi[i + 1][2], w + " " + nxt)
                fix, why = _part_pairs[w] + " गई", \
                    "कर्मवाच्य में क्रिया कर्ता (कर्म) के लिंग से बदलती है।"
            elif _sg == "m" and w in _part_rev and nxt == "गई":
                span = (st, hi[i + 1][2], w + " " + nxt)
                fix, why = _part_rev[w] + " गया", \
                    "कर्मवाच्य में क्रिया कर्ता (कर्म) के लिंग से बदलती है।"
            elif _sg == "m" and w in _part_pairs and nxt == "गई":
                span = (st, hi[i + 1][2], w + " " + nxt)
                fix, why = w + " गया", \
                    "कर्मवाच्य में क्रिया कर्ता (कर्म) के लिंग से बदलती है।"
            elif _sg == "f" and w in _part_rev and nxt == "गया":
                span = (st, hi[i + 1][2], w + " " + nxt)
                fix, why = w + " गई", \
                    "कर्मवाच्य में क्रिया कर्ता (कर्म) के लिंग से बदलती है।"
        # वाला/वाली agreement with following noun.
        if fix is None and w in ("वाला", "वाले") and \
                nxt in _HI_FEM_NOUNS:
            fix, why = "वाली", \
                "स्त्रीलिंग संज्ञा से पहले वाली आता है।"
        if fix is None and w == "वाली" and \
                nxt in _HI_MASC_NOUNS:
            fix, why = "वाला", \
                "पुल्लिंग संज्ञा से पहले वाला आता है।"
        # हर/हरेक + oblique plural -> singular oblique
        # (हर लड़कों को -> हर लड़के को).
        if fix is None and prev in ("हर", "हरेक"):
            _har = {"लड़कों": "लड़के", "छात्रों": "छात्र",
                    "छात्रो": "छात्र", "बच्चों": "बच्चे",
                    "किताबों": "किताब", "घरों": "घर",
                    "लड़कियों": "लड़की", "महिलाओं": "महिला",
                    "शिक्षकों": "शिक्षक", "दिनों": "दिन",
                    "लोगों": "व्यक्ति", "गाँवों": "गाँव",
                    "शहरों": "शहर", "स्कूलों": "स्कूल"}
            if w in _har:
                fix, why = _har[w], \
                    "हर के बाद एकवचन आता है।"
        # दोनों/तीनों/चारों + singular noun -> plural
        # (दोनों लड़का -> लड़के, दोनों लड़की -> लड़कियाँ).
        if fix is None and prev in ("दोनों", "तीनों",
                                   "चारों", "पाँचों"):
            if w in _HI_OBLIQUE:
                fix, why = _HI_OBLIQUE[w], \
                    "दोनों के बाद बहुवचन आता है।"
            elif w in {"लड़की": "लड़कियाँ", "बेटी": "बेटियाँ",
                       "बहन": "बहनें", "किताब": "किताबें",
                       "बच्ची": "बच्चियाँ", "छात्रा": "छात्राएँ"}:
                fix, why = {"लड़की": "लड़कियाँ",
                            "बेटी": "बेटियाँ", "बहन": "बहनें",
                            "किताब": "किताबें",
                            "बच्ची": "बच्चियाँ",
                            "छात्रा": "छात्राएँ"}[w], \
                    "दोनों के बाद बहुवचन आता है।"
        # लिए/पास/साथ/बाद + को stacking -> drop को.
        if fix is None and w == "को" and prev in (
                "लिए", "पास", "साथ", "बाद", "पहले", "तरफ",
                "ओर", "बिना", "खिलाफ", "द्वारा"):
            span = (hi[i - 1][1], en, prev + " " + w)
            fix, why = prev, "परसर्ग के बाद को नहीं लगता।"
        # सा/सी agreement (बड़ी सा लड़की -> बड़ी सी लड़की;
        # बड़ा सी घर -> बड़ा सा घर).
        if fix is None and w == "सा" and (
                prev in _HI_ADJ_FEM or nxt in _HI_FEM_NOUNS):
            fix, why = "सी", "स्त्रीलिंग के साथ सी आता है।"
        if fix is None and w == "सी" and (
                prev in _HI_ADJ_PAIRS or nxt in _HI_MASC_NOUNS) \
                and prev not in ("जैसी", "ऐसी", "कैसी", "वैसी"):
            fix, why = "सा", "पुल्लिंग के साथ सा आता है।"
        # --- 2026-12-23b teaching round (hi fresh frames) ---
        _swords = [words[j] for j in _sent_idx]
        # Relative number agreement: जो + plural noun ...
        # वह/उसे -> वे/उन्हें; जो + singular noun ... वे/उन्हें
        # -> वह/उसे; जिन ... उसे -> उन्हें; जिस ... उन्हें -> उसे.
        if fix is None and _swords and _swords[0] in (
                "जो", "जिन", "जिस") and i > _sent_idx[0]:
            _plur_n = ("लड़कियाँ", "लड़के", "लोग", "बच्चे",
                       "छात्र", "छात्राएँ", "औरतें", "आदमी लोग",
                       "दोस्त", "किताबें", "लड़कियों", "लड़कों")
            _sing_n = ("लड़का", "लड़की", "आदमी", "औरत",
                       "बच्चा", "बच्ची", "छात्र", "छात्रा",
                       "दोस्त", "किताब", "घर", "गाँव")
            _head = _swords[1] if len(_swords) > 1 else ""
            if _swords[0] == "जिन" or _head in _plur_n:
                _rel = {"वह": "वे", "उसे": "उन्हें",
                        "यह": "ये", "इसे": "इन्हें"}.get(w)
            elif _swords[0] == "जिस" or _head in _sing_n:
                _rel = {"वे": "वह", "उन्हें": "उसे",
                        "ये": "यह", "इन्हें": "इसे"}.get(w)
            else:
                _rel = None
            # Only when the pronoun opens the correlative
            # clause (after a comma in the gap, or directly
            # after the relative verb) — a later independent
            # वह/वे referring elsewhere is not flagged.
            if _rel and ("," in text[hi[i - 1][2]:st]
                         or prev in ("था", "थी", "थे", "है",
                                     "हैं", "गया", "गई", "गए",
                                     "आया", "आई", "आए", "आईं",
                                     "दिया", "दी", "किया", "की")):
                fix, why = _rel, \
                    "जो के साथ संख्या का मेल होना चाहिए।"
        # चाहिए gender: feminine object + infinitive-ना +
        # चाहिए -> -नी (दवाई खाना चाहिए -> खानी चाहिए);
        # masculine object + -नी चाहिए -> -ना.
        _fem_obj = _HI_FEM_NOUNS | {"दवाई", "चिट्ठी", "रोटी",
                                    "सब्ज़ी", "कहानी", "किताब",
                                    "मेहनत", "पढ़ाई", "दवा"}
        if fix is None and nxt == "चाहिए" and prev and \
                w.endswith(("ना", "नी")) and len(w) > 2:
            if prev in _fem_obj and w.endswith("ना"):
                fix, why = w[:-2] + "नी", \
                    "स्त्रीलिंग कर्म के साथ -नी चाहिए आता है।"
            elif prev in _HI_MASC_NOUNS and w.endswith("नी"):
                fix, why = w[:-2] + "ना", \
                    "पुल्लिंग कर्म के साथ -ना चाहिए आता है।"
        # Compound-verb gender: ergative subject + object +
        # stem + दिया/दी/लिया/ली must match object gender
        # (चिट्ठी लिख दिया -> लिख दी; खाना खा ली -> खा लिया).
        if fix is None and w in ("दिया", "दी", "लिया", "ली") \
                and prev in ("लिख", "खा", "खोल", "पी", "पढ़",
                             "कर", "बना", "रख", "भेज", "खरीद",
                             "देख", "सुन", "बोल", "गा", "बजा",
                             "चल", "उठा", "गिरा", "पका", "काट",
                             "धो", "पहन", "सीख", "बेच") \
                and any(x.endswith("ने") for x in _before):
            _masc_obj = _HI_MASC_NOUNS | {"गाना", "पत्र",
                                          "काम", "खाना"}
            _obj = next((x for x in reversed(_before)
                         if x in _fem_obj
                         or x in _masc_obj), None)
            if _obj in _fem_obj and w in ("दिया", "लिया"):
                fix, why = {"दिया": "दी", "लिया": "ली"}[w], \
                    "स्त्रीलिंग कर्म के साथ दी/ली आता है।"
            elif _obj in _masc_obj and w in ("दी", "ली"):
                fix, why = {"दी": "दिया", "ली": "लिया"}[w], \
                    "पुल्लिंग कर्म के साथ दिया/लिया आता है।"
        if fix:
            add(span[0], span[1], span[2], fix, why)
    return issues


# Urdu grammar (Tier-1, conservative slot rules; warning only,
# accept-only, correct sentences must stay clean — probe-tested
# 2026-12-22). Runs only when the user selected Urdu: Arabic
# script is ambiguous (Arabic/Persian/Pashto share it), so
# unselected text is never grammar-flagged. Authored word lists
# (standard spellings, no copied text). Unknown words/names
# never trigger a rule: every rule needs a known slot word.
_UR_MASC_NOUNS = {"لڑکا", "بیٹا", "بھائی", "والد", "گھر", "اسکول",
                  "وقت", "کام", "دن", "پانی", "کھانا", "آدمی",
                  "دوست", "شہر", "ملک", "سال", "مہینہ", "بچہ",
                  "گھوڑا", "کتا", "کمرہ", "دروازہ", "کیلا",
                  "کپڑا", "جوتا", "راستہ", "پیسہ", "ہفتہ",
                  "استاد", "ڈاکٹر", "کسان", "دکاندار", "خط",
                  "سوال", "جواب", "نام", "گاؤں", "بازار", "کھیل",
                  "بستر", "ناشتہ", "پھل", "سیب", "آم", "دودھ",
                  "چاول", "آٹا", "نمک", "تیل", "درخت", "پھول",
                  "پتہ", "ہاتھ", "پاؤں", "سر", "منہ", "کان", "دل",
                  "جسم", "موسم", "سورج", "چاند", "تارا", "پہاڑ",
                  "سمندر", "جنگل", "میدان", "پل", "اسٹیشن",
                  "دفتر", "اسپتال", "مندر", "پنکھا", "چشمہ",
                  "شیشہ", "موبائل", "کمپیوٹر", "فون", "ریڈیو",
                  "کیمرہ", "مسئلہ", "قصہ", "ارادہ", "فائدہ",
                  "نقصان", "کھلونا", "دھاگا", "تھیلا", "ڈبہ",
                  "بستہ", "نقشہ", "صفحہ", "لمحہ", "حصہ", "رشتہ",
                  "وعدہ", "تحفہ", "تماشا", "اندازہ", "انڈا",
                  "گنا", "تالا", "جھولا", "میلہ", "ابو", "دادا",
                  "نانا", "چاچا", "ماموں", "بادشاہ", "وزیر",
                  "صدر", "شوہر", "مرد", "شاگرد", "مہمان",
                  "پڑوسی", "مزدور", "طالب", "علم", "کھانا"}
_UR_FEM_NOUNS = {"لڑکی", "بیٹی", "بہن", "ماں", "کتاب", "رات",
                 "بات", "زبان", "اردو", "گاڑی", "ندی", "عورت",
                 "دنیا", "زندگی", "کہانی", "نظم", "تصویر",
                 "کھڑکی", "دکان", "بچی", "طالبہ", "استانی",
                 "دادی", "نانی", "چاچی", "مامی", "پھوپھی",
                 "خالہ", "بیوی", "شادی", "موت", "نیند", "بھوک",
                 "پیاس", "گرمی", "سردی", "بارش", "ہوا", "دھوپ",
                 "مٹی", "زمین", "چھت", "دیوار", "کرسی", "میز",
                 "الماری", "چابی", "گھڑی", "سائیکل", "بس",
                 "ٹرین", "ناؤ", "کاپی", "قلم", "پنسل", "انگریزی",
                 "فلم", "امتحان", "کلاس", "سڑک", "گلی", "جھیل",
                 "چائے", "روٹی", "سبزی", "دال", "مٹھائی",
                 "چینی", "خبر", "مدد", "کوشش", "محنت", "کامیابی",
                 "خوشی", "آواز", "مسکراہٹ", "ہنسی", "آنکھ",
                 "ناک", "گردن", "کمر", "صبح", "شام", "دوپہر",
                 "قیمت", "نوکری", "مسجد", "طرح", "وجہ",
                 "جگہ", "دوا", "دعا", "غذا", "سزا", "فضا",
                 "بلی", "خاتون", "والدہ", "کمائی", "قیمتیں"}
# قیمتیں is plural; kept out of singular agreement by guards.
_UR_FEM_NOUNS.discard("قیمتیں")
_UR_MASC_NAMES = {"علی", "احمد", "حسن", "حسین", "عمر", "عثمان",
                  "بلال", "حمزہ", "عادل", "ساجد", "خالد", "طارق",
                  "ناصر", "اسلم", "اکرم", "ارشد", "فیصل", "شاہد",
                  "زاہد", "راشد", "ماجد", "سعید", "وحید", "فرید",
                  "جاوید", "پرویز", "انور", "اظہر", "عمران",
                  "سلمان", "عرفان", "رضوان", "شہزاد", "زید",
                  "یوسف", "ابراہیم", "اسماعیل", "محمد", "عبداللہ",
                  "اسد", "بابر", "کامران", "نعیم", "سلیم", "کریم",
                  "رحیم", "حکیم", "نذیر", "بشیر", "منیر", "ظفر",
                  "شبیر", "رفیق", "شفیق", "فاروق", "منصور",
                  "محمود", "رشید", "حمید", "مجید", "نوید",
                  "اکبر", "اصغر", "افضل", "اشرف", "اقبال"}
_UR_FEM_NAMES = {"فاطمہ", "عائشہ", "مریم", "زینب", "خدیجہ",
                 "آمنہ", "حفصہ", "سارہ", "ہاجرہ", "رقیہ",
                 "سکینہ", "نادیہ", "شازیہ", "روبینہ", "فرح",
                 "نسرین", "شگفتہ", "رانی", "ثمینہ", "رخسانہ",
                 "شاہدہ", "فرزانہ", "نازنین", "حنا", "اقرا",
                 "مہوش", "سحر", "انعم", "رباب", "کلثوم", "شہناز",
                 "فرحت", "نگہت", "طلعت", "عشرت", "نصرت",
                 "رفعت", "عفت", "عصمت", "زہرا", "بتول",
                 "ثریا"}
_UR_ANIMATE = (_UR_MASC_NAMES | _UR_FEM_NAMES | {
    "لڑکا", "لڑکی", "بچہ", "بچی", "بیٹا", "بیٹی", "بھائی", "بہن",
    "والد", "ماں", "استاد", "استانی", "طالبہ", "آدمی", "عورت",
    "دوست", "ابو", "دادا", "دادی", "نانا", "نانی", "چاچا",
    "چاچی", "ماموں", "مامی", "پھوپھی", "خالہ", "شوہر", "بیوی",
    "کسان", "دکاندار", "ڈاکٹر", "مزدور", "شاگرد", "مہمان",
    "پڑوسی", "مرد", "خاتون", "والدہ", "بادشاہ", "وزیر", "صدر",
    "بچے", "لڑکے", "لڑکیاں", "لوگ", "عورتیں", "بہنیں"})
# -ا adjectives/possessives inflect for gender (اچھا/اچھی);
# invariant adjectives (خوبصورت/مشکل) are deliberately absent.
_UR_ADJ_PAIRS = {"اچھا": "اچھی", "بڑا": "بڑی", "چھوٹا": "چھوٹی",
                 "نیا": "نئی", "پرانا": "پرانی", "لمبا": "لمبی",
                 "موٹا": "موٹی", "پتلا": "پتلی", "سستا": "سستی",
                 "مہنگا": "مہنگی", "کالا": "کالی", "گورا": "گوری",
                 "میٹھا": "میٹھی", "کھٹا": "کھٹی", "ٹھنڈا": "ٹھنڈی",
                 "بھرا": "بھری", "کھلا": "کھلی", "گندا": "گندی",
                 "دھیما": "دھیمی", "اونچا": "اونچی",
                 "نیچا": "نیچی", "گہرا": "گہری", "ہلکا": "ہلکی",
                 "کچا": "کچی", "پکا": "پکی", "سچا": "سچی",
                 "جھوٹا": "جھوٹی", "پہلا": "پہلی", "دوسرا": "دوسری",
                 "تیسرا": "تیسری", "اپنا": "اپنی", "میرا": "میری",
                 "تمہارا": "تمہاری", "تیرا": "تیری",
                 "ہمارا": "ہماری", "پیارا": "پیاری",
                 "سنہرا": "سنہری", "اکیلا": "اکیلی",
                 "بھوکا": "بھوکی", "پیاسا": "پیاسی",
                 "سوکھا": "سوکھی", "گیلا": "گیلی",
                 "سیدھا": "سیدھی", "الٹا": "الٹی"}
_UR_ADJ_FEM = {v: k for k, v in _UR_ADJ_PAIRS.items()}
# Oblique/plural adjective form before a feminine noun is wrong
# (بڑے کتاب -> بڑی کتاب); before masculine nouns it is correct
# oblique (بڑے گھر میں) and never flagged.
_UR_ADJ_OBL_TO_FEM = {k[:-1] + "ے": v
                      for k, v in _UR_ADJ_PAIRS.items()}
_UR_ADJ_OBL_TO_FEM.pop("نیے", None)
_UR_ADJ_OBL_TO_FEM["نئے"] = "نئی"  # نیا -> نئے, not نیے
# Habitual verb stems: stem+تا/تی/تے.
_UR_VERB_STEMS = ("جا", "آ", "کھا", "پی", "کر", "پڑھ", "لکھ",
                  "کھیل", "دیکھ", "سن", "بول", "رہ", "سو", "اٹھ",
                  "بیٹھ", "دوڑ", "ہنس", "رو", "چل", "بھاگ", "بنا",
                  "خرید", "بیچ", "دے", "لے", "چاہ", "جان", "سمجھ",
                  "سوچ", "مل", "رکھ", "دھو", "پہن", "نہا", "گن",
                  "تیر", "کود", "ناچ", "گا", "بجا", "رک", "پہنچ",
                  "لوٹ", "گھوم", "پھر", "توڑ", "جوڑ", "چھوڑ",
                  "پکڑ", "بھول", "ہو", "سیکھ", "سکھا", "پکا",
                  "کاٹ", "پیٹ", "مار", "جیت", "ہار", "چڑھ", "اتر",
                  "گر", "بڑھ", "گھٹ", "مانگ", "لا", "کھول",
                  "بلا", "بھیج", "نکل", "جاگ", "ڈر", "شرما",
                  "مسکرا", "تھک", "بچ")
_UR_HAB_M = {s + "تا" for s in _UR_VERB_STEMS}
_UR_HAB_F = {s + "تی" for s in _UR_VERB_STEMS}
_UR_HAB_P = {s + "تے" for s in _UR_VERB_STEMS}
# دینا/لینا habituals are دیتا/لیتا, not دےتا/لےتا.
_UR_HAB_M = (_UR_HAB_M - {"دےتا", "لےتا"}) | {"دیتا", "لیتا"}
_UR_HAB_F = (_UR_HAB_F - {"دےتی", "لےتی"}) | {"دیتی", "لیتی"}
_UR_HAB_P = (_UR_HAB_P - {"دےتے", "لےتے"}) | {"دیتے", "لیتے"}
# Singular intransitive perfective pairs (masc, fem).
_UR_PERF_PAIRS = {"گیا": "گئی", "آیا": "آئی", "بیٹھا": "بیٹھی",
                  "اٹھا": "اٹھی", "سویا": "سوئی", "ہنسا": "ہنسی",
                  "رویا": "روئی", "بھاگا": "بھاگی",
                  "پہنچا": "پہنچی", "چلا": "چلی", "رکا": "رکی",
                  "ہوا": "ہوئی", "تھا": "تھی", "رہا": "رہی",
                  "کھڑا": "کھڑی", "لوٹا": "لوٹی", "گرا": "گری",
                  "چڑھا": "چڑھی", "اترا": "اتری", "بڑھا": "بڑھی",
                  "نکلا": "نکلی", "پھرا": "پھری",
                  "گھوما": "گھومی", "جاگا": "جاگی", "ڈرا": "ڈری",
                  "شرمایا": "شرمائی", "مسکرایا": "مسکرائی",
                  "تھکا": "تھکی", "بچا": "بچی", "دورا": "دوری"}
_UR_PERF_PAIRS.pop("دورا")
_UR_PERF_F = {v: k for k, v in _UR_PERF_PAIRS.items()}
_UR_INTRANS_PERF = set(_UR_PERF_PAIRS) | set(_UR_PERF_F) | {
    "گئے", "آئے", "بیٹھے", "اٹھے", "سوئے", "ہنسے", "روئے",
    "بھاگے", "پہنچے", "چلے", "رکے", "ہوئے", "تھے", "رہے",
    "لوٹے", "گرے", "نکلے", "گھومے", "تھیں"}
# Transitive perfectives that require نے with a past subject.
_UR_TRANS_PERF = {"کھایا", "کھائی", "کھائے", "پڑھا", "پڑھی",
                  "پڑھے", "لکھا", "لکھی", "لکھے", "دیکھا",
                  "دیکھی", "دیکھے", "کیا", "کی", "کیے", "بنایا",
                  "بنائی", "بنائے", "خریدا", "خریدی", "خریدے",
                  "بیچا", "بیچی", "بیچے", "دیا", "دی", "دیے",
                  "لیا", "لی", "لیے", "کہا", "کہی", "کہے", "سنا",
                  "سنی", "سنے", "پیا", "پی", "دھویا", "دھوئی",
                  "پہنا", "پہنی", "رکھا", "رکھی", "رکھے", "توڑا",
                  "توڑی", "جوڑا", "جوڑی", "چھوڑا", "چھوڑی",
                  "پکڑا", "پکڑی", "گایا", "گائی", "بجایا",
                  "چلایا", "اٹھایا", "گرایا", "بلایا", "بھیجا",
                  "بھیجی", "مانگا", "مانگی", "چاہا", "چاہی",
                  "کھیلا", "کھیلی", "کاٹا", "کاٹی", "مارا",
                  "ماری", "پیٹا", "پیٹی", "گنا", "گنی", "پکایا",
                  "پکائی", "سکھایا", "سکھائی", "بتایا", "بتائی",
                  "دکھایا", "دکھائی", "پڑھایا", "پڑھائی",
                  "کھولا", "کھولی", "سوچا", "سوچی", "پوچھا",
                  "پوچھی", "مانا", "مانی", "جانا"}
_UR_TRANS_PERF.discard("جانا")
# Extra forms that justify نے (suppress spurious-نے) but whose
# missing-نے use is also heard, so they are not flagged for it.
_UR_NE_JUSTIFY = _UR_TRANS_PERF | {"سمجھا", "سمجھی", "سیکھا",
                                  "سیکھی", "بولا", "بولی"}
_UR_DATIVE = {"مجھے", "تمہیں", "اسے", "ہمیں", "انہیں", "انھیں",
              "تجھے", "کسے", "جسے"}
# Masc -ا nouns whose oblique/plural form ends -ے (لڑکا->لڑکے).
# Kinship/title nouns (چاچا/دادا/ابو) never change: absent.
_UR_OBLIQUE = {"لڑکا": "لڑکے", "بچہ": "بچے", "بیٹا": "بیٹے",
               "گھوڑا": "گھوڑے", "کتا": "کتے", "کمرہ": "کمرے",
               "دروازہ": "دروازے", "کیلا": "کیلے", "کپڑا": "کپڑے",
               "جوتا": "جوتے", "راستہ": "راستے", "پیسہ": "پیسے",
               "مہینہ": "مہینے", "ہفتہ": "ہفتے", "کھانا": "کھانے",
               "ناشتہ": "ناشتے", "پنکھا": "پنکھے", "چشمہ": "چشمے",
               "شیشہ": "شیشے", "پتہ": "پتے", "انڈا": "انڈے",
               "گنا": "گنے", "تالا": "تالے", "جھولا": "جھولے",
               "میلہ": "میلے", "مسئلہ": "مسئلے", "قصہ": "قصے",
               "ارادہ": "ارادے", "فائدہ": "فائدے", "دھاگا": "دھاگے",
               "تھیلا": "تھیلے", "ڈبہ": "ڈبے", "بستہ": "بستے",
               "نقشہ": "نقشے", "صفحہ": "صفحے", "لمحہ": "لمحے",
               "حصہ": "حصے", "رشتہ": "رشتے", "وعدہ": "وعدے",
               "تحفہ": "تحفے", "تماشا": "تماشے", "اندازہ": "اندازے",
               "کھلونا": "کھلونے"}
_UR_OBL_TO_DIRECT = {v: k for k, v in _UR_OBLIQUE.items()}
_UR_FEM_PL_OBL = {"لڑکیاں": "لڑکیوں", "کتابیں": "کتابوں",
                  "عورتیں": "عورتوں", "بہنیں": "بہنوں",
                  "گاڑیاں": "گاڑیوں", "کہانیاں": "کہانیوں",
                  "راتیں": "راتوں", "باتیں": "باتوں",
                  "زبانیں": "زبانوں", "دکانیں": "دکانوں",
                  "کرسیاں": "کرسیوں", "میزیں": "میزوں",
                  "چابیاں": "چابیوں", "گھڑیاں": "گھڑیوں",
                  "سڑکیں": "سڑکوں", "گلیاں": "گلیوں",
                  "خبریں": "خبروں", "تصویریں": "تصویروں",
                  "کھڑکیاں": "کھڑکیوں", "بلیاں": "بلیوں"}
_UR_PLURAL_SUBJ = {"لڑکے", "بچے", "لوگ"} | set(_UR_FEM_PL_OBL)
_UR_FEM_PLURAL_SUBJ = set(_UR_FEM_PL_OBL)
# Singular subjects safe for ہیں/تھے -> ہے/تھا (no honorifics:
# استاد/ماں/والد صاحب کے ساتھ ہیں درست ہے، اس لیے شامل نہیں).
_UR_SING_SUBJ = {"لڑکا": "m", "لڑکی": "f", "بچہ": "m",
                 "بچی": "f", "کتاب": "f", "گاڑی": "f",
                 "گھر": "m", "کتا": "m", "بلی": "f",
                 "گھوڑا": "m", "درخت": "m", "پھول": "m",
                 "شہر": "m", "گاؤں": "m", "اسکول": "m",
                 "دکان": "f", "کرسی": "f", "میز": "f",
                 "چابی": "f", "گھڑی": "f", "سڑک": "f",
                 "ندی": "f", "کہانی": "f", "تصویر": "f",
                 "کھڑکی": "f", "بیٹا": "m", "بیٹی": "f",
                 "بھائی": "m", "بہن": "f", "دوست": "m"}
_UR_VARIANT_FIXES = {  # nonstandard -> standard (warning)
    "چاہئے": "چاہیے", "لیجئے": "لیجیے", "کیجئے": "کیجیے",
    "دیجئے": "دیجیے", "اسلئے": "اس لیے", "کیلئے": "کے لیے",
    "لئے": "لیے", "آجکل": "آج کل",
    "پڑہنا": "پڑھنا", "پڑہتا": "پڑھتا", "پڑہتی": "پڑھتی",
    "لکہنا": "لکھنا", "دیکہنا": "دیکھنا", "سمجہنا": "سمجھنا",
    "بیٹہنا": "بیٹھنا", "اٹہنا": "اٹھنا", "چہوٹا": "چھوٹا",
    "چہوٹی": "چھوٹی", "کچہ": "کچھ", "سچہ": "سچ",
}
_UR_POSTPOSITIONS = ("نے", "کو", "سے", "میں", "پر", "کا", "کی",
                     "کے", "تک", "لیے", "بعد", "ساتھ", "طرف",
                     "جانب", "ذریعے", "بارے", "اندر", "باہر",
                     "اوپر", "نیچے", "پاس", "خلاف", "بغیر")
_UR_SPEECH_VERBS = {"کہا", "بولا", "سوچا", "مانا", "سنا", "لکھا",
                    "بتایا", "پوچھا", "دیکھا", "کہی", "سنی"}
_UR_FUTURE_STEMS = {"جائے", "آئے", "کرے", "کھائے", "پڑھے",
                    "لکھے", "دیکھے", "کھیلے", "سوئے", "اٹھے",
                    "بیٹھے", "دوڑے", "ہنسے", "روئے", "بولے",
                    "سنے", "رہے", "بنے", "خریدے", "بیچے", "دے",
                    "لے", "چاہے", "سمجھے", "ملے", "رکھے", "پہنے",
                    "نہائے", "گائے", "بجائے", "رکے", "پہنچے",
                    "لوٹے", "گھومے", "توڑے", "جوڑے", "چھوڑے",
                    "پکڑے", "بھولے", "سیکھے", "سکھائے", "پکائے",
                    "کاٹے", "مارے", "جیتے", "ہارے", "چڑھے",
                    "اترے", "گرے", "بڑھے", "مانگے", "لائے",
                    "چلے", "بھاگے", "بلائے", "بھیجے", "کھولے",
                    "پیے", "دھوئے", "نکلے", "جاگے"}
_UR_CITIES = {"کراچی", "لاہور", "دہلی", "ممبئی", "کولکتہ",
              "چینئی", "بنگلور", "حیدرآباد", "پونے", "لکھنؤ",
              "پٹنہ", "ڈھاکہ", "پشاور", "کوئٹہ", "ملتان",
              "راولپنڈی", "گاؤں", "شہر"}
_UR_REPEAT_FUNC = {"میں", "نے", "کو", "سے", "پر", "کا", "کی",
                   "کے", "ہے", "ہیں", "تھا", "تھی", "تھے", "اور",
                   "بھی", "ہی", "تو", "نہ", "نہیں", "کہ", "جو",
                   "وہ", "یہ", "اس", "ان", "ہم", "تم", "آپ",
                   "مجھے", "اسے", "ہمیں", "تمہیں", "لیے", "بعد",
                   "پہلے", "پاس", "ساتھ", "طرف", "جانب"}
_UR_SKIP_DET = {"یہ", "وہ", "اس", "ان", "کل", "آج", "اب", "ابھی",
                "پھر", "روز", "ہمیشہ", "کبھی", "اکثر", "شاید",
                "ضرور", "جلدی", "آہستہ", "دھیرے", "اچانک",
                "آخر", "پہلے", "بعد", "یہاں", "وہاں", "کہاں",
                "کیوں", "کیسے", "کب", "بہت", "زیادہ", "کم",
                "تھوڑا", "سارا", "ساری", "سب", "تمام", "ہر",
                "ایک", "کوئی", "کچھ", "کس", "جس", "جو",
                "میرے", "تیرے", "اپنے", "ہمارے", "تمہارے",
                "خوبصورت", "مشکل", "آسان", "صاف", "گرم",
                "تیز", "نرم", "سخت", "بھاری", "دلچسپ",
                "اہم", "خاص", "عام", "پورا", "پوری"} | \
    set(_UR_ADJ_PAIRS) | set(_UR_ADJ_FEM) | \
    set(_UR_ADJ_OBL_TO_FEM)


def _ur_grammar_issues(text, tokens):
    """Urdu slot rules (warning throughout): کا/کی/کے and
    adjective gender, subject-verb gender (habitual/perfective/
    تھا/future گا-گی), نے with transitive perfectives only
    (missing and spurious), oblique -ا nouns and feminine
    plurals, کو dative/comparative, ہے/ہیں/تھا/تھی/تھے
    agreement, کہ/کی, اور/طرف, standard variants, repeated
    function word. Subject = sentence-initial known noun/name
    only, so an object noun never drives agreement, and an
    unknown first word (name) disables subject rules."""
    issues = []
    ur = [(w, st, en) for w, st, en, lang in tokens
          if lang == "ur"]
    words = [w for w, _s, _e in ur]
    sent = []
    cur = 0
    prev_end = 0
    for _w, st, en in ur:
        if any(c in text[prev_end:st] for c in "۔.?؟!"):
            cur += 1
        sent.append(cur)
        prev_end = en

    def same_sent(i, j):
        return 0 <= j < len(words) and sent[i] == sent[j]

    def sent_idx(i):
        return [j for j in range(len(words)) if sent[j] == sent[i]]

    def gender_of(w):
        if w in _UR_FEM_NOUNS or w in _UR_FEM_NAMES:
            return "f"
        if w in _UR_MASC_NOUNS or w in _UR_MASC_NAMES:
            return "m"
        return None

    def noun_slot_gender(w):
        return "f" if w == "عمر" else gender_of(w)

    def subject_gender(i, verb_context=False):
        idx = [j for j in sent_idx(i) if j < i][:5]
        cand = None
        cand_j = None
        for n, j in enumerate(idx):
            w = words[j]
            if w in ("کا", "کی", "کے"):
                if n + 1 < len(idx) and gender_of(
                        words[idx[n + 1]]):
                    cand = words[idx[n + 1]]
                    cand_j = idx[n + 1]
                break
            if w in _UR_SKIP_DET:
                continue
            if w in ("میں", "ہم", "تم", "آپ", "تو"):
                return None
            if gender_of(w):
                # علی کی بہن: head noun after کا/کی/کے wins.
                if n + 2 < len(idx) and words[idx[n + 1]] in (
                        "کا", "کی", "کے") and gender_of(
                        words[idx[n + 2]]):
                    cand = words[idx[n + 2]]
                    cand_j = idx[n + 2]
                elif n + 1 < len(idx) and words[idx[n + 1]] in (
                        "نے", "کو", "سے", "میں", "پر", "تک"):
                    return None  # oblique: agreement elsewhere
                else:
                    cand, cand_j = w, j
                break
            return None  # unknown first word: stay silent
        if cand is None:
            return None
        if verb_context and cand not in _UR_ANIMATE and idx and \
                words[idx[0]] in ("وہ", "یہ"):
            return None
        before = [words[j] for j in sent_idx(i) if j < i]
        if cand not in _UR_ANIMATE:
            # Topicalised object (کھانا لڑکی کھاتی ہے) or an
            # oblique animate (کتاب لڑکی کو دی): the verb may
            # agree with someone else — stay silent.
            if any(x in _UR_ANIMATE for x in before):
                return None
            if any(x in ("نے", "کو") for x in before):
                return None
        if cand == "عمر" and cand_j and \
                words[cand_j - 1] in ("کا", "کی", "کے"):
            return "f"
        return gender_of(cand)

    def subject_pronoun(i):
        idx = sent_idx(i)
        if idx and words[idx[0]] in ("میں", "ہم", "تم", "آپ",
                                     "وہ", "یہ", "تو"):
            return words[idx[0]]
        return None

    def add(st, en, word, fix, why):
        issues.append(_issue(st, en, word, "grammar", "ur",
                             [fix], severity="warning",
                             explanation=why))

    for i, (w, st, en) in enumerate(ur):
        prev = words[i - 1] if same_sent(i, i - 1) else ""
        prev2 = words[i - 2] if same_sent(i, i - 2) else ""
        nxt = words[i + 1] if same_sent(i, i + 1) else ""
        nxt2 = words[i + 2] if same_sent(i, i + 2) else ""
        idx = sent_idx(i)
        sw = [words[j] for j in idx]
        first = words[idx[0]] if idx else ""
        fix = None
        why = ""
        span = (st, en, w)
        if w in _UR_VARIANT_FIXES:
            fix, why = _UR_VARIANT_FIXES[w], \
                "معیاری املا یہ ہے۔"
        # Repeated function word (وہ وہ -> وہ). Reduplication
        # (آہستہ آہستہ، بار بار) is correct and never listed.
        if fix is None and w == prev and w in _UR_REPEAT_FUNC:
            span = (ur[i - 1][1], en, prev + " " + w)
            fix, why = w, "یہ لفظ دو بار لکھا گیا ہے۔"
        # کہ as possessive: علی کہ کتاب -> علی کی کتاب.
        if fix is None and w == "کہ" and gender_of(nxt) and \
                prev and prev not in _UR_SPEECH_VERBS and \
                prev not in ("ہے", "تھا", "تھی", "معلوم", "پتہ",
                             "یاد", "خبر", "یقین"):
            fix = "کی" if noun_slot_gender(nxt) == "f" else "کا"
            why = "ملکیت کے لیے کا/کی آتا ہے، کہ نہیں۔"
        # کی for کہ after speech verbs: کہا کی وہ -> کہا کہ وہ.
        if fix is None and w == "کی" and prev in _UR_SPEECH_VERBS \
                and nxt and nxt not in ("ہے", "ہیں", "تھا",
                                        "تھی", "تھے"):
            fix, why = "کہ", "جملہ جوڑنے کے لیے کہ آتا ہے، کی نہیں۔"
        # اور for direction: گھر کی اور گیا -> کی طرف.
        if fix is None and w == "اور" and prev in ("کی", "کے") \
                and nxt in ("گیا", "گئی", "آیا", "آئی", "بڑھا",
                            "چلا", "دیکھا", "مڑا", "بھاگا",
                            "دوڑا", "نکلا", "پہنچا"):
            fix, why = "طرف", "سمت کے لیے طرف آتا ہے۔"
        # Dative pronoun + کو is double marking (مجھے کو -> مجھے).
        if fix is None and w == "کو" and prev in _UR_DATIVE:
            span = (ur[i - 1][1], en, prev + " " + w)
            fix, why = prev, "مجھے/اسے کے ساتھ کو نہیں لگتا۔"
        # Comparative: علی احمد کو بڑا ہے -> احمد سے بڑا.
        if fix is None and w == "کو" and (
                nxt in _UR_ADJ_PAIRS or nxt in _UR_ADJ_FEM or
                nxt in ("تیز", "مشکل", "آسان", "خوبصورت",
                        "بہتر", "کم", "زیادہ")) and nxt2 in (
                "ہے", "ہیں", "تھا", "تھی", "تھے"):
            fix, why = "سے", "موازنے میں سے آتا ہے، کو نہیں۔"
        # Surface noun + میں + رکھا -> پر; city + پر + رہتا -> میں.
        if fix is None and w == "میں" and prev in (
                "میز", "کرسی", "چھت") and any(
                x in ("رکھا", "رکھی", "رکھے")
                for x in (nxt, nxt2)):
            fix, why = "پر", "سطح کے اوپر کے لیے پر آتا ہے۔"
        if fix is None and w == "پر" and prev in _UR_CITIES \
                and nxt in ("رہتا", "رہتی", "رہتے", "رہا",
                            "رہی", "رہے"):
            fix, why = "میں", "شہر/گاؤں میں رہتے ہیں، پر نہیں۔"
        # Spurious نے: میں نے اسکول گیا -> میں اسکول گیا;
        # میں نے کھانا کھاتا ہوں -> میں کھانا کھاتا ہوں.
        if fix is None and w == "نے" and prev and (
                prev in ("میں", "ہم", "تم", "آپ", "تو", "اس",
                         "ان", "انہوں", "انھوں", "کس", "جس") or
                prev in _UR_ANIMATE or prev in _UR_OBL_TO_DIRECT):
            rest = [words[j] for j in idx if j > i]
            conj = any(x in ("کر", "کرکے") or
                       (len(x) > 3 and x.endswith("کرکے"))
                       for x in rest)
            intrans = bool(rest) and \
                rest[-1] in _UR_INTRANS_PERF | {"ہے", "ہیں"} and \
                any(x in _UR_INTRANS_PERF for x in rest)
            habitual = any(x in _UR_HAB_M | _UR_HAB_F | _UR_HAB_P
                           for x in rest) and any(
                x in ("ہوں", "ہے", "ہیں", "ہو") for x in rest)
            if (intrans or habitual) and "کہ" not in rest and \
                    not conj and not any(
                        x in _UR_NE_JUSTIFY for x in rest):
                base = {"اس": "وہ", "ان": "وہ", "انہوں": "وہ",
                        "انھوں": "وہ", "کس": "کون",
                        "جس": "جو"}.get(
                    prev, _UR_OBL_TO_DIRECT.get(prev, prev))
                span = (ur[i - 1][1], en, prev + " " + w)
                fix, why = base, \
                    "لازم فعل (گیا/آتا ہے) کے ساتھ نے نہیں لگتا۔"
        # Missing نے: میں کھانا کھایا -> میں نے کھانا کھایا.
        # Sentence-initial subject + object + transitive
        # perfective, no نے anywhere in the sentence.
        if fix is None and w in _UR_TRANS_PERF and \
                w != "لیے" and "نے" not in sw and \
                nxt not in ("ہوا", "ہوئی", "ہوئے") and not (
                    w == "کی" and (gender_of(prev) or prev in (
                        "اس", "ان", "میرے", "تیرے", "اپنے",
                        "ہمارے", "تمہارے"))):
            before = [j for j in idx if j < i]
            if len(before) >= 2 and not (
                    w in ("کی", "دی", "لی", "پی") and nxt not in
                    ("ہے", "ہیں", "تھا", "تھی", "تھے", "")):
                subj = words[before[0]]
                pron_map = {"میں": "میں نے", "تم": "تم نے",
                            "ہم": "ہم نے", "آپ": "آپ نے",
                            "تو": "تو نے", "وہ": "اس نے",
                            "یہ": "اس نے", "کون": "کس نے",
                            "جو": "جس نے"}
                if w.endswith("ے") and subj in ("وہ", "یہ"):
                    pron_map[subj] = "انہوں نے"
                if subj in pron_map:
                    j0 = before[0]
                    span = (ur[j0][1], ur[j0][2], subj)
                    fix, why = pron_map[subj], \
                        "ماضی کے متعدی فعل کے ساتھ نے لگتا ہے۔"
                elif subj in _UR_ANIMATE:
                    j0 = before[0]
                    span = (ur[j0][1], ur[j0][2], subj)
                    fix = _UR_OBLIQUE.get(subj, subj) + " نے"
                    why = "ماضی کے متعدی فعل کے ساتھ نے لگتا ہے۔"
        # Oblique -ا noun before postposition / after number.
        if fix is None and w in _UR_OBLIQUE and (
                nxt in _UR_POSTPOSITIONS or prev in (
                    "دو", "تین", "چار", "پانچ", "چھ", "سات",
                    "آٹھ", "نو", "دس", "کئی", "بہت", "چند",
                    "تمام", "سب", "کتنے")):
            fix, why = _UR_OBLIQUE[w], \
                "حرفِ جار/عدد سے پہلے مذکر -ا اسم -ے ہو جاتا ہے۔"
        if fix is None and w in _UR_FEM_PL_OBL and \
                nxt in _UR_POSTPOSITIONS:
            fix, why = _UR_FEM_PL_OBL[w], \
                "حرفِ جار سے پہلے مؤنث جمع -وں ہو جاتی ہے۔"
        # ایک/ہر/کوئی + oblique -> direct (ایک لڑکے آیا -> لڑکا).
        if fix is None and w in _UR_OBL_TO_DIRECT and prev in (
                "ایک", "ہر", "کوئی") and \
                nxt not in _UR_POSTPOSITIONS:
            fix, why = _UR_OBL_TO_DIRECT[w], \
                "ایک/ہر کے ساتھ اسم کی اصل صورت آتی ہے۔"
        # کا/کی/کے agreement with the following noun.
        if fix is None and w == "کا" and noun_slot_gender(nxt) == "f":
            fix, why = "کی", "کا/کی اسم کی جنس کے مطابق بدلتا ہے۔"
        if fix is None and w == "کی" and noun_slot_gender(nxt) == "m":
            fix, why = "کا", "کا/کی اسم کی جنس کے مطابق بدلتا ہے۔"
        if fix is None and w == "کے" and noun_slot_gender(nxt) == "f":
            fix, why = "کی", "مؤنث اسم سے پہلے کی آتا ہے۔"
        if fix is None and w in _UR_ADJ_OBL_TO_FEM and \
                noun_slot_gender(nxt) == "f":
            fix, why = _UR_ADJ_OBL_TO_FEM[w], \
                "صفت اسم کی جنس کے مطابق بدلتی ہے۔"
        # Attributive adjective/possessive + noun gender.
        if fix is None and w in _UR_ADJ_PAIRS and \
                noun_slot_gender(nxt) == "f":
            fix, why = _UR_ADJ_PAIRS[w], \
                "صفت اسم کی جنس کے مطابق بدلتی ہے۔"
        if fix is None and w in _UR_ADJ_FEM and \
                noun_slot_gender(nxt) == "m":
            fix, why = _UR_ADJ_FEM[w], \
                "صفت اسم کی جنس کے مطابق بدلتی ہے۔"
        # Predicate adjective: لڑکی بہت اچھا ہے -> اچھی.
        if fix is None and w in _UR_ADJ_PAIRS and nxt in (
                "ہے", "ہیں", "تھا", "تھی", "ہوگا", "ہوگی") and \
                subject_gender(i) == "f":
            fix, why = _UR_ADJ_PAIRS[w], \
                "صفت فاعل کی جنس کے مطابق بدلتی ہے۔"
        if fix is None and w in _UR_ADJ_FEM and nxt in (
                "ہے", "ہیں", "تھا", "تھی", "ہوگا", "ہوگی") and \
                subject_gender(i) == "m":
            fix, why = _UR_ADJ_FEM[w], \
                "صفت فاعل کی جنس کے مطابق بدلتی ہے۔"
        # Subject-verb gender: habitual جاتا/جاتی and
        # intransitive perfective گیا/گئی، تھا/تھی، رہا/رہی.
        if fix is None and (w in _UR_HAB_M or
                            w in _UR_PERF_PAIRS) and \
                subject_gender(i, True) == "f":
            fix = w[:-2] + "تی" if w in _UR_HAB_M \
                else _UR_PERF_PAIRS[w]
            why = "مؤنث فاعل کے ساتھ فعل بھی مؤنث ہوتا ہے۔"
        if fix is None and (w in _UR_HAB_F or
                            w in _UR_PERF_F) and \
                subject_gender(i, True) == "m":
            fix = w[:-2] + "تا" if w in _UR_HAB_F \
                else _UR_PERF_F[w]
            why = "مذکر فاعل کے ساتھ فعل بھی مذکر ہوتا ہے۔"
        # Future گا/گی and ہوگا/ہوگی gender.
        if fix is None and w == "گا" and prev in _UR_FUTURE_STEMS \
                and subject_gender(i, True) == "f":
            fix, why = "گی", "مؤنث فاعل کے ساتھ گی آتا ہے۔"
        if fix is None and w == "گی" and prev in _UR_FUTURE_STEMS \
                and subject_gender(i, True) == "m":
            fix, why = "گا", "مذکر فاعل کے ساتھ گا آتا ہے۔"
        if fix is None and w == "ہوگا" and \
                subject_gender(i, True) == "f":
            fix, why = "ہوگی", "مؤنث فاعل کے ساتھ ہوگی آتا ہے۔"
        if fix is None and w == "ہوگی" and \
                subject_gender(i, True) == "m":
            fix, why = "ہوگا", "مذکر فاعل کے ساتھ ہوگا آتا ہے۔"
        # Pronoun + habitual/continuous + auxiliary.
        if fix is None and nxt in ("ہے", "ہیں", "ہوں", "ہو") and (
                w in _UR_HAB_M | _UR_HAB_F | _UR_HAB_P or
                w in ("رہا", "رہی", "رہے")):
            pron = subject_pronoun(i)
            plural_verb = (w[:-2] + "تے") if w in (
                _UR_HAB_M | _UR_HAB_F | _UR_HAB_P) else "رہے"
            if pron == "میں" and nxt != "ہوں" and \
                    w not in _UR_HAB_P and w != "رہے":
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہوں", "میں کے ساتھ ہوں آتا ہے۔"
            elif pron in ("ہم", "آپ") and (
                    w in _UR_HAB_M or w == "رہا"):
                span = (st, ur[i + 1][2], w + " " + nxt)
                fix, why = plural_verb + " ہیں", \
                    "ہم/آپ کے ساتھ جمع فعل اور ہیں آتا ہے۔"
            elif pron in ("ہم", "آپ") and nxt != "ہیں":
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہیں", "ہم/آپ کے ساتھ ہیں آتا ہے۔"
            elif pron == "تم" and nxt != "ہو":
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہو", "تم کے ساتھ ہو آتا ہے۔"
            elif pron in ("وہ", "یہ") and nxt in ("ہوں", "ہو"):
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہے", "وہ/یہ کے ساتھ ہے آتا ہے۔"
            elif pron in ("وہ", "یہ") and \
                    (w in _UR_HAB_P or w == "رہے") and \
                    nxt == "ہے":
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہیں", "جمع فعل کے ساتھ ہیں آتا ہے۔"
            elif pron in ("وہ", "یہ") and \
                    (w in _UR_HAB_M or w == "رہا") and \
                    nxt == "ہیں":
                span = (ur[i + 1][1], ur[i + 1][2], nxt)
                fix, why = "ہے", "واحد مذکر کے ساتھ ہے آتا ہے۔"
            elif pron is None and first in _UR_PLURAL_SUBJ and \
                    len(idx) > 1 and words[idx[1]] not in (
                        "کا", "کی", "کے", "نے"):
                if w in _UR_HAB_M or w == "رہا":
                    span = (st, ur[i + 1][2], w + " " + nxt)
                    fix, why = plural_verb + " ہیں", \
                        "جمع فاعل کے ساتھ جمع فعل اور ہیں آتا ہے۔"
                elif nxt == "ہے":
                    span = (ur[i + 1][1], ur[i + 1][2], nxt)
                    fix, why = "ہیں", \
                        "جمع فاعل کے ساتھ ہیں آتا ہے۔"
        # ہے/ہیں/تھا/تھی/تھے number agreement (narrow slots).
        poss_early = any(x in ("کا", "کی", "کے") for x in sw[:3])
        if fix is None and w == "ہے" and \
                first in _UR_PLURAL_SUBJ and not poss_early and \
                "نے" not in sw:
            fix, why = "ہیں", "جمع کے ساتھ ہیں آتا ہے۔"
        if fix is None and w == "ہے" and first in ("ہم", "آپ") \
                and not any(x in ("کا", "کی", "کے") for x in sw):
            fix, why = "ہیں", "ہم/آپ کے ساتھ ہیں آتا ہے۔"
        if fix is None and w == "ہے" and first == "میں":
            fix, why = "ہوں", "میں کے ساتھ ہوں آتا ہے۔"
        if fix is None and w == "ہے" and first == "تم" and \
                not any(x in ("کا", "کی", "کے") for x in sw):
            fix, why = "ہو", "تم کے ساتھ ہو آتا ہے۔"
        if fix is None and w in ("ہوں", "ہو") and \
                first in ("وہ", "یہ"):
            fix, why = "ہے", "وہ/یہ کے ساتھ ہے آتا ہے۔"
        if fix is None and w == "ہیں" and "اور" not in sw and \
                "نے" not in sw and not poss_early and (
                    first in _UR_SING_SUBJ or (
                        first in ("وہ", "یہ") and len(idx) > 1 and
                        words[idx[1]] in _UR_SING_SUBJ)):
            fix, why = "ہے", "واحد کے ساتھ ہے آتا ہے۔"
        if fix is None and w == "تھا" and \
                first in _UR_PLURAL_SUBJ and not poss_early and \
                "نے" not in sw:
            fix, why = "تھے", "جمع کے ساتھ تھے آتا ہے۔"
        if fix is None and w == "تھی" and \
                first in _UR_FEM_PLURAL_SUBJ and \
                not poss_early and "نے" not in sw:
            fix, why = "تھیں", "مؤنث جمع کے ساتھ تھیں آتا ہے۔"
        if fix is None and w in ("تھا", "تھی") and \
                first in ("ہم", "آپ", "تم"):
            fix, why = "تھے", "ہم/آپ/تم کے ساتھ تھے آتا ہے۔"
        if fix is None and w == "تھے" and "اور" not in sw and \
                "نے" not in sw and not poss_early and \
                first in _UR_SING_SUBJ:
            fix = "تھی" if _UR_SING_SUBJ[first] == "f" else "تھا"
            why = "واحد کے ساتھ تھا/تھی آتا ہے۔"
        if fix:
            add(span[0], span[1], span[2], fix, why)
    return issues


# Arabic grammar (Tier-1, conservative slot rules; warning only,
# accept-only, correct sentences must stay clean — probe-tested
# 2026-12-22). Runs only when the user selected Arabic and not
# Urdu: Arabic script is ambiguous (Urdu/Persian/Pashto share
# it), so unselected text is never grammar-flagged. Authored
# word lists (standard MSA spellings, no copied text). Unknown
# words/names never trigger a rule: every rule needs a known
# slot word. Diacritised text simply does not match the lists
# and stays silent.
_AR_MASC_NOUNS = {
    "كتاب", "بيت", "ولد", "رجل", "طالب", "معلم", "باب", "قلم",
    "مكتب", "وقت", "يوم", "عام", "شهر", "بلد", "طريق", "سوق",
    "مسجد", "عمل", "درس", "سؤال", "جواب", "اسم", "صديق", "أخ",
    "أب", "ابن", "طبيب", "مهندس", "كاتب", "شاعر", "ملك", "أمير",
    "جبل", "نهر", "بحر", "مطر", "هواء", "صباح", "مساء", "ليل",
    "نهار", "قلب", "عقل", "وجه", "رأس", "مستشفى", "شاي", "ماء",
    "موت", "سلام", "طعام", "خبز", "أرز", "لحم", "سمك", "هاتف",
    "حاسوب", "تلفاز", "مفتاح", "كرسي", "سرير", "جدار", "سقف",
    "مطبخ", "حمام", "شارع", "جسر", "مطار", "فندق", "مطعم",
    "متجر", "بنك", "مصنع", "حقل", "بستان", "قمر", "نجم",
    "كوكب", "ثلج", "حر", "برد", "ضوء", "صوت", "لون", "حجم",
    "عدد", "ثمن", "مال", "ذهب", "فضة", "حديد", "خشب", "ورق",
    "زجاج", "قماش", "جلد", "شعر", "جسم", "دم", "عظم", "جلد",
    "فم", "أنف", "صدر", "ظهر", "بطن", "كتف", "إصبع", "ظفر",
    "حذاء", "ثوب", "قميص", "بنطال", "معطف", "قبعة", "خاتم",
    "سوار", "عقد", "حزام", "جيب", "زر", "خيط", "إبرة",
}
_AR_FEM_NOUNS = {
    "سيارة", "مدرسة", "بنت", "امرأة", "طالبة", "معلمة", "جامعة",
    "مدينة", "غرفة", "طاولة", "كلمة", "لغة", "سنة", "ساعة",
    "شمس", "أرض", "سماء", "قصة", "رسالة", "صورة", "حديقة",
    "مكتبة", "شركة", "حكومة", "دولة", "قرية", "جزيرة", "محطة",
    "طائرة", "سفينة", "دراجة", "حقيبة", "نافذة", "شجرة", "زهرة",
    "قهوة", "أم", "أخت", "ابنة", "طبيبة", "مهندسة", "كاتبة",
    "ملكة", "أميرة", "يد", "عين", "أذن", "نار", "ريح", "حرب",
    "حياة", "ليلة", "وجبة", "فاكهة", "تفاحة", "برتقالة", "موزة",
    "عنبة", "خضرة", "بطاطا", "طماطم", "خيارة", "جزرة", "بصلة",
    "ملعقة", "شوكة", "سكينة", "زجاجة", "علبة", "صابونة", "منشفة",
    "وسادة", "بطانية", "مرآة", "سجادة", "ستارة", "لمبة", "شمعة",
    "ورقة", "صفحة", "جريدة", "مجلة", "رواية", "قصيدة", "أغنية",
    "موسيقى", "لوحة", "لعبة", "كرة", "دمية", "هدية", "حفلة",
    "رحلة", "زيارة", "إجازة", "عطلة", "وظيفة", "مهنة", "حرفة",
    "صناعة", "تجارة", "زراعة", "رياضة", "سباحة", "قراءة", "كتابة",
    "دراسة", "معرفة", "حكمة", "قوة", "سرعة", "حركة", "راحة",
    "صحة", "سعادة", "حرية", "عدالة", "حقيقة", "فكرة", "خطة",
    "مشكلة", "نتيجة", "بداية", "نهاية", "لحظة", "دقيقة", "ثانية",
    "فترة", "مرحلة", "درجة", "قيمة", "كمية", "مسافة", "مساحة",
    "جهة", "زاوية", "دائرة", "نقطة", "خطوة", "كلمة", "جملة",
    "فقرة", "مقدمة", "خاتمة", "قاعدة", "طريقة", "وسيلة", "غاية",
}
# ة-final masculine names/titles: never treat as feminine.
_AR_TA_MASC = {"حمزة", "أسامة", "طلحة", "معاوية", "خليفة",
               "علامة", "رحالة", "نسابة"}
_AR_ADJ_PAIRS = {  # masc -> fem (regular ة feminines only)
    "جميل": "جميلة", "كبير": "كبيرة", "صغير": "صغيرة",
    "جديد": "جديدة", "قديم": "قديمة", "سريع": "سريعة",
    "بطيء": "بطيئة", "سهل": "سهلة", "صعب": "صعبة",
    "قريب": "قريبة", "بعيد": "بعيدة", "طويل": "طويلة",
    "قصير": "قصيرة", "مجتهد": "مجتهدة", "نشيط": "نشيطة",
    "ذكي": "ذكية", "قوي": "قوية", "ضعيف": "ضعيفة",
    "سعيد": "سعيدة", "حزين": "حزينة", "نظيف": "نظيفة",
    "واسع": "واسعة", "ضيق": "ضيقة", "حار": "حارة",
    "بارد": "باردة", "لذيذ": "لذيذة", "مهم": "مهمة",
    "مشهور": "مشهورة", "معروف": "معروفة", "غني": "غنية",
    "فقير": "فقيرة", "كريم": "كريمة", "بخيل": "بخيلة",
    "صادق": "صادقة", "أمين": "أمينة",
    "هادئ": "هادئة", "مفتوح": "مفتوحة", "مغلق": "مغلقة",
    "جاهز": "جاهزة", "متعب": "متعبة", "مريض": "مريضة",
    "صحيح": "صحيحة", "ثقيل": "ثقيلة", "خفيف": "خفيفة",
    "رخيص": "رخيصة", "غال": "غالية", "حلو": "حلوة",
"ناعم": "ناعمة", "خشن": "خشنة",
    "لامع": "لامعة", "مظلم": "مظلمة", "مضيء": "مضيئة",
    "آمن": "آمنة", "خطير": "خطيرة", "مفيد": "مفيدة",
    "ضار": "ضارة", "نافع": "نافعة", "كامل": "كاملة",
    "ناقص": "ناقصة", "تام": "تامة", "واضح": "واضحة",
    "غامض": "غامضة", "بسيط": "بسيطة", "معقد": "معقدة",
    "حر": "حرة", "أسير": "أسيرة", "حي": "حية",
    "ميت": "ميتة", "نائم": "نائمة", "يقظ": "يقظة",
    "جائع": "جائعة", "عطشان": "عطشانة", "شبعان": "شبعانة",
}
_AR_ADJ_FEM = {v: k for k, v in _AR_ADJ_PAIRS.items()}
# (هو present, هو past); other persons generated, overrides below.
_AR_VERBS = [
    ("يذهب", "ذهب"), ("يدرس", "درس"), ("يكتب", "كتب"),
    ("يقرأ", "قرأ"), ("يعمل", "عمل"), ("يلعب", "لعب"),
    ("يسكن", "سكن"), ("يسافر", "سافر"), ("يرجع", "رجع"),
    ("يخرج", "خرج"), ("يدخل", "دخل"), ("يجلس", "جلس"),
    ("يستيقظ", "استيقظ"), ("يأكل", "أكل"), ("يشرب", "شرب"),
    ("يتكلم", "تكلم"), ("يستمع", "استمع"), ("يشاهد", "شاهد"),
    ("يتعلم", "تعلم"), ("ينجح", "نجح"), ("يساعد", "ساعد"),
    ("يبدأ", "بدأ"), ("يفتح", "فتح"), ("يغلق", "أغلق"),
    ("يسأل", "سأل"), ("يفكر", "فكر"), ("يعرف", "عرف"),
    ("يفهم", "فهم"), ("يحفظ", "حفظ"), ("يضحك", "ضحك"),
    ("يبكي", "بكى"), ("يسبح", "سبح"), ("يركض", "ركض"),
    ("يمشي", "مشى"), ("يجري", "جرى"), ("يقفز", "قفز"),
    ("يسقط", "سقط"), ("يصل", "وصل"), ("يقف", "وقف"),
    ("ينام", "نام"), ("يزور", "زار"), ("يبيع", "باع"),
    ("يأتي", "أتى"), ("يجيء", "جاء"), ("يريد", "أراد"),
    ("يستطيع", "استطاع"), ("يحب", "أحب"), ("يجيب", "أجاب"),
    ("يشتري", "اشترى"), ("ينتهي", "انتهى"), ("يبقى", "بقي"),
    ("يجد", "وجد"), ("يأخذ", "أخذ"), ("يضع", "وضع"),
    ("يرى", "رأى"), ("يسمع", "سمع"), ("ينظر", "نظر"),
    ("يبحث", "بحث"), ("يحاول", "حاول"), ("يستعمل", "استعمل"),
    ("يستخدم", "استخدم"), ("يختار", "اختار"), ("ينتظر", "انتظر"),
    ("يتذكر", "تذكر"), ("ينسى", "نسي"), ("يتمنى", "تمنى"),
    ("يأمل", "أمل"), ("يخاف", "خاف"), ("يغضب", "غضب"),
    ("يفرح", "فرح"), ("يحزن", "حزن"), ("يتعب", "تعب"),
    ("يمرض", "مرض"), ("يشفى", "شفي"), ("يموت", "مات"),
    ("يعيش", "عاش"), ("يولد", "ولد"), ("يكبر", "كبر"),
    ("يصغر", "صغر"), ("يزيد", "زاد"), ("ينقص", "نقص"),
    ("يتغير", "تغير"), ("يتحرك", "تحرك"), ("يتوقف", "توقف"),
    ("يستمر", "استمر"), ("يحدث", "حدث"), ("يقع", "وقع"),
    ("يظهر", "ظهر"), ("يختفي", "اختفى"), ("يبدو", "بدا"),
]
# Irregular generated forms: pres -> {person: form}
_AR_VERB_OVERRIDES = {
    "يأتي": {"أنتِ": "تأتين", "أنا": "آتي", "أنت": "تأتي", "هي": "تأتي",
             "نحن": "نأتي", "هم": "يأتون", "هن": "يأتين",
             "أنتم": "تأتون", "أنتن": "تأتين",
             "dual_m": "يأتيان", "dual_f": "تأتيان",
             "subj_pl": "يأتوا"},
    "يجيء": {"أنتِ": "تجيئين", "أنا": "أجيء", "هي": "تجيء", "نحن": "نجيء",
             "هم": "يجيئون", "هن": "يجيئن", "أنتم": "تجيئون",
             "أنتن": "تجيئن", "dual_m": "يجيئان",
             "dual_f": "تجيئان", "subj_pl": "يجيئوا"},
    "يرى": {"أنتِ": "ترين", "أنا": "أرى", "هي": "ترى", "نحن": "نرى",
            "هم": "يرون", "هن": "يرين", "أنتم": "ترون",
            "أنتن": "ترين", "dual_m": "يريان",
            "dual_f": "تريان", "subj_pl": "يروا"},
    "يبقى": {"أنتِ": "تبقين", "أنا": "أبقى", "هي": "تبقى", "نحن": "نبقى",
             "هم": "يبقون", "هن": "يبقين", "أنتم": "تبقون",
             "أنتن": "تبقين", "dual_m": "يبقيان",
             "dual_f": "تبقيان", "subj_pl": "يبقوا"},
    "ينسى": {"أنتِ": "تنسين", "أنا": "أنسى", "هي": "تنسى", "نحن": "ننسى",
             "هم": "ينسون", "هن": "ينسين", "أنتم": "تنسون",
             "أنتن": "تنسين", "dual_m": "ينسيان",
             "dual_f": "تنسيان", "subj_pl": "ينسوا"},
    "يتمنى": {"أنتِ": "تتمنين", "أنا": "أتمنى", "هي": "تتمنى", "نحن": "نتمنى",
              "هم": "يتمنون", "هن": "يتمنين",
              "أنتم": "تتمنون", "أنتن": "تتمنين",
              "dual_m": "يتمنيان", "dual_f": "تتمنيان",
              "subj_pl": "يتمنوا"},
    "يشتري": {"أنتِ": "تشترين", "هم": "يشترون", "هن": "يشترين",
              "أنتم": "تشترون", "أنتن": "تشترين",
              "dual_m": "يشتريان", "dual_f": "تشتريان",
              "subj_pl": "يشتروا"},
    "ينتهي": {"أنتِ": "تنتهين", "هم": "ينتهون", "هن": "ينتهين",
              "أنتم": "تنتهون", "أنتن": "تنتهين",
              "dual_m": "ينتهيان", "dual_f": "تنتهيان",
              "subj_pl": "ينتهوا"},
    "يختفي": {"أنتِ": "تختفين", "هم": "يختفون", "هن": "يختفين",
              "أنتم": "تختفون", "أنتن": "تختفين",
              "dual_m": "يختفيان", "dual_f": "تختفيان",
              "subj_pl": "يختفوا"},
    "يمشي": {"أنتِ": "تمشين", "هم": "يمشون", "هن": "يمشين",
             "أنتم": "تمشون", "أنتن": "تمشين",
             "dual_m": "يمشيان", "dual_f": "تمشيان",
             "subj_pl": "يمشوا"},
    "يجري": {"أنتِ": "تجرين", "هم": "يجرون", "هن": "يجرين",
             "أنتم": "تجرون", "أنتن": "تجرين",
             "dual_m": "يجريان", "dual_f": "تجريان",
             "subj_pl": "يجروا"},
    "يبكي": {"أنتِ": "تبكين", "هم": "يبكون", "هن": "يبكين",
             "أنتم": "تبكون", "أنتن": "تبكين",
             "dual_m": "يبكيان", "dual_f": "تبكيان",
             "subj_pl": "يبكوا"},
    "يبدو": {"أنتِ": "تبدين", "أنا": "أبدو", "هي": "تبدو", "نحن": "نبدو",
             "هم": "يبدون", "هن": "يبدون", "أنتم": "تبدون",
             "أنتن": "تبدون", "dual_m": "يبدوان",
             "dual_f": "تبدوان", "subj_pl": "يبدوا"},
    "يضع": {"أنا": "أضع", "هي": "تضع", "نحن": "نضع"},
    "يجد": {"أنا": "أجد", "هي": "تجد", "نحن": "نجد"},
    "يقع": {"أنا": "أقع", "هي": "تقع", "نحن": "نقع"},
    "يقف": {"أنا": "أقف", "هي": "تقف", "نحن": "نقف"},
    "يصل": {"أنا": "أصل", "هي": "تصل", "نحن": "نصل"},
}
_AR_PAST_OVERRIDES = {  # past -> (هي, هم, هن, dual_m, dual_f)
    "أتى": ("أتت", "أتوا", "أتين", "أتيا", "أتتا"),
    "جاء": ("جاءت", "جاءوا", "جئن", "جاءا", "جاءتا"),
    "اشترى": ("اشترت", "اشتروا", "اشترين", "اشتريا", "اشترتا"),
    "انتهى": ("انتهت", "انتهوا", "انتهين", "انتهيا", "انتهتا"),
    "بقي": ("بقيت", "بقوا", "بقين", "بقيا", "بقيتا"),
    "نسي": ("نسيت", "نسوا", "نسين", "نسيا", "نسيتا"),
    "تمنى": ("تمنت", "تمنوا", "تمنين", "تمنيا", "تمنتا"),
    "اختفى": ("اختفت", "اختفوا", "اختفين", "اختفيا", "اختفتا"),
    "مشى": ("مشت", "مشوا", "مشين", "مشيا", "مشتا"),
    "جرى": ("جرت", "جروا", "جرين", "جريا", "جرتا"),
    "بكى": ("بكت", "بكوا", "بكين", "بكيا", "بكتا"),
    "رأى": ("رأت", "رأوا", "رأين", "رأيا", "رأتا"),
    "بدا": ("بدت", "بدوا", "بدون", "بدوا", "بدتا"),
    "شفي": ("شفيت", "شفوا", "شفين", "شفيا", "شفيتا"),
    "ولد": ("ولدت", "ولدوا", "ولدن", "ولدا", "ولدتا"),
}


def _ar_paradigms():
    """form -> (pres هو-form, person) for present forms;
    past form -> (past هو-form, person)."""
    pres, past = {}, {}
    for p, pa in _AR_VERBS:
        stem = p[1:]
        forms = {"هو": p, "أنا": "أ" + stem, "هي": "ت" + stem,
                 "أنتِ": "ت" + stem + "ين",
                 "نحن": "ن" + stem, "هم": p + "ون",
                 "هن": p + "ن", "أنتم": "ت" + stem + "ون",
                 "أنتن": "ت" + stem + "ن",
                 "dual_m": p + "ان", "dual_f": "ت" + stem + "ان",
                 "subj_pl": p + "وا"}
        forms.update(_AR_VERB_OVERRIDES.get(p, {}))
        for person, form in forms.items():
            pres.setdefault(form, (p, person, forms))
        if pa in _AR_PAST_OVERRIDES:
            f, mpl, fpl, dm, df = _AR_PAST_OVERRIDES[pa]
        else:
            f, mpl, fpl = pa + "ت", pa + "وا", pa + "ن"
            dm, df = pa + "ا", pa + "تا"
        pforms = {"هو": pa, "هي": f, "هم": mpl, "هن": fpl,
                  "dual_m": dm, "dual_f": df}
        for person, form in pforms.items():
            past.setdefault(form, (pa, person, pforms))
    return pres, past


_AR_PRES, _AR_PAST = _ar_paradigms()
_AR_MASC_PL_HUMAN = {
    "الطلاب", "المعلمون", "المهندسون", "الأطباء", "الرجال",
    "الأولاد", "الأصدقاء", "المسلمون", "المؤمنون", "العمال",
    "الفلاحون", "التجار", "الجنود", "الأمراء", "الملوك",
    "الشعراء", "الآباء", "الأبناء", "الإخوة",
    "الضيوف", "الزوار", "المسافرون", "السائقون", "البائعون",
    "المشترون", "القراء", "المستمعون", "المشاهدون",
    "الأطفال",
}
_AR_FEM_PL_HUMAN = {
    "الطالبات", "المعلمات", "الطبيبات", "المهندسات", "النساء",
    "البنات", "الأخوات", "الأمهات", "المسلمات", "المؤمنات",
    "العاملات", "الفلاحات", "الكاتبات", "الشاعرات", "الملكات",
    "الأميرات", "الضيفات", "الزائرات", "المسافرات",
}
_AR_NONHUMAN_PL = {
    "الكتب", "السيارات", "البيوت", "المدارس", "المدن",
    "الأبواب", "الأقلام", "الغرف", "الكلمات", "القصص",
    "الرسائل", "الصور", "الحدائق", "الجامعات", "الشركات",
    "الدول", "القرى", "المحطات", "الطائرات", "السفن",
    "الحقائب", "النوافذ", "الأشجار", "الأيام", "الشهور",
    "السنوات", "الساعات", "الأنهار", "الجبال", "البحار",
    "الشوارع", "الجسور", "المطارات", "الفنادق", "المطاعم",
    "المتاجر", "المصانع", "الحقول", "النجوم", "الألوان",
    "الأسماء", "الأسئلة", "الأجوبة", "الدروس", "الأعمال",
    "الطرق", "الأسواق", "المساجد", "المكاتب", "المستشفيات",
    "المكتبات", "الحكومات", "الجزر", "الدراجات", "الزهور",
    "الأطعمة", "المفاتيح", "الكراسي", "الجدران", "المطابخ",
    "الصفوف", "الفصول", "الأقسام", "الأجزاء", "الأنواع",
}
_AR_DUAL_M = {"الولدان", "الطالبان", "الرجلان", "المعلمان",
              "الطبيبان", "المهندسان", "الصديقان", "الأخوان",
              "الكتابان", "البيتان", "البابان", "القلمان"}
_AR_DUAL_F = {"البنتان", "الطالبتان", "المرأتان", "المعلمتان",
              "الطبيبتان", "المهندستان", "السيارتان",
              "المدرستان", "المدينتان", "الغرفتان"}
_AR_VARIANT_FIXES = {  # nonstandard -> standard (warning)
    "الى": "إلى", "انا": "أنا", "انت": "أنت", "انتم": "أنتم",
    "هاذا": "هذا", "هاذه": "هذه", "لاكن": "لكن", "حتي": "حتى",
    "متي": "متى", "ايضا": "أيضا", "اهلا": "أهلا", "اذا": "إذا",
    "انتي": "أنت", "نحنا": "نحن", "هوا": "هو", "هيا": "هي",
    "الذيي": "الذي", "شكرن": "شكرا", "جداا": "جدا",
}
_AR_REPEAT_FUNC = {"في", "إلى", "على", "أن", "لم", "لن", "عن"}
_AR_HUMAN_DEF = {
    "الطالب", "الطالبة", "المعلم", "المعلمة", "الرجل",
    "المرأة", "الولد", "البنت", "الطبيب", "الطبيبة",
    "المهندس", "المهندسة", "الكاتب", "الكاتبة", "الصديق",
    "الصديقة", "الأخ", "الأخت", "الأب", "الأم", "الابن",
    "الابنة", "الملك", "الملكة", "الأمير", "الأميرة",
} | _AR_MASC_PL_HUMAN | _AR_FEM_PL_HUMAN


def _ar_gender(w):
    """'m'/'f'/None for a known noun (definite or not)."""
    base = w[2:] if w.startswith("ال") and len(w) > 3 else w
    if base in _AR_TA_MASC or w in _AR_TA_MASC:
        return "m"
    if base in _AR_FEM_NOUNS:
        return "f"
    if base in _AR_MASC_NOUNS:
        return "m"
    if base.endswith("ة") and len(base) > 2:
        return "f"  # ة-final common noun is feminine
    return None


def _ar_grammar_issues(text, tokens):
    """Arabic slot rules (warning throughout): demonstrative /
    adjective / relative / كان-ليس gender, pronoun-verb person
    (present and past), plural and dual agreement, non-human
    plural feminine-singular, verb-first singular agreement,
    لم + past, subjunctive ون -> وا, إضافة definite first
    term, ة written ه, standard variants, repeated function
    word. أنت is ambiguous without diacritics and never judged.
    Unknown words never trigger a rule."""
    issues = []
    ar = [(w, st, en) for w, st, en, lang in tokens
          if lang == "ur"]
    words = [w for w, _s, _e in ar]
    sent = []
    cur = 0
    prev_end = 0
    for _w, st, en in ar:
        if any(c in text[prev_end:st] for c in ".؟?!"):
            cur += 1
        sent.append(cur)
        prev_end = en

    def same_sent(i, j):
        return 0 <= j < len(words) and sent[i] == sent[j]

    def add(st, en, word, fix, why):
        issues.append(_issue(st, en, word, "grammar", "ar",
                             [fix], severity="warning",
                             explanation=why))

    for i, (w, st, en) in enumerate(ar):
        prev = words[i - 1] if same_sent(i, i - 1) else ""
        nxt = words[i + 1] if same_sent(i, i + 1) else ""
        fix = None
        why = ""
        span = (st, en, w)
        if w in _AR_VARIANT_FIXES:
            fix, why = _AR_VARIANT_FIXES[w], \
                "الإملاء الصحيح هكذا."
        # ة written ه on a known feminine noun (المدرسه).
        if fix is None:
            # Definite only: indefinite مدرسه/جامعه can be a
            # possessive (his teacher / his mosque), but
            # المدرسه can only be المدرسة misspelt.
            base = w[2:] if w.startswith("ال") else ""
            if base.endswith("ه") and \
                    base[:-1] + "ة" in _AR_FEM_NOUNS:
                fix = "ال" + base[:-1] + "ة"
                why = "آخر الكلمة تاء مربوطة (ة) لا هاء."
        if fix is None and w == prev and w in _AR_REPEAT_FUNC:
            span = (ar[i - 1][1], en, prev + " " + w)
            fix, why = w, "تكررت الكلمة مرتين."
        # Demonstrative gender / number.
        if fix is None and w in ("هذا", "ذلك") and nxt:
            if nxt in _AR_MASC_PL_HUMAN or \
                    nxt in _AR_FEM_PL_HUMAN:
                fix, why = "هؤلاء", "للجمع العاقل: هؤلاء."
            elif nxt in _AR_NONHUMAN_PL or \
                    _ar_gender(nxt) == "f":
                fix = "هذه" if w == "هذا" else "تلك"
                why = "المؤنث يشار إليه بـهذه/تلك."
        if fix is None and w in ("هذه", "تلك") and nxt:
            if nxt in _AR_MASC_PL_HUMAN or \
                    nxt in _AR_FEM_PL_HUMAN:
                fix, why = "هؤلاء", "للجمع العاقل: هؤلاء."
            elif _ar_gender(nxt) == "m" and \
                    nxt not in _AR_NONHUMAN_PL:
                fix = "هذا" if w == "هذه" else "ذلك"
                why = "المذكر يشار إليه بـهذا/ذلك."
        # Relative pronoun gender / number.
        if fix is None and w in ("الذي", "التي") and prev:
            g = _ar_gender(prev)
            if prev in _AR_MASC_PL_HUMAN:
                fix, why = "الذين", "لجمع المذكر العاقل: الذين."
            elif prev in _AR_FEM_PL_HUMAN:
                fix, why = "اللاتي", "لجمع المؤنث العاقل: اللاتي."
            elif prev in _AR_NONHUMAN_PL:
                if w == "الذي":
                    fix, why = "التي", \
                        "جمع غير العاقل يعامل معاملة المؤنث."
            elif prev == "هو" and w == "التي":
                fix, why = "الذي", "للمذكر: الذي."
            elif prev == "هي" and w == "الذي":
                fix, why = "التي", "للمؤنث: التي."
            elif g == "f" and w == "الذي":
                fix, why = "التي", "للمؤنث: التي."
            elif g == "m" and w == "التي":
                fix, why = "الذي", "للمذكر: الذي."
        # كان/ليس agreement with adjacent known subject.
        if fix is None and w in ("كان", "كانت", "ليس", "ليست"):
            pair = {"كان": "كانت", "كانت": "كان",
                    "ليس": "ليست", "ليست": "ليس"}
            subj = prev if _ar_gender(prev) or prev in (
                "هو", "هي") else nxt if _ar_gender(nxt) or \
                nxt in ("هو", "هي") else ""
            g = _ar_gender(subj) or ("m" if subj == "هو"
                                     else "f" if subj == "هي"
                                     else None)
            if g == "f" and w in ("كان", "ليس"):
                fix, why = pair[w], \
                    "الفاعل مؤنث، فالفعل مؤنث."
            elif g == "m" and w in ("كانت", "ليست"):
                fix, why = pair[w], \
                    "الفاعل مذكر، فالفعل مذكر."
        # Pronoun + present verb person.
        if fix is None and prev in ("أنا", "نحن", "هو", "هي",
                                   "هم", "هن", "أنتم", "أنتن") \
                and w in _AR_PRES:
            _p, person, forms = _AR_PRES[w]
            if person != prev and forms[prev] != w and not (
                    prev == "هي" and person == "dual_f"):
                fix, why = forms[prev], \
                    "الفعل لا يوافق الضمير قبله."
        # Pronoun + past verb gender/number (هو/هي/هم/هن).
        if fix is None and prev in ("هو", "هي", "هم", "هن") \
                and w in _AR_PAST:
            _pa, person, pforms = _AR_PAST[w]
            if person != prev and pforms[prev] != w:
                fix, why = pforms[prev], \
                    "الفعل لا يوافق الضمير قبله."
        # لم + past -> present; لم/لن/أن/كي + ون -> وا.
        if fix is None and prev == "لم" and w in _AR_PAST:
            pa, person, _pf = _AR_PAST[w]
            pres = next((p for p, q in _AR_VERBS if q == pa),
                        None)
            if pres:
                _p, _per, forms = _AR_PRES[pres]
                fix = forms[{"هو": "هو", "هي": "هي",
                             "هم": "subj_pl", "هن": "هن",
                             "dual_m": "dual_m",
                             "dual_f": "dual_f"}[person]]
                why = "بعد لم يأتي الفعل المضارع."
        if fix is None and prev in ("لم", "لن", "أن", "كي") \
                and w in _AR_PRES and \
                _AR_PRES[w][1] in ("هم", "أنتم"):
            fix, why = _AR_PRES[w][2]["subj_pl"], \
                "الفعل منصوب/مجزوم: تحذف النون."
        # Dual subject + singular verb.
        if fix is None and prev in _AR_DUAL_M | _AR_DUAL_F:
            want = "dual_m" if prev in _AR_DUAL_M else "dual_f"
            if w in _AR_PRES and _AR_PRES[w][1] in (
                    "هو", "هي"):
                fix, why = _AR_PRES[w][2][want], \
                    "الفاعل مثنى، فالفعل مثنى."
            elif w in _AR_PAST and _AR_PAST[w][1] in (
                    "هو", "هي"):
                fix, why = _AR_PAST[w][2][want], \
                    "الفاعل مثنى، فالفعل مثنى."
        # Verb-first: verb stays singular before its subject
        # (ذهبوا الطلاب -> ذهب الطلاب).
        if fix is None and nxt in _AR_MASC_PL_HUMAN:
            if w in _AR_PAST and _AR_PAST[w][1] == "هم":
                fix, why = _AR_PAST[w][2]["هو"], \
                    "إذا تقدم الفعل على الفاعل بقي مفردا."
            elif w in _AR_PRES and _AR_PRES[w][1] == "هم":
                fix, why = _AR_PRES[w][2]["هو"], \
                    "إذا تقدم الفعل على الفاعل بقي مفردا."
        if fix is None and nxt in _AR_FEM_PL_HUMAN:
            if w in _AR_PAST and _AR_PAST[w][1] == "هن":
                fix, why = _AR_PAST[w][2]["هي"], \
                    "إذا تقدم الفعل على الفاعل بقي مفردا."
            elif w in _AR_PRES and _AR_PRES[w][1] == "هن":
                fix, why = _AR_PRES[w][2]["هي"], \
                    "إذا تقدم الفعل على الفاعل بقي مفردا."
        # Plural subject + singular adjective predicate.
        if fix is None and prev in _AR_MASC_PL_HUMAN and \
                w in _AR_ADJ_PAIRS:
            fix, why = w + "ون", \
                "الخبر يوافق المبتدأ الجمع المذكر."
        if fix is None and prev in _AR_FEM_PL_HUMAN and \
                w in _AR_ADJ_FEM:
            fix, why = w[:-1] + "ات", \
                "الخبر يوافق المبتدأ الجمع المؤنث."
        if fix is None and prev in _AR_NONHUMAN_PL and \
                (w in _AR_ADJ_PAIRS or
                 (w.endswith("ون") and
                  w[:-2] in _AR_ADJ_PAIRS)):
            base = w[:-2] if w.endswith("ون") else w
            fix, why = _AR_ADJ_PAIRS[base], \
                "جمع غير العاقل خبره مفرد مؤنث."
        if fix is None and prev in _AR_MASC_PL_HUMAN and \
                w in _AR_ADJ_FEM:
            fix, why = _AR_ADJ_FEM[w] + "ون", \
                "الخبر يوافق المبتدأ الجمع المذكر."
        if fix is None and prev in _AR_FEM_PL_HUMAN and \
                w in _AR_ADJ_PAIRS:
            fix, why = _AR_ADJ_PAIRS[w][:-1] + "ات", \
                "الخبر يوافق المبتدأ الجمع المؤنث."
        if fix is None and prev in _AR_NONHUMAN_PL and \
                w.endswith("ات") and w[:-2] + "ة" in _AR_ADJ_FEM:
            fix, why = w[:-2] + "ة", \
                "جمع غير العاقل خبره مفرد مؤنث."
        if fix is None and prev in _AR_DUAL_M and \
                w in _AR_ADJ_PAIRS:
            fix, why = w + "ان", "الخبر يوافق المثنى."
        if fix is None and prev in _AR_DUAL_F and \
                w in _AR_ADJ_FEM:
            fix, why = w[:-1] + "تان", "الخبر يوافق المثنى."
        # Noun / pronoun + adjective gender.
        if fix is None and prev:
            adj_m = w[2:] if w.startswith("ال") else w
            g = _ar_gender(prev)
            # سيارة المعلم جديدة: the adjective agrees with
            # the إضافة head (سيارة), not the second term.
            prev2 = words[i - 2] if same_sent(i, i - 2) else ""
            if prev.startswith("ال") and prev2 and \
                    not prev2.startswith("ال") and \
                    _ar_gender(prev2):
                g = _ar_gender(prev2)
            if prev == "هو":
                g = "m"
            elif prev == "هي":
                g = "f"
            if g == "m" and adj_m in _AR_ADJ_FEM:
                fix = (("ال" if w.startswith("ال") else "")
                       + _AR_ADJ_FEM[adj_m])
                why = "الصفة توافق الموصوف المذكر."
            elif g == "f" and adj_m in _AR_ADJ_PAIRS and \
                    prev not in _AR_NONHUMAN_PL:
                fix = (("ال" if w.startswith("ال") else "")
                       + _AR_ADJ_PAIRS[adj_m])
                why = "الصفة توافق الموصوف المؤنث."
        # إضافة: first term never takes ال (الكتاب الطالب).
        if fix is None and w.startswith("ال") and \
                _ar_gender(w) and nxt in _AR_HUMAN_DEF and \
                w not in _AR_HUMAN_DEF:
            fix, why = w[2:], \
                "المضاف لا يعرف بـال: كتاب الطالب."
        if fix:
            add(span[0], span[1], span[2], fix, why)
    return issues



def _bn_en_extra_issues(text, tokens):
    """Fresh-frame classes (2026-12-22): bn split negation
    (ধরে নি -> ধরেনি), en modal+participle (will held -> will be
    held), is+ing+since (has been), pm/am redundancy. Warning."""
    issues = []
    words = [t[0] for t in tokens]
    lows = [w.lower() for w in words]
    for i, (w, st, en, lang) in enumerate(tokens):
        prev = words[i - 1] if i else ""
        plow = lows[i - 1] if i else ""
        if lang == "bn" and _norm_bn(w) == _norm_bn("নি") and prev \
                and _norm_bn(prev) not in {
                    _norm_bn(x) for x in (
                        "সে", "এ", "ও", "কে", "যে", "তে")} \
                and _norm_bn(prev).endswith(tuple(
                    _norm_bn(x) for x in ("ে", "য়", "ই"))):
            issues.append(_issue(
                tokens[i - 1][1], en, prev + " " + w, "grammar",
                "bn", [_norm_bn(prev) + _norm_bn("নি")],
                severity="warning",
                explanation="না-বোধক নি ক্রিয়ার সঙ্গে জুড়ে বসে।"))
        if lang == "en" and plow in ("will", "shall", "can",
                                     "could", "must", "should") \
                and w.lower() in (
                    "held", "taken", "done", "given", "sent",
                    "made", "written", "chosen", "built", "paid",
                    "told", "shown", "brought", "kept", "left"):
            issues.append(_issue(
                st, en, w, "grammar", "en", ["be " + w.lower()],
                severity="warning",
                explanation="Modal-এর পরে passive হলে be লাগে।"))
        if lang == "en" and w.lower() == "since":
            for j in range(i - 1, max(-1, i - 6), -1):
                if lows[j].endswith("ing") and j >= 1 and \
                        lows[j - 1] in ("is", "are", "am"):
                    aux = "has" if lows[j - 1] in ("is", "am") \
                        else "have"
                    issues.append(_issue(
                        tokens[j - 1][1], tokens[j][2],
                        words[j - 1] + " " + words[j], "tense",
                        "en", [aux + " been " + lows[j]],
                        severity="warning",
                        explanation="Since থাকলে present perfect "
                                    "continuous হয়।"))
                    break
        if lang == "en" and w.lower() in ("evening", "morning",
                                          "night", "afternoon") \
                and i >= 3 and lows[i - 1] == "the" \
                and lows[i - 2] == "in" and any(
                    x in ("pm", "am", "p.m.", "a.m.")
                    for x in lows[max(0, i - 5):i]):
            issues.append(_issue(
                tokens[i - 2][1], en,
                " ".join(words[i - 2:i + 1]), "wordiness", "en",
                [""], severity="warning",
                explanation="pm/am থাকলে in the evening/"
                            "morning বাড়তি।"))
        # --- 2026-12-22 teaching round (bn/en) ---
        nxt_tok = tokens[i + 1] if i + 1 < len(tokens) else None
        nxt_w = nxt_tok[0] if nxt_tok else ""
        if lang == "bn":
            nw = _norm_bn(w)
            nnw = _norm_bn(nxt_w) if nxt_tok and \
                nxt_tok[3] == "bn" else ""
            # Split joined words: যে খানে -> যেখানে, কি ভাবে ->
            # কীভাবে (খানে/ভাবে alone are not standard here).
            _join = {("যে", "খানে"): "যেখানে",
                     ("সে", "খানে"): "সেখানে",
                     ("এ", "খানে"): "এখানে",
                     ("কোন", "খানে"): "কোনখানে",
                     ("কি", "ভাবে"): "কীভাবে",
                     ("সে", "ভাবে"): "সেভাবে",
                     ("এ", "ভাবে"): "এভাবে",
                     ("যে", "ভাবে"): "যেভাবে",
                     ("কোন", "ভাবে"): "কোনভাবে"}
            _pair = (w, nxt_w)
            if _pair in _join and nxt_tok:
                issues.append(_issue(
                    st, nxt_tok[2], w + " " + nxt_w, "grammar",
                    "bn", [_norm_bn(_join[_pair])],
                    severity="warning",
                    explanation="এই শব্দটা একসঙ্গে বসে।"))
            # Pronoun-কে + জন্য -> possessive + জন্য (তাকে জন্য ->
            # তার জন্য). দিয়ে/কাছে keep কে, only জন্য changes.
            _jonno = {"তাকে": "তার", "আমাকে": "আমার",
                      "তোমাকে": "তোমার", "আপনাকে": "আপনার",
                      "ওকে": "ওর", "একে": "এর", "কাকে": "কার",
                      "যাকে": "যার", "তাঁকে": "তাঁর"}
            if w in _jonno and nxt_w in ("জন্য", "জন্যে"):
                issues.append(_issue(
                    st, en, w, "grammar", "bn",
                    [_norm_bn(_jonno[w])], severity="warning",
                    explanation="জন্য-এর আগে সম্বন্ধ পদ বসে "
                                "(তার জন্য)।"))
            # কি/কী: verb + sentence-final কী -> কি (যাবে কী?).
            # কি + bare noun (আপনি কি বই কেনেন?) is a correct
            # yes/no question, so it is never flagged.
            _prev_bn = _norm_bn(prev) if prev else ""
            if nw == _norm_bn("কী") and (
                    nxt_tok is None or
                    text[en:nxt_tok[1]].strip(" ")[:1] in
                    ("?", "।", "!", ".")) and (
                    # নাম কী / এটা কী are correct; only verb + কী
                    # (যাবে কী?) is the yes/no error.
                    _prev_bn in BN_FUTURE_VERBS
                    or _prev_bn in _BN_VERB_FORM_SET
                    or _prev_bn.endswith(tuple(
                        _norm_bn(x) for x in (
                            "বে", "বেন", "বো", "ছো", "ছে",
                            "ছেন", "লো", "লেন", "লে")))):
                issues.append(_issue(
                    st, en, w, "grammar", "bn", [_norm_bn("কি")],
                    severity="warning",
                    explanation="হ্যাঁ/না প্রশ্নে কি বসে; কী মানে "
                                "কোন/কী জিনিস।"))
        if lang == "en" and w.lower() == "your" and \
                i + 2 < len(tokens) and lows[i + 1] in (
                    "going", "coming") and lows[i + 2] == "to":
            # Your going to be late -> You're going... (nominal
            # gerund "your coming to dinner" keeps your: it has
            # no verb after to, guarded below).
            _after = lows[i + 3] if i + 3 < len(tokens) else ""
            if _after in ("be", "get", "have", "see", "meet",
                          "miss", "need", "win", "lose", "fail",
                          "pass", "arrive", "leave", "stay",
                          "work", "play", "eat", "sleep"):
                issues.append(_issue(
                    st, en, w, "confusable", "en", ["You're"],
                    severity="warning",
                    explanation="Your মানে তোমার; you are হলে "
                                "you're।"))
        if lang == "en" and w.lower() == "to" and plow in (
                "of", "for", "without", "before", "after",
                "by", "instead") and i + 1 < len(tokens) and \
                lows[i + 1] in _EN_BASE_VERBS:
            issues.append(_issue(
                st, tokens[i + 1][2],
                w + " " + words[i + 1], "grammar", "en",
                [_en_ing(lows[i + 1])], severity="warning",
                explanation="Preposition-এর পরে verb-এর -ing "
                            "রূপ বসে।"))
        if lang == "en" and w.lower() == "its" and \
                i + 2 < len(tokens) and lows[i + 1] in (
                    "time", "turn", "day") and \
                lows[i + 2] == "to":
            issues.append(_issue(
                st, en, w, "confusable", "en", ["It's"],
                severity="warning",
                explanation="It is হলে it's; its মানে তার/এর।"))
        if lang == "en" and w.lower() == "their" and \
                i + 1 < len(tokens) and lows[i + 1] in (
                    "on", "in", "at", "under", "over", "behind",
                    "near", "here", "there", "inside", "outside"):
            # their must precede a noun; before a preposition
            # the place word there is meant.
            issues.append(_issue(
                st, en, w, "confusable", "en", ["there"],
                severity="warning",
                explanation="Their-এর পরে noun বসে; জায়গা "
                            "বোঝালে there।"))
        # --- 2026-12-23a teaching round (bn/en fresh frames) ---
        _nxt2 = tokens[i + 2] if i + 2 < len(tokens) else None
        _nxt2_w = _nxt2[0] if _nxt2 else ""
        if lang == "bn":
            _prev_words = [t[0] for t in tokens[max(0, i - 4):i]
                           if t[3] == "bn"]
            # যদি + future verb -> conditional present
            # (যদি তুমি আসবে -> আসো; যদি সে পড়বে -> পড়ে).
            # Indirect যদি ... আসবে বলে is guarded by বলে.
            if "যদি" in _prev_words and nxt_w not in (
                    "বলে", "বলেছে", "বলল") and (
                    w.endswith(("বে", "বেন")) and len(w) >= 3):
                _subj = next((x for x in reversed(_prev_words)
                              if x in ("আমি", "আমরা", "তুমি",
                                       "তোমরা", "আপনি", "আপনারা",
                                       "সে", "তারা", "তিনি", "তুই")),
                             None)
                _irr = {"দেবে": {"তুমি": "দাও", "আমি": "দিই",
                                 "সে": "দেয়", "আপনি": "দেন"},
                        "নেবে": {"তুমি": "নাও", "আমি": "নিই",
                                 "সে": "নেয়", "আপনি": "নেন"},
                        "দেবেন": {"আপনি": "দেন"},
                        "নেবেন": {"আপনি": "নেন"}}
                _stem = w[:-3] if w.endswith("বেন") else w[:-2]
                _aa = _stem.endswith("া")
                _fix = None
                if _subj in ("তুমি", "তোমরা"):
                    _fix = _irr.get(w, {}).get(
                        "তুমি", _stem + ("ও" if _aa else "ো"))
                elif _subj in ("আমি", "আমরা"):
                    _fix = _irr.get(w, {}).get(
                        "আমি", _stem + ("ই" if _aa else "ি"))
                elif _subj in ("সে", "তারা"):
                    _fix = _irr.get(w, {}).get(
                        "সে", _stem + ("য়" if _aa else "ে"))
                elif _subj in ("আপনি", "আপনারা", "তিনি") or \
                        w.endswith("বেন"):
                    _fix = _irr.get(w, {}).get(
                        "আপনি", _stem + ("ন" if _aa else "েন"))
                elif _subj == "তুই":
                    _fix = _stem + ("স" if _aa else "িস")
                if _fix and _fix != w:
                    issues.append(_issue(
                        st, en, w, "grammar", "bn", [_fix],
                        severity="warning",
                        explanation="যদি-র পরে ভবিষ্যৎ নয়, "
                                    "বর্তমান রূপ বসে (যদি আসো)।"))
            # Verbal noun + আগে/পরে needs genitive
            # (খাওয়া আগে -> খাওয়ার আগে). Plain nouns
            # (রান্না আগে) are not in the list, never flagged.
            if w in ("খাওয়া", "ঘুমানো", "যাওয়া", "আসা",
                     "করা", "পড়া", "লেখা", "খেলা", "দেখা",
                     "শোনা", "বলা", "চলা", "বসা", "ওঠা",
                     "নামা", "ধোয়া", "পরা", "শেখা", "দেওয়া",
                     "নেওয়া", "হাঁটা", "দৌড়ানো", "সাঁতার",
                     "গোসল", "নাস্তা") and nxt_w in (
                     "আগে", "পরে", "আগেই", "পরেই") and \
                    w not in ("সাঁতার", "গোসল", "নাস্তা"):
                issues.append(_issue(
                    st, en, w, "grammar", "bn", [w + "র"],
                    severity="warning",
                    explanation="আগে/পরে-র আগে সম্বন্ধ পদ "
                                "বসে (খাওয়ার আগে)।"))
            # Numeral/classifier + plural noun
            # (দুইটা বইগুলো -> দুইটা বই; পাঁচজন ছেলেরা).
            if prev in ("একটা", "দুইটা", "তিনটা", "চারটা",
                        "পাঁচটা", "ছয়টা", "সাতটা", "আটটা",
                        "নয়টা", "দশটা", "একটি", "দুটি",
                        "তিনটি", "একজন", "দুইজন", "তিনজন",
                        "চারজন", "পাঁচজন", "ছয়জন", "সাতজন",
                        "আটজন", "নয়জন", "দশজন", "কয়েকটা",
                        "কয়েকজন", "একখানা", "দুইখানা"):
                _plur = {"ছেলেরা": "ছেলে", "মেয়েরা": "মেয়ে",
                         "শিক্ষকেরা": "শিক্ষক",
                         "ছাত্ররা": "ছাত্র",
                         "ছাত্রীরা": "ছাত্রী",
                         "মানুষেরা": "মানুষ",
                         "বন্ধুরা": "বন্ধু", "ভাইয়েরা": "ভাই",
                         "বোনেরা": "বোন", "শিশুরা": "শিশু"}
                _fix = _plur.get(w)
                if _fix is None and w.endswith(("গুলো", "গুলি")) \
                        and len(w) > 5:
                    _fix = w[:-4]
                if _fix:
                    issues.append(_issue(
                        st, en, w, "grammar", "bn", [_fix],
                        severity="warning",
                        explanation="সংখ্যা/একজন-এর পরে বহুবচন "
                                    "বসে না।"))
            # কোনো + নি-verb with only adverbs between -> কেউ
            # (কোনো আজ আসেনি). কোনো ছেলে আসেনি stays clean:
            # a noun between blocks the rule.
            if w == "কোনো":
                _between = []
                for _t in tokens[i + 1:i + 6]:
                    if _t[3] != "bn":
                        break
                    _between.append(_t[0])
                    if _t[0].endswith("নি") and len(_t[0]) >= 4:
                        if all(x in ("আজ", "কাল", "এখন",
                                     "এখানে", "সেখানে", "আর",
                                     "তো", "আজকে", "এখনো", "এখনও",
                                     "স্কুলে",
                                     "বাড়িতে", "বাসায়",
                                     "অফিসে", "বাজারে", "মাঠে",
                                     "ঘরে", "কলেজে", "কাজে")
                               for x in _between[:-1]):
                            issues.append(_issue(
                                st, en, w, "grammar", "bn",
                                ["কেউ"], severity="warning",
                                explanation="মানুষ বোঝালে কেউ "
                                            "বসে, কোনো নয়।"))
                        break
            # পরা (wear) vs পড়া (read) by object noun.
            _read_obj = ("বই", "কাগজ", "চিঠি", "গল্প",
                         "কবিতা", "পত্রিকা", "উপন্যাস", "খবর")
            _wear_obj = ("জামা", "কাপড়", "শাড়ি", "প্যান্ট",
                         "জুতা", "জুতো", "টুপি", "পোশাক",
                         "চশমা", "ঘড়ি")
            if any(x in _read_obj for x in _prev_words):
                _fix = {"পরছে": "পড়ছে", "পরছি": "পড়ছি",
                        "পরছেন": "পড়ছেন", "পরেছি": "পড়েছি",
                        "পরেছে": "পড়েছে", "পরলাম": "পড়লাম",
                        "পরলো": "পড়লো", "পরবে": "পড়বে",
                        "পরেছেন": "পড়েছেন",
                        "পরবো": "পড়বো"}.get(w)
                if _fix:
                    issues.append(_issue(
                        st, en, w, "confusable", "bn", [_fix],
                        severity="warning",
                        explanation="বই পড়া হয়; পরা মানে "
                                    "গায়ে দেওয়া।"))
            if any(x in _wear_obj for x in _prev_words):
                _fix = {"পড়েছে": "পরেছে", "পড়েছি": "পরেছি",
                        "পড়ছি": "পরছি", "পড়ছে": "পরছে",
                        "পড়লাম": "পরলাম",
                        "পড়েছেন": "পরেছেন"}.get(w)
                if _fix:
                    issues.append(_issue(
                        st, en, w, "confusable", "bn", [_fix],
                        severity="warning",
                        explanation="জামা-কাপড় পরা হয়; পড়া "
                                    "মানে পাঠ করা/পতন।"))
            # তার মত করে -> মতো; possessive + মত + আমিও/
            # তুমিও + পার- verb -> মতো. Opinion মত (তার মত
            # আমি জানি) never matches these slots.
            if w == "মত" and prev in ("তার", "আমার", "তোমার",
                                      "আপনার", "এর", "ওর",
                                      "যার", "কার", "তাঁর") and (
                    nxt_w in ("করে", "করেই", "হয়ে")
                    or (nxt_w in ("আমিও", "তুমিও", "সেও")
                        and _nxt2_w.startswith("পার"))):
                issues.append(_issue(
                    st, en, w, "confusable", "bn", ["মতো"],
                    severity="warning",
                    explanation="সাদৃশ্য বোঝালে মতো; মত মানে "
                                "মতামত।"))
            # এখনো + present + না -> নি form (খাই না ->
            # খাইনি). Habitual আমি ভাত খাই না has no এখনো.
            if nxt_w == "না" and any(
                    x in ("এখনো", "এখনও", "আজও", "এখনোই")
                    for x in _prev_words) and w in (
                    "খাই", "খায়", "আসি", "আসে", "যাই", "যায়",
                    "করি", "করে", "পড়ি", "পড়ে", "দেখি",
                    "দেখে", "শুনি", "শোনে", "বলি", "বলে",
                    "খেলি", "খেলে", "ঘুমাই", "ঘুমায়", "উঠি",
                    "ওঠে", "বসি", "বসে", "লিখি", "লেখে",
                    "শিখি", "শেখে", "হয়", "হই"):
                issues.append(_issue(
                    st, nxt_tok[2], w + " " + nxt_w, "grammar",
                    "bn", [w + "নি"], severity="warning",
                    explanation="এখনো থাকলে নি রূপ হয় "
                                "(খাইনি)।"))
            # Repeated short pronoun (সে সে বই পড়ছে): the
            # generic repeated rule exempts ে-final words.
            if w == prev and w in ("সে", "এ", "ও", "তা",
                                   "কি", "তো", "আর") and \
                    not any(c in text[tokens[i - 1][2]:st]
                            for c in "।.!?"):
                issues.append(_issue(
                    tokens[i - 1][1], en, w + " " + w,
                    "repeated", "bn", [w], severity="warning",
                    explanation="একই শব্দ দুইবার বসেছে।"))
        if lang == "en":
            _low = w.lower()
            _pl = plow
            _nl = lows[i + 1] if i + 1 < len(lows) else ""
            # could/would/should/might/must of + participle
            # -> modal have (could of helped).
            if _low == "of" and _pl in ("could", "would",
                                        "should", "might",
                                        "must") and (
                    _nl.endswith("ed") or _nl in (
                        "been", "gone", "done", "seen",
                        "taken", "given", "written", "known",
                        "thought", "brought", "told", "said",
                        "made", "come", "become", "won",
                        "lost", "left", "kept", "held", "met",
                        "paid", "sent", "built", "spent",
                        "taught", "caught", "bought", "sold",
                        "found", "heard", "read", "put",
                        "chosen", "spoken", "broken", "forgotten")):
                issues.append(_issue(
                    tokens[i - 1][1], en, prev + " " + w,
                    "grammar", "en", [_pl + " have"],
                    severity="warning",
                    explanation="Could/would-এর পরে have "
                                "হয়, of নয়।"))
            # Me and him/her/them + verb (sentence start)
            # -> He/She/They and I.
            if _low == "me" and i == 0 and _nl == "and" and \
                    _nxt2_w.lower() in ("him", "her", "them"):
                _who = {"him": "He", "her": "She",
                        "them": "They"}[_nxt2_w.lower()]
                issues.append(_issue(
                    st, _nxt2[2],
                    w + " " + nxt_w + " " + _nxt2_w,
                    "grammar", "en", [_who + " and I"],
                    severity="warning",
                    explanation="Subject হলে he/she and I "
                                "বসে।"))
            # Irregular comparative/superlative inventions.
            _irr_en = {"gooder": "better", "badder": "worse",
                       "goodest": "best", "baddest": "worst",
                       "bestest": "best"}
            if _low in _irr_en:
                issues.append(_issue(
                    st, en, w, "comparative", "en",
                    [_irr_en[_low]], severity="warning",
                    explanation="Good/bad-এর comparative "
                                "better/worse হয়।"))
            # very/so quite + time/place -> quiet. Quite +
            # adjective (quite happy) never matches.
            if _low == "quite" and _pl in ("very", "so",
                                           "too") and _nl in (
                    "last", "tonight", "here", "there",
                    "now", "today", "in", ""):
                issues.append(_issue(
                    st, en, w, "confusable", "en", ["quiet"],
                    severity="warning",
                    explanation="Quiet মানে চুপচাপ; quite "
                                "মানে বেশ।"))
            # Preposition collocations (narrow left slot).
            _coll = None
            if _low == "with" and _pl == "married" and \
                    _nl not in ("a", "an"):
                # married with a doctor: the deletion rule
                # already covers it; married with my sister
                # takes to.
                _coll = "to"
            elif _low == "of" and _pl in ("depends", "depend",
                                          "depended",
                                          "depending"):
                _coll = "on"
            elif _low == "to" and _pl in ("arrived", "arrive",
                                          "arrives",
                                          "arriving") and \
                    _nl in ("the", "a", "an", "school",
                            "home", "office", "station",
                            "airport", "dhaka", "london"):
                _coll = "at"
            elif _low == "in" and _pl == "good" and _nl in (
                    "english", "maths", "math", "science",
                    "football", "cricket", "studies",
                    "bengali", "hindi", "history",
                    "geography"):
                _coll = "at"
            elif _low == "for" and _pl == "proud":
                _coll = "of"
            elif _low == "for" and _pl == "interested":
                _coll = "in"
            elif _low == "of" and _pl == "responsible":
                _coll = "for"
            elif _low == "from" and _pl in ("consists",
                                            "consist",
                                            "consisted"):
                _coll = "of"
            if _coll:
                issues.append(_issue(
                    st, en, w, "preposition", "en", [_coll],
                    severity="warning",
                    explanation="এই শব্দের সঙ্গে এই "
                                "preposition-ই বসে।"))
        # --- 2026-12-23b teaching round (bn/en fresh frames) ---
        if lang == "bn":
            _sprev = []
            for _j in range(i - 1, -1, -1):
                if tokens[_j][3] != "bn" or any(
                        c in text[tokens[_j][2]:tokens[_j + 1][1]]
                        for c in "।.!?"):
                    break
                _sprev.append(words[_j])
            _hon = any(x in ("যিনি", "যাঁর", "যাঁকে", "যাঁদের",
                             "যাঁরা") for x in _sprev[:7])
            # যিনি-clause verb must be honorific
            # (যিনি এসেছিল -> এসেছিলেন, যিনি দিল -> দিলেন).
            if _hon and w not in ("আছে", "আছেন") and not (
                    w.endswith("ছিল") and _sprev
                    and _sprev[0].endswith(("টা", "টি"))) \
                    and not any(x in ("আমি", "তুমি", "সে",
                                      "তারা", "তুই", "আমরা",
                                      "তিনি", "তাঁর", "তাঁকে",
                                      "তাঁরা")
                                for x in _sprev[:4]) \
                    and w not in ("ভালো", "ছোটো", "বড়ো",
                                  "কালো", "আলো", "খেলো"):
                _vfix = None
                if w.endswith("ছিল") and len(w) > 3:
                    _vfix = w + "েন"
                elif w.endswith("ছে") and len(w) > 2:
                    _vfix = w + "ন"
                elif w.endswith("লো") and len(w) > 2:
                    _vfix = w[:-2] + "লেন"
                elif w.endswith("য়") and len(w) > 2 and \
                        _sprev and _sprev[0] in (
                            "আমাদের", "তোমাদের", "আমাকে",
                            "তোমাকে", "সবাইকে", "বই", "গান",
                            "কাজ", "কথা", "ভালো"):
                    _vfix = w[:-2] + "ন"
                elif w in ("দিল", "গেল", "এল", "হল", "করল",
                           "বলল", "শুনল", "দেখল", "পড়ল",
                           "লিখল", "খেলল", "আসল"):
                    _vfix = w + "েন"
                if _vfix:
                    issues.append(_issue(
                        st, en, w, "grammar", "bn", [_vfix],
                        severity="warning",
                        explanation="যিনি থাকলে ক্রিয়া সম্মানসূচক "
                                    "হয় (এসেছিলেন)।"))
            # যাঁর/যাঁকে/যিনি ... তার/তাকে -> তাঁর/তাঁকে.
            if _hon and w in ("তার", "তাকে", "তারা", "তাদের") \
                    and not any(x in ("সে", "ছেলে", "মেয়ে",
                                      "লোক", "বন্ধু")
                                for x in _sprev[:4]):
                issues.append(_issue(
                    st, en, w, "grammar", "bn",
                    [{"তার": "তাঁর", "তাকে": "তাঁকে",
                      "তারা": "তাঁরা", "তাদের": "তাঁদের"}[w]],
                    severity="warning",
                    explanation="যিনি/যাঁর সঙ্গে তাঁর/তাঁকে বসে।"))
            # যে ছেলে/মেয়ে ... যাঁর -> যার (non-honorific
            # antecedent takes plain relative).
            if w in ("যাঁর", "যাঁকে", "যাঁদের") and "যে" in _sprev \
                    and any(x.rstrip("টা") in (
                        "ছেলে", "মেয়ে", "লোক", "বন্ধু", "ছাত্র",
                        "ছাত্রী", "শিশু", "বাচ্চা", "কুকুর",
                        "বিড়াল") or x in (
                        "ছেলেটা", "মেয়েটা", "লোকটা", "বন্ধুটা")
                        for x in _sprev) and not any(
                        x in ("শিক্ষক", "স্যার", "ম্যাডাম",
                              "বাবা", "মা", "দাদা", "দাদি",
                              "নানা", "নানি") for x in _sprev):
                issues.append(_issue(
                    st, en, w, "grammar", "bn",
                    [{"যাঁর": "যার", "যাঁকে": "যাকে",
                      "যাঁদের": "যাদের"}[w]],
                    severity="warning",
                    explanation="সাধারণ antecedent-এ যার/যাকে "
                                "বসে, যাঁর নয়।"))
            # Measure classifier + plural (তিন লিটার দুধগুলো).
            if prev in ("লিটার", "প্যাকেট", "গ্লাস", "কেজি",
                        "বোতল", "বাক্স", "ডজন", "হালি", "শিশি",
                        "কাপ", "প্লেট", "ঝুড়ি", "বস্তা", "সের",
                        "মণ", "গজ", "হাত") and \
                    w.endswith(("গুলো", "গুলি")) and len(w) > 5:
                issues.append(_issue(
                    st, en, w, "grammar", "bn", [w[:-4]],
                    severity="warning",
                    explanation="পরিমাণ/প্যাকেট-এর পরে বহুবচন "
                                "বসে না।"))
            # Classifier stacking (তিনটা টা, একজন জন,
            # দুইজনটা).
            if w in ("টা", "টি", "জন", "খানা") and prev and \
                    prev.endswith(("টা", "টি", "জন", "খানা")) \
                    and len(prev) > 2:
                issues.append(_issue(
                    tokens[i - 1][1], en, prev + " " + w,
                    "grammar", "bn", [prev], severity="warning",
                    explanation="Classifier দুইবার বসে না।"))
            for _num in ("এক", "দুই", "তিন", "চার", "পাঁচ",
                         "ছয়", "সাত", "আট", "নয়", "দশ"):
                if w in (_num + "জনটা", _num + "জনটি"):
                    issues.append(_issue(
                        st, en, w, "grammar", "bn",
                        [_num + "জন"], severity="warning",
                        explanation="জন-এর সঙ্গে টা বসে না।"))
            # Postposition stacking (উপরে তে, বাড়িতে তে,
            # থেকে তে, আমার এর).
            if w == "তে" and prev and (prev.endswith("তে") or
                    prev in ("উপরে", "নিচে", "কাছে", "থেকে",
                             "জন্য", "জন্যে", "পরে", "আগে",
                             "ভিতরে", "বাইরে", "সামনে",
                             "পেছনে", "মধ্যে", "দিয়ে",
                             "স্কুলে", "মাঠে", "ঘরে", "অফিসে",
                             "বাজারে", "কলেজে", "বাড়িতে",
                             "বাসায়", "হাসপাতালে", "স্টেশনে",
                             "গ্রামে", "শহরে", "দোকানে")):
                issues.append(_issue(
                    tokens[i - 1][1], en, prev + " " + w,
                    "grammar", "bn", [prev], severity="warning",
                    explanation="Postposition দুইবার বসে না।"))
            if w == "এর" and prev and len(prev) > 2 and \
                    prev.endswith("র") and prev not in (
                        "আর", "পর", "ঘর", "দর"):
                issues.append(_issue(
                    tokens[i - 1][1], en, prev + " " + w,
                    "grammar", "bn", [prev], severity="warning",
                    explanation="সম্বন্ধ পদ দুইবার বসে না "
                                "(আমার বই)।"))
        if lang == "en":
            _low2 = w.lower()
            _pl2 = plow
            _nl2 = lows[i + 1] if i + 1 < len(lows) else ""
            _prof = ("doctor", "teacher", "engineer", "nurse",
                     "driver", "farmer", "singer", "writer",
                     "player", "student", "lawyer", "judge",
                     "officer", "manager", "cook", "painter",
                     "actor", "actress", "scientist", "pilot",
                     "soldier", "policeman", "businessman",
                     "professor", "dentist", "surgeon")
            if _low2 in _prof and _pl2 in (
                    "is", "are", "was", "were", "became",
                    "become", "becomes", "am"):
                _art = "an" if _low2[0] in "aeiou" else "a"
                issues.append(_issue(
                    st, en, w, "article", "en",
                    [_art + " " + _low2], severity="warning",
                    explanation="পেশার আগে a/an বসে "
                                "(is a doctor)।"))
            if _low2 in ("best", "worst", "biggest",
                         "smallest", "tallest", "fastest",
                         "slowest", "oldest", "youngest",
                         "richest", "poorest", "strongest",
                         "weakest", "happiest", "saddest",
                         "easiest", "hardest", "longest",
                         "shortest", "highest", "lowest",
                         "greatest", "finest", "brightest") \
                    and _pl2 in ("a", "an"):
                issues.append(_issue(
                    tokens[i - 1][1], en, prev + " " + w,
                    "article", "en", ["the " + _low2],
                    severity="warning",
                    explanation="Superlative-এর আগে the বসে।"))
            if _low2 == "most" and _pl2 in (
                    "is", "are", "was", "were", "seems",
                    "seemed") and _nl2:
                issues.append(_issue(
                    st, en, w, "article", "en", ["the most"],
                    severity="warning",
                    explanation="Superlative-এ the most বসে।"))
            if w in ("Sun", "Moon") and (i == 0 or any(
                    c in text[tokens[i - 1][2]:st]
                    for c in ".!?")) and _nl2 in (
                    "rises", "sets", "is", "was", "shines",
                    "looks"):
                issues.append(_issue(
                    st, en, w, "article", "en",
                    ["The " + _low2], severity="warning",
                    explanation="একটাই জিনিসে the বসে "
                                "(the sun)।"))
            if _low2 in ("piano", "guitar", "violin",
                         "flute", "harmonium", "tabla",
                         "drums", "trumpet") and _pl2 in (
                    "plays", "play", "played", "playing"):
                issues.append(_issue(
                    st, en, w, "article", "en",
                    ["the " + _low2], severity="warning",
                    explanation="বাদ্যযন্ত্রে the বসে "
                                "(plays the piano)।"))
            # Relative who/which/whom/whose slots.
            _person = ("man", "woman", "boy", "girl",
                       "teacher", "doctor", "student", "friend",
                       "lady", "gentleman", "child", "person",
                       "people", "author", "singer", "player",
                       "farmer", "driver", "nurse", "officer")
            _thing = ("book", "dog", "cat", "house", "car",
                      "pen", "bag", "phone", "computer",
                      "village", "city", "school", "tree",
                      "bird", "horse", "cow", "story",
                      "song", "movie", "film", "letter")
            if _low2 == "which" and _pl2 in _person:
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["who"],
                    severity="warning",
                    explanation="মানুষের জন্য who বসে।"))
            if _low2 == "who" and _pl2 in _thing:
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["which"],
                    severity="warning",
                    explanation="জিনিস/প্রাণীর জন্য which বসে।"))
            if _low2 == "whom" and _nl2 in (
                    "called", "came", "is", "was", "are",
                    "were", "helped", "taught", "wrote",
                    "gave", "said", "lives", "works",
                    "plays", "sings", "knows", "likes", "won",
                    "lost", "got", "took", "made", "ran",
                    "stood", "sat", "spoke", "read"):
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["who"],
                    severity="warning",
                    explanation="Subject হলে who; whom object-এ।"))
            if _low2 == "who's" and _nl2 in (
                    "bag", "book", "name", "house", "car",
                    "father", "mother", "brother", "sister",
                    "friend", "pen", "phone", "dress",
                    "voice", "handwriting"):
                issues.append(_issue(
                    st, en, w, "confusable", "en", ["whose"],
                    severity="warning",
                    explanation="মালিকানা বোঝালে whose; who's "
                                "মানে who is।"))
            # Collocations: afraid from, similar/full with,
            # prefer/senior than.
            _coll2 = None
            if _low2 == "from" and _pl2 == "afraid":
                _coll2 = "of"
            elif _low2 == "with" and _pl2 in ("similar",
                                              "full"):
                _coll2 = "to" if _pl2 == "similar" else "of"
            elif _low2 == "than" and _pl2 in (
                    "senior", "junior", "superior",
                    "inferior", "elder"):
                _coll2 = "to"
            elif _low2 == "than" and "prefer" in lows[
                    max(0, i - 4):i]:
                _coll2 = "to"
            if _coll2:
                issues.append(_issue(
                    st, en, w, "preposition", "en", [_coll2],
                    severity="warning",
                    explanation="এই শব্দের সঙ্গে এই "
                                "preposition-ই বসে।"))
        # --- 2026-12-23d teaching: zero-article institutions,
        # bn/hi conjunction+postposition doubling (warning) ---
        if lang == "en":
            _low3 = w.lower()
            _nl3 = lows[i + 1] if i + 1 < len(lows) else ""
            _p2 = lows[i - 2] if i >= 2 else ""
            # go to the school every day -> to school (role/
            # habit; a one-off building visit keeps the: only
            # habitual markers in the sentence trigger).
            if _low3 == "the" and plow == "to" and _p2 in (
                    "go", "goes", "going") and _nl3 in (
                    "school", "college", "university", "mosque",
                    "church", "temple", "madrasa") and any(
                    x in ("every", "daily", "regularly",
                          "sundays", "fridays", "saturdays",
                          "weekdays") for x in lows):
                issues.append(_issue(
                    tokens[i - 1][1], tokens[i + 1][2],
                    "to the " + _nl3, "article", "en",
                    ["to " + _nl3], severity="warning",
                    explanation="নিয়মিত যাওয়া/ভূমিকা বোঝালে "
                                "the বসে না (go to school)।"))
            # go/went to the bed -> to bed (fixed phrase).
            if _low3 == "bed" and plow == "the" and _p2 == "to" \
                    and (lows[i - 3] if i >= 3 else "") in (
                        "go", "goes", "going", "went"):
                issues.append(_issue(
                    tokens[i - 2][1], en, "to the bed",
                    "article", "en", ["to bed"],
                    severity="warning",
                    explanation="ঘুমাতে যাওয়া বোঝালে go to "
                                "bed, the বসে না।"))
            # at the home -> at home (at the home of X stays).
            if _low3 == "home" and plow == "the" and _p2 == "at" \
                    and _nl3 != "of":
                issues.append(_issue(
                    tokens[i - 2][1], en, "at the home",
                    "article", "en", ["at home"],
                    severity="warning",
                    explanation="বাড়িতে থাকা বোঝালে at home, "
                                "the বসে না।"))
        if lang in ("bn", "hi") and i + 1 < len(tokens) \
                and tokens[i + 1][3] == lang:
            _pair3 = (w, nxt_w)
            _dbl_bn = {("এবং", "আর"): "এবং",
                       ("ও", "এবং"): "ও",
                       ("কিন্তু", "তবে"): "কিন্তু",
                       ("অথবা", "কিংবা"): "অথবা",
                       ("কিংবা", "অথবা"): "কিংবা",
                       ("থেকে", "চেয়ে"): "চেয়ে",
                       ("উপরে", "ওপরে"): "উপরে",
                       ("ওপরে", "উপরে"): "ওপরে",
                       ("পর্যন্ত", "অবধি"): "পর্যন্ত",
                       ("অবধি", "পর্যন্ত"): "অবধি",
                       ("দ্বারা", "দিয়ে"): "দ্বারা"}
            _dbl_hi = {("लेकिन", "परंतु"): "लेकिन",
                       ("परंतु", "लेकिन"): "परंतु",
                       ("और", "तथा"): "और",
                       ("तथा", "और"): "तथा",
                       ("भी", "ही"): "भी",
                       ("नहीं", "मत"): "मत",
                       ("द्वारा", "से"): "द्वारा",
                       ("ऊपर", "पर"): "ऊपर",
                       ("पर", "में"): "में",
                       ("हमलोगों", "लोग"): "हम लोग"}
            _dbl = _dbl_bn if lang == "bn" else _dbl_hi
            if _pair3 in _dbl:
                issues.append(_issue(
                    st, nxt_tok[2], w + " " + nxt_w,
                    "grammar", lang, [_dbl[_pair3]],
                    severity="warning",
                    explanation="একই অর্থের দুই শব্দ পরপর "
                                "বসে না।"))
        # --- 2026-12-23e teaching: bn plural subject +
        # honorific verb, bn/hi habitual + past, hi ergative
        # ने, hi dative चाहिए (all warning, accept-only) ---
        if lang == "bn":
            _nw5 = _norm_bn(w)
            _before5 = words[max(0, i - 4):i]
            # ছেলেরা খেলছেন -> খেলছে: রা-plural subject takes
            # the plain verb. তাঁরা/যাঁরা (honorific plural)
            # and আমরা/তোমরা (own endings) never match; a
            # clause marker (যে তিনি আসবেন) blocks it.
            # Respected-group plurals keep the honorific
            # verb (শিক্ষকরা/মহিলারা বসেন) and never match.
            _honhead5 = {_norm_bn(y) for y in (
                "শিক্ষক", "মহিলা", "নারী", "অতিথি",
                "ডাক্তার", "অধ্যাপক", "ভদ্রলোক", "মন্ত্রী",
                "কর্মকর্তা", "বিচারক", "ইমাম", "পরিচালক",
                "অধ্যক্ষ", "প্রধান", "চেয়ারম্যান", "স্যার",
                "ম্যাডাম", "বাবা", "মা", "দাদা", "নানা",
                "চাচা", "মামা", "খালা", "ফুফু", "আপা",
                "ভাইয়া")}
            if any(_norm_bn(x).endswith(_norm_bn("রা"))
                   and (_norm_bn(x)[:-3]
                        if _norm_bn(x).endswith(
                            _norm_bn("েরা"))
                        else _norm_bn(x)[:-2])
                   not in _honhead5
                   and _norm_bn(x) not in {
                       _norm_bn(y) for y in (
                           "তাঁরা", "যাঁরা", "এঁরা", "ওঁরা",
                           "আমরা", "তোমরা")}
                   for x in _before5) and not any(
                       _norm_bn(x) in {
                           _norm_bn(y) for y in (
                               "যে", "তিনি", "আপনি", "যখন",
                               "যদি")} for x in _before5):
                for _suf5, _rep5 in (
                        ("চ্ছেন", "চ্ছে"), ("ছেন", "ছে"),
                        ("লেন", "ল"), ("বেন", "বে"),
                        ("তেন", "ত")):
                    _nsuf5 = _norm_bn(_suf5)
                    if _nw5.endswith(_nsuf5) and \
                            len(_nw5) > len(_nsuf5) + 1:
                        issues.append(_issue(
                            st, en, w, "grammar", "bn",
                            [_nw5[:-len(_nsuf5)]
                             + _norm_bn(_rep5)],
                            severity="warning",
                            explanation="রা-বহুবচন কর্তার সঙ্গে "
                                        "সাধারণ ক্রিয়া বসে "
                                        "(ছেলেরা খেলছে)।"))
                        break
            # প্রতিদিন/রোজ + past-perfect -> present habit.
            # গত সপ্তাহে প্রতিদিন গিয়েছিলাম is a past habit
            # report and stays untouched.
            if any(x in words for x in (
                    "প্রতিদিন", "রোজ", "নিয়মিত",
                    "সাধারণত")) and not any(
                        x in words for x in (
                            "গত", "আগের", "তখন")):
                _hab5 = {
                    "উঠেছিলাম": "উঠি", "উঠেছিল": "ওঠে",
                    "গিয়েছিলাম": "যাই", "গিয়েছিল": "যায়",
                    "পড়েছিলাম": "পড়ি", "পড়েছিল": "পড়ে",
                    "খেয়েছিলাম": "খাই", "খেয়েছিল": "খায়",
                    "এসেছিলাম": "আসি", "এসেছিল": "আসে",
                    "করেছিলাম": "করি", "করেছিল": "করে",
                    "দেখেছিলাম": "দেখি", "দেখেছিল": "দেখে",
                    "ঘুমিয়েছিলাম": "ঘুমাই",
                    "ঘুমিয়েছিল": "ঘুমায়",
                    "লিখেছিলাম": "লিখি", "লিখেছিল": "লেখে",
                    "শুনেছিলাম": "শুনি", "শুনেছিল": "শোনে",
                    "খেলেছিলাম": "খেলি", "খেলেছিল": "খেলে",
                    "বসেছিলাম": "বসি", "বসেছিল": "বসে",
                }
                _hab5 = {_norm_bn(k): _norm_bn(v)
                         for k, v in _hab5.items()}
                if _nw5 in _hab5:
                    issues.append(_issue(
                        st, en, w, "tense", "bn",
                        [_hab5[_nw5]], severity="warning",
                        explanation="প্রতিদিন/রোজ থাকলে "
                                    "বর্তমান কাল হয় "
                                    "(প্রতিদিন উঠি)।"))
        if lang == "hi":
            _n1 = words[i + 1] if i + 1 < len(words) else ""
            _n2 = words[i + 2] if i + 2 < len(words) else ""
            # वह किताब पढ़ा -> उसने किताब पढ़ी: transitive
            # perfective needs ने; verb agrees with object.
            _erg5 = {"वह": "उसने", "यह": "इसने",
                     "तुम": "तुमने", "आप": "आपने"}
            _trans5 = {"पढ़ा": "पढ़ी", "खाया": "खाई",
                       "लिखा": "लिखी", "देखा": "देखी",
                       "सुना": "सुनी", "किया": "की",
                       "लिया": "ली", "दिया": "दी",
                       "पिया": "पी", "बनाया": "बनाई",
                       "खरीदा": "खरीदी", "सीखा": "सीखी"}
            _fem5 = {"किताब", "चिट्ठी", "कहानी", "फिल्म",
                     "चाय", "रोटी", "हिंदी", "गाड़ी", "दवा"}
            _masc5 = {"खाना", "काम", "पानी", "दूध", "फल",
                      "पत्र", "गाना", "घर", "सामान"}
            if w in _erg5 and _n2 in _trans5 and (
                    _n1 in _fem5 or _n1 in _masc5) and (
                    words[i + 3] if i + 3 < len(words)
                    else "") not in ("हुआ", "हुई"):
                _v5 = _trans5[_n2] if _n1 in _fem5 else _n2
                issues.append(_issue(
                    st, tokens[i + 2][2],
                    w + " " + _n1 + " " + _n2,
                    "grammar", "hi",
                    [_erg5[w] + " " + _n1 + " " + _v5],
                    severity="warning",
                    explanation="सकर्मक भूतकाल में कर्ता के "
                                "साथ ने लगता है "
                                "(उसने किताब पढ़ी)।"))
            # मैं पानी चाहिए -> मुझे पानी चाहिए (dative).
            # मैं तुम्हें चाहिए (I am needed) never matches.
            _chah5 = {"मैं": "मुझे", "वह": "उसे", "यह": "इसे",
                      "तुम": "तुम्हें", "आप": "आपको",
                      "हम": "हमें"}
            if w in _chah5 and _n2 == "चाहिए" and _n1 \
                    and _n1 not in (
                        "तुम्हें", "मुझे", "उसे", "हमें",
                        "आपको", "इसे", "को", "ने"):
                issues.append(_issue(
                    st, tokens[i + 2][2],
                    w + " " + _n1 + " चाहिए",
                    "grammar", "hi",
                    [_chah5[w] + " " + _n1 + " चाहिए"],
                    severity="warning",
                    explanation="चाहिए के साथ मुझे/उसे "
                                "लगता है (मुझे पानी "
                                "चाहिए)।"))
            # रोज़/हर दिन + past -> present habitual.
            # पिछले हफ्ते रोज़ गया is past report, blocked.
            if any(x in words for x in (
                    "रोज़", "रोज", "प्रतिदिन")) or any(
                        words[j] == "हर"
                        and j + 1 < len(words)
                        and words[j + 1] == "दिन"
                        for j in range(len(words))):
                if not any(x in words for x in (
                        "पिछले", "पिछला", "गत", "पहले")):
                    _subj5 = next(
                        (x for x in words if x in (
                            "मैं", "वह", "यह", "तुम", "आप",
                            "हम")), "")
                    _habhi5 = {
                        "गया": {"मैं": "जाता हूँ",
                                "वह": "जाता है",
                                "यह": "जाता है",
                                "तुम": "जाते हो",
                                "आप": "जाते हैं",
                                "हम": "जाते हैं"},
                        "आया": {"मैं": "आता हूँ",
                                "वह": "आता है",
                                "यह": "आता है",
                                "तुम": "आते हो",
                                "आप": "आते हैं",
                                "हम": "आते हैं"},
                        "उठा": {"मैं": "उठता हूँ",
                                "वह": "उठता है",
                                "यह": "उठता है",
                                "तुम": "उठते हो",
                                "आप": "उठते हैं",
                                "हम": "उठते हैं"},
                        "सोया": {"मैं": "सोता हूँ",
                                 "वह": "सोता है",
                                 "यह": "सोता है",
                                 "तुम": "सोते हो",
                                 "आप": "सोते हैं",
                                 "हम": "सोते हैं"},
                    }
                    if w in _habhi5 and _subj5 in \
                            _habhi5[w]:
                        _end5 = en
                        _word5 = w
                        if _n1 in ("था", "थी", "थे"):
                            _end5 = tokens[i + 1][2]
                            _word5 = w + " " + _n1
                        issues.append(_issue(
                            st, _end5, _word5, "tense",
                            "hi", [_habhi5[w][_subj5]],
                            severity="warning",
                            explanation="रोज़/हर दिन के "
                                        "साथ वर्तमान काल "
                                        "होता है (रोज़ "
                                        "जाता है)।"))
        # --- 2026-12-23f teaching: bn infinitive+জন্য /
        # ordinal / passive person / গুলোটি stacking, en
        # instrument by->with, at+weekday, on the morning,
        # hi oblique-plural subject, कि subjunctive,
        # missing ं before postposition (warning only) ---
        if lang == "bn":
            _nw6 = _norm_bn(w)
            _nn6 = _norm_bn(nxt_w) if nxt_tok and \
                nxt_tok[3] == "bn" else ""
            _inf6 = {"খেতে": "খাওয়ার", "পড়তে": "পড়ার",
                     "খেলতে": "খেলার", "দেখতে": "দেখার",
                     "যেতে": "যাওয়ার", "আসতে": "আসার",
                     "করতে": "করার", "লিখতে": "লেখার",
                     "শিখতে": "শেখার", "কিনতে": "কেনার",
                     "বসতে": "বসার", "ঘুমাতে": "ঘুমানোর",
                     "হাঁটতে": "হাঁটার", "গাইতে": "গাওয়ার",
                     "নাচতে": "নাচার", "রাঁধতে": "রাঁধার",
                     "খাওয়াতে": "খাওয়ানোর",
                     "পড়াতে": "পড়ানোর", "শুনতে": "শোনার",
                     "বলতে": "বলার", "চলতে": "চলার",
                     "থাকতে": "থাকার", "দিতে": "দেওয়ার",
                     "নিতে": "নেওয়ার", "পেতে": "পাওয়ার"}
            _inf6 = {_norm_bn(k): _norm_bn(v)
                     for k, v in _inf6.items()}
            if _nw6 in _inf6 and _nn6 == _norm_bn("জন্য") \
                    and nxt_tok:
                issues.append(_issue(
                    st, nxt_tok[2], w + " " + nxt_w,
                    "grammar", "bn",
                    [_inf6[_nw6] + " " + _norm_bn("জন্য")],
                    severity="warning",
                    explanation="জন্য-এর আগে ক্রিয়ার "
                                "ষষ্ঠী রূপ বসে "
                                "(খাওয়ার জন্য)।"))
            _ord6 = {"একতম": "প্রথম", "দুইতম": "দ্বিতীয়",
                     "তিনতম": "তৃতীয়", "চারতম": "চতুর্থ",
                     "পাঁচতম": "পঞ্চম", "ছয়তম": "ষষ্ঠ",
                     "সাততম": "সপ্তম", "আটতম": "অষ্টম",
                     "নয়তম": "নবম", "দশতম": "দশম"}
            _ord6 = {_norm_bn(k): _norm_bn(v)
                     for k, v in _ord6.items()}
            if _nw6 in _ord6:
                issues.append(_issue(
                    st, en, w, "grammar", "bn",
                    [_ord6[_nw6]], severity="warning",
                    explanation="ক্রমবাচক শব্দের প্রমিত "
                                "রূপ এটি।"))
            if _nw6 in {_norm_bn(x) for x in (
                    "হয়েছি", "হয়েছো", "হয়েছিস",
                    "হয়েছেন")} and _norm_bn(prev) in {
                    _norm_bn(x) for x in (
                        "করা", "লেখা", "দেওয়া", "পাঠানো",
                        "বলা", "কেনা", "বানানো", "ছাপা",
                        "রান্না", "শেষ", "ঠিক", "বন্ধ",
                        "খোলা")}:
                issues.append(_issue(
                    st, en, w, "grammar", "bn",
                    [_norm_bn("হয়েছে")],
                    severity="warning",
                    explanation="কর্মবাচ্যে হয়েছে বসে "
                                "(কাজটা করা হয়েছে)।"))
            for _suf6 in ("গুলোটি", "গুলোটা"):
                _ns6 = _norm_bn(_suf6)
                if _nw6.endswith(_ns6) and \
                        len(_nw6) > len(_ns6):
                    issues.append(_issue(
                        st, en, w, "grammar", "bn",
                        [_nw6[:-2]], severity="warning",
                        explanation="গুলো-এর পরে টি/টা "
                                    "বসে না।"))
                    break
        if lang == "en":
            _low6 = w.lower()
            _nl6 = lows[i + 1] if i + 1 < len(lows) else ""
            _n26 = lows[i + 2] if i + 2 < len(lows) else ""
            _inst6 = ("pen", "pencil", "knife", "brush",
                      "key", "spoon", "fork", "scissors",
                      "hammer", "needle", "stick")
            if _low6 == "by" and any(x in (
                    "written", "cut", "painted", "drawn",
                    "opened", "locked", "eaten", "signed",
                    "drew", "ate", "wrote", "paints",
                    "writes", "cuts")
                    for x in lows[max(0, i - 5):i]) \
                    and (_nl6 in _inst6 or (
                        _nl6 in ("a", "an", "the")
                        and _n26 in _inst6)):
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["with"],
                    severity="warning",
                    explanation="যন্ত্র বোঝালে by নয়, "
                                "with বসে (written "
                                "with a pen)।"))
            if _low6 == "at" and _nl6 in (
                    "monday", "tuesday", "wednesday",
                    "thursday", "friday", "saturday",
                    "sunday"):
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["on"],
                    severity="warning",
                    explanation="বারের আগে on বসে "
                                "(on Friday)।"))
            if _low6 == "on" and _nl6 == "the" and \
                    _n26 in ("morning", "afternoon",
                             "evening"):
                issues.append(_issue(
                    st, en, w, "grammar", "en", ["in"],
                    severity="warning",
                    explanation="in the morning/"
                                "afternoon/evening "
                                "বসে।"))
        if lang == "hi":
            _n16 = words[i + 1] if i + 1 < len(words) else ""
            _obl6 = {"लड़कों": "लड़के", "छात्रों": "छात्र",
                     "बच्चों": "बच्चे", "लोगों": "लोग",
                     "दोस्तों": "दोस्त",
                     "लड़कियों": "लड़कियाँ",
                     "किताबों": "किताबें",
                     "मज़दूरों": "मज़दूर",
                     "किसानों": "किसान",
                     "महिलाओं": "महिलाएँ",
                     "गाँवों": "गाँव", "शहरों": "शहर"}
            if w in _obl6 and _n16 in (
                    "आए", "गए", "आईं", "गईं", "हैं", "थे",
                    "खेल", "पढ़", "खड़े", "बैठे", "रहे",
                    "रही", "कर", "खा", "पी", "सो", "उठे",
                    "चले", "अच्छे", "बड़े", "छोटे", "खुश",
                    "आया", "गया"):
                issues.append(_issue(
                    st, en, w, "grammar", "hi",
                    [_obl6[w]], severity="warning",
                    explanation="परसर्ग के बिना कर्ता "
                                "का सीधा बहुवचन आता "
                                "है (लड़के आए)।"))
            _noan6 = {"लड़को": "लड़कों", "बच्चो": "बच्चों",
                      "छात्रो": "छात्रों",
                      "दोस्तो": "दोस्तों",
                      "किताबो": "किताबों",
                      "लड़कियो": "लड़कियों",
                      "लोगो": "लोगों"}
            if w in _noan6 and _n16 in (
                    "को", "ने", "में", "से", "पर", "के",
                    "की", "का", "द्वारा", "लिए"):
                issues.append(_issue(
                    st, en, w, "grammar", "hi",
                    [_noan6[w]], severity="warning",
                    explanation="परसर्ग से पहले "
                                "बहुवचन में ं लगता "
                                "है (लड़कों को)।"))
            # चाहता है कि तुम जाते हो -> जाओ (subjunctive)
            _pron6 = prev if prev in (
                "मैं", "तुम", "वह", "यह", "हम", "आप",
                "वे", "ये") else ""
            _ki6 = words[i - 2] if i >= 2 else ""
            if _pron6 and _ki6 == "कि" and any(
                    x in words[:i - 2] for x in (
                        "चाहता", "चाहती", "चाहते")) \
                    and _n16 in ("है", "हैं", "हूँ", "हो"):
                _stem6 = None
                for _s6 in ("जा", "आ", "कर", "पढ़", "खा",
                            "दे", "ले", "रह", "बोल", "खेल",
                            "सीख", "लिख", "देख", "सुन",
                            "पी", "सो", "उठ", "बैठ", "चल",
                            "मिल"):
                    if w in (_s6 + "ता", _s6 + "ते",
                             _s6 + "ती"):
                        _stem6 = _s6
                        break
                if _stem6:
                    _sp6 = {"दे": ("दूँ", "दो", "दे", "दें"),
                            "ले": ("लूँ", "लो", "ले", "लें"),
                            "पी": ("पिऊँ", "पियो", "पिए",
                                   "पिएँ"),
                            "सो": ("सोऊँ", "सोओ", "सोए",
                                   "सोएँ")}
                    if _stem6 in _sp6:
                        _forms6 = _sp6[_stem6]
                    elif _stem6.endswith(("ा", "आ")):
                        _forms6 = (_stem6 + "ऊँ",
                                   _stem6 + "ओ",
                                   _stem6 + "ए",
                                   _stem6 + "एँ")
                    else:
                        # consonant stem: पढ़ूँ/पढ़ो/पढ़े/पढ़ें
                        _forms6 = (_stem6 + "ूँ",
                                   _stem6 + "ो",
                                   _stem6 + "े",
                                   _stem6 + "ें")
                    _want6 = _forms6[
                        0 if _pron6 == "मैं" else
                        1 if _pron6 == "तुम" else
                        2 if _pron6 in ("वह", "यह")
                        else 3]
                    if nxt_tok:
                        issues.append(_issue(
                            st, nxt_tok[2],
                            w + " " + nxt_w, "grammar",
                            "hi", [_want6],
                            severity="warning",
                            explanation="चाहता है कि "
                                        "के बाद विधिलिङ् "
                                        "आता है (कि तुम "
                                        "जाओ)।"))
    return issues


class BnEnChecker:
    """Bengali + English check over one text (mixed text is fine)."""

    def __init__(self, bn_words: set[str] | None = None,
                 en_words: set[str] | None = None,
                 personal: set[str] | None = None,
                 bn_flags: dict[str, frozenset[str]] | None = None,
                 en_flags: dict[str, frozenset[str]] | None = None,
                 bn_affix: AffixRules | None = None,
                 en_affix: AffixRules | None = None,
                 strict: bool = False,
                 long_sentence_words: int = 30,
                 hi_checker=None):
        self.bn = SpellChecker(bn_words or set(), "bn", personal,
                               bn_flags, bn_affix, strict)
        self.en = SpellChecker(en_words or set(), "en", personal,
                               en_flags, en_affix, strict)
        # Hindi loads lazily on first Devanagari token (language
        # pack model: RAM/startup only for languages in use).
        self._hi = hi_checker
        self._hi_tried = hi_checker is not None
        self._personal = personal
        self.long_sentence_words = long_sentence_words
        # Generic language packs (features/languages.py registry):
        # lazy-loaded only when their script appears or the user
        # selects the language. Core bn/en/hi behaviour unchanged.
        self._packs: dict[str, SpellChecker | None] = {}
        self.selected_languages: list[str] = []

    def set_languages(self, codes: list[str]) -> list[str]:
        """User-selected languages (locale defaults or manual).
        Ambiguous scripts (Latin/Devanagari/Arabic/Cyrillic/
        Bengali) are then checked against the selected pack too.
        Returns codes whose pack data is present."""
        self.selected_languages = list(codes)
        return [c for c in codes if self.pack_checker(c) is not None]

    def pack_checker(self, code: str):
        """Lazy generic pack loader: registry entry + data file
        is all a new language needs. Blocked/segmenter languages
        and missing data return None (never flagged)."""
        if code in self._packs:
            return self._packs[code]
        checker = None
        try:
            from features.languages import LANGUAGES
        except Exception:
            LANGUAGES = {}
        lang = LANGUAGES.get(code)
        if lang and lang.dic_stem and lang.status in ("pack", "core"):
            words, flags, affix = _load_language(lang.dic_stem)
            if words:
                checker = SpellChecker(words, code, self._personal,
                                       flags, affix)
                checker.freq_rank = _load_freq(
                    f"{code}_freq.txt", code)
                checker.extra = _load_extra(f"{code}_extra.txt")
        self._packs[code] = checker
        return checker

    def _generic_issues(self, text: str, issues: list) -> list:
        """Spelling warnings for non-core languages.

        Unique-script packs present on disk check automatically
        (Tamil, Telugu, Kannada, Gujarati, Gurmukhi, Sinhala,
        Hangul, Tibetan...). Ambiguous scripts check only when
        the user selected that language, and a word known in the
        selected pack removes the core-language flag. Unknown
        script / missing pack = never flagged. Generic packs are
        warning-only: a correct rare word/name must never become
        a red error (robustness rule)."""
        try:
            from features.languages import (LANGUAGES,
                                            SCRIPT_DEFAULT_LANG,
                                            script_of, tokens as _ltoks)
        except Exception:
            return issues
        by_start = {i.start: i for i in issues}
        drop: set[int] = set()
        extra_issues: list = []
        selected = [c for c in self.selected_languages
                    if c not in ("bn", "en", "hi")]
        sel_by_script: dict[str, str] = {}
        for code in selected:
            lang = LANGUAGES.get(code)
            if lang:
                sel_by_script.setdefault(lang.script, code)
        no_space = {"thai", "lao", "khmer", "myanmar", "han",
                    "japanese", "tibetan"}
        for w, start, end, _lang in _ltoks(text):
            if any(ch.isdigit() for ch in w) or len(w) < 2:
                continue
            script = script_of(w)
            if script in ("han", "japanese"):
                continue  # segmenter languages: never flag
            code = sel_by_script.get(script)
            if code is None and script not in (
                    "bengali", "devanagari", "arabic", "latin",
                    "cyrillic"):
                code = SCRIPT_DEFAULT_LANG.get(script)
            if not code or code in ("bn", "en", "hi"):
                continue
            checker = self.pack_checker(code)
            if checker is None or not checker.words:
                continue
            if script in no_space and len(w) > 24:
                continue  # unsegmented sentence run, not a word
            if checker.known(w):
                # Drop core flags on the word or on sub-tokens of
                # it (core tokeniser splits Latin Extended
                # Additional letters like Yoruba ṣ/ẹ/ọ, so a
                # known pack word can carry fragment flags; it
                # also splits at modifier letters like Yucatec
                # Maya ʼ, leaving a bogus English contraction
                # flag on the tail fragment, e.g. ixiʼim -> im).
                for i in issues:
                    if start <= i.start and i.end <= end and (
                            i.kind in ("spelling",
                                       "capitalization",
                                       "contraction")
                            # Fragment-only grammar flags (core
                            # split "a" off Sicilian aḍḍumirà and
                            # article-checked it) also go; a
                            # whole-word article flag stays.
                            or (i.kind == "article"
                                and (i.start, i.end)
                                != (start, end))):
                        drop.add(i.start)
                continue
            sugs = checker.suggest(w)
            if start in by_start:
                old = by_start[start]
                if old.kind == "spelling" and sugs:
                    old.suggestions = sugs
                    old.lang = code
                    old.severity = "warning"
                    # Core may have flagged only a fragment
                    # (split at Latin Extended Additional
                    # letters like Igbo ị/ọ/ụ): widen the
                    # issue to the whole pack token.
                    old.word = w
                    old.end = end
                continue
            if sugs and any(start <= i.start and i.end <= end
                            and i.kind == "spelling"
                            for i in issues):
                # Core flagged a fragment of this word (split at
                # Latin Extended Additional letters): replace
                # fragment red flags with one pack warning.
                for i in issues:
                    if start <= i.start and i.end <= end and \
                            i.kind in ("spelling",
                                       "capitalization"):
                        drop.add(i.start)
                extra_issues.append(_issue(
                    start, end, w, "spelling", code, sugs,
                    severity="warning",
                    explanation="শব্দটা এই ভাষার অভিধানে পাওয়া "
                                "যায়নি — বানান ভুল হতে পারে।"))
                continue
            if script in ("bengali", "devanagari", "latin"):
                # Core already judged plain words. But a
                # selected-pack word with non-ASCII Latin
                # letters (Igbo ị/ọ/ụ, Yoruba ṣ/ẹ) splits in
                # the core tokeniser and may get no core flag
                # at all: warn (never error) if the pack has
                # a suggestion.
                if script == "latin" and sugs and any(
                        ord(ch) > 0x7F for ch in w):
                    extra_issues.append(_issue(
                        start, end, w, "spelling", code, sugs,
                        severity="warning",
                        explanation="শব্দটা এই ভাষার অভিধানে "
                                    "পাওয়া যায়নি — বানান ভুল "
                                    "হতে পারে।"))
                continue
            extra_issues.append(_issue(
                start, end, w, "spelling", code, sugs,
                severity="warning",
                explanation="শব্দটা এই ভাষার অভিধানে পাওয়া "
                            "যায়নি — বানান ভুল হতে পারে।"))
        return [i for i in issues if i.start not in drop] + extra_issues

    @property
    def hi(self):
        if not self._hi_tried:
            self._hi_tried = True
            self._hi = _load_hindi(self._personal)
        return self._hi

    @property
    def strict(self) -> bool:
        return self.bn.strict

    @strict.setter
    def strict(self, value: bool) -> None:
        self.bn.strict = self.en.strict = bool(value)

    def stats(self, text: str) -> dict:
        return text_stats(text)

    def thesaurus_hits(self, text: str, limit: int = 5) -> list[Issue]:
        """Optional word-choice suggestions (info level, never an
        error): words in *text* that have thesaurus alternatives."""
        out: list[Issue] = []
        seen: set[str] = set()
        for w, start, end, lang in _tokens(text):
            syns = synonyms(w)
            if syns and w.lower() not in seen:
                seen.add(w.lower())
                out.append(_issue(start, end, w, "word-choice", lang,
                                  syns, severity="info"))
            if len(out) >= limit:
                break
        return out

    def check(self, text: str) -> list[Issue]:
        tokens = _tokens(text)
        issues = _rule_issues(text, tokens, self.strict,
                              self.long_sentence_words,
                              bn_checker=self.bn,
                              en_checker=self.en)
        if any(t[3] == "hi" for t in tokens):
            issues += _hi_grammar_issues(text, tokens)
        # Urdu grammar only when Urdu is user-selected (Arabic
        # script is shared with Arabic/Persian/Pashto).
        if "ur" in self.selected_languages and \
                any(t[3] == "ur" for t in tokens):
            issues += _ur_grammar_issues(text, tokens)
        # Arabic grammar only when Arabic is user-selected and
        # Urdu is not (same script; ambiguous selection stays
        # silent rather than guessing the language).
        if "ar" in self.selected_languages and \
                "ur" not in self.selected_languages and \
                any(t[3] == "ur" for t in tokens):
            issues += _ar_grammar_issues(text, tokens)
        issues += _bn_en_extra_issues(text, tokens)
        # Orthographically impossible forms the suffix heuristic
        # used to wave through (একসঙ্গেে, তোমার, অামি, শক্;
        # English triple letters graciouss/brasss). Direct-known
        # taught forms (আল্লাহ্) are exempt — never flag correct.
        _covered0 = {i.start for i in issues}
        for ti, (w, start, end, lang) in enumerate(tokens):
            if start in _covered0:
                continue
            if lang == "bn":
                nw = _norm_bn(w)
                bad, repair = _bn_orthographic(nw)
                direct = nw in self.bn.words or nw in self.bn.extra \
                    or nw in BN_COMMON \
                    or nw.lower() in self.bn.personal
                if bad and not direct:
                    sug = []
                    if repair and self.bn.known(repair):
                        sug.append(repair)
                    prev_w = tokens[ti - 1][0] if ti and \
                        tokens[ti - 1][3] == lang else None
                    next_w = tokens[ti + 1][0] \
                        if ti + 1 < len(tokens) \
                        and tokens[ti + 1][3] == lang else None
                    for s in self.bn.suggest(
                            w, prev_word=prev_w, next_word=next_w):
                        if s not in sug:
                            sug.append(s)
                    issues.append(_issue(
                        start, end, w, "spelling", "bn", sug[:5],
                        severity="warning" if nw.endswith("্")
                        else "error",
                        explanation="এইভাবে বর্ণ বসে না — বানানটা "
                                    "ভুল হয়েছে।"))
            if lang == "bn" and _norm_bn(w).endswith("ছ") \
                    and len(_norm_bn(w)) >= 3 \
                    and _norm_bn(w) not in self.bn.words \
                    and _norm_bn(w) not in self.bn.extra \
                    and _norm_bn(w) not in BN_COMMON:
                # Bare ছ-final verb form (করছ/করেছ/আনছ) is
                # colloquial, not প্রমিত (করছো/করেছো/আনছো).
                # Direct words মাছ/গাছ are exempt above.
                # Subject person ranks first (আমরা যাচ্ছ ->
                # যাচ্ছি, তুই যাচ্ছ -> যাচ্ছিস).
                _sug21 = self.bn.suggest(w)
                _subj21 = None
                for _t21 in reversed(tokens[max(0, ti - 4):ti]):
                    if _t21[3] != "bn":
                        break
                    if _norm_bn(_t21[0]) in {
                            _norm_bn(x) for x in (
                                "আমি", "আমরা", "তুমি", "তোমরা",
                                "আপনি", "আপনারা", "সে", "তারা",
                                "তিনি", "তুই")}:
                        _subj21 = _norm_bn(_t21[0])
                        break
                _end21 = {
                    "আমি": "ি", "আমরা": "ি", "তুমি": "ো",
                    "তোমরা": "ো", "আপনি": "েন",
                    "আপনারা": "েন", "তিনি": "েন",
                    "সে": "ে", "তারা": "ে", "তুই": "িস"}
                if _subj21 in _end21:
                    _form21 = _norm_bn(w) + _end21[_subj21]
                    if _form21 in _sug21:
                        _sug21.remove(_form21)
                    _sug21.insert(0, _form21)
                issues.append(_issue(
                    start, end, w, "spelling", "bn",
                    _sug21, severity="warning",
                    explanation="প্রমিত রূপে শেষে ছি/ছে/ছো/ছেন "
                                "হয়, শুধু ছ নয়।"))
            elif lang == "en" and not (
                    w.isupper() or w[:1].isupper()
                    or any(ch.isupper() for ch in w[1:])) and (
                    # IEEE (EEE) / Dutchess (ss) are names, not
                    # triple-letter typos (round 3 measure).
                    re.search(r"(.)\1\1", w.lower())
                    or (w.lower().endswith("ss")
                        and w.lower() not in self.en.freq_rank
                        and self.en.known(w.lower()[:-1]))) \
                    and w.lower() not in self.en.words \
                    and w.lower() not in self.en.extra \
                    and w.lower() not in EN_COMMON:
                # Triple letter (brasss) or s added to an
                # s-final word (graciouss/nervouss); corpus-
                # attested ss words (discuss/swiss) exempt.
                issues.append(_issue(
                    start, end, w, "spelling", "en",
                    self.en.suggest(w),
                    explanation="একই অক্ষর এভাবে পরপর বসে না।"))
        # A token already covered by a rule issue (contraction,
        # variant, ...) must not also get a spelling issue.
        covered = {i.start for i in issues}
        # Same unknown word used consistently in one text is most
        # often a name/term, not a repeated typo (round 2 measure).
        from collections import Counter as _Counter
        _same = _Counter(t[0].lower() for t in tokens)
        prev: tuple[str, int, int] | None = None
        for ti, (w, start, end, lang) in enumerate(tokens):
            if lang == "ur":
                # Urdu pack is warning-only via _generic_issues
                # when selected (batch 3, CC BY-SA wordlist):
                # core loop never red-flags it.
                prev = (w, start, end)
                continue
            # Not a dict literal: {"hi": self.hi} would evaluate
            # the property for every token and load the Hindi
            # pack even for bn/en-only text (RAM rule).
            checker = self.bn if lang == "bn" else \
                self.hi if lang == "hi" else self.en
            if checker is None or not checker.words:
                prev = (w, start, end)
                continue
            between = text[prev[2]:start] if prev else ""
            if (prev and prev[0].lower() == w.lower() and len(w) > 1
                    and _norm_bn(w) not in BN_REDUPLICATION \
                    and not (lang == "bn" and _norm_bn(w).endswith(
                        tuple(_norm_bn(x) for x in (
                            "ে", "য়", "তে", "কে"))))
                    # Infinitive reduplication is correct usage:
                    # করতে করতে, যেতে যেতে, হাঁটতে হাঁটতে...
                    and not (lang == "bn"
                             and _norm_bn(w).endswith("তে"))
                    # A number between the pair ("in 1960 in
                    # Rome") means they are not adjacent words.
                    and not any(ch.isdigit() for ch in between)
                    and not re.search(r"[।.!?]", between)):
                _org21 = ti + 1 < len(tokens) and \
                    _norm_bn(tokens[ti + 1][0]).startswith(
                        tuple(_norm_bn(x) for x in (
                            "ফাউন্ডেশন", "স্কুল", "কলেজ",
                            "বিশ্ববিদ্যালয়", "কোম্পানি",
                            "ইনস্টিটিউট", "হাসপাতাল"))) or \
                    ti + 1 < len(tokens) and \
                    _norm_bn(tokens[ti + 1][0]) in {
                        _norm_bn(x) for x in (
                            "ফাউন্ডেশন", "স্কুল", "কলেজ",
                            "বিশ্ববিদ্যালয়", "কোম্পানি",
                            "ইনস্টিটিউট", "হাসপাতাল",
                            "Foundation", "School",
                            "College", "University")}
                issues.append(_issue(
                    prev[1], end, w, "repeated", lang, [w],
                    severity="error" if checker.known(w)
                    and not _org21 else "warning"))
            elif start in covered or any(ch.isdigit() for ch in w) \
                    or (start > 0 and text[start - 1].isdigit()) \
                    or (end < len(text) and text[end].isdigit()):
                pass  # numbers (৫০০, 500, 10:30 parts) are not words
            elif lang == "bn" and _norm_bn(w) in BN_VARIANTS:
                pass  # প্রচলিত রূপ: strict-only (rule above), else ok
            elif lang == "bn" and not self.strict and any(
                    _norm_bn(w).endswith(_norm_bn(suf))
                    and _norm_bn(w)[:-len(_norm_bn(suf))]
                    in BN_VARIANTS
                    for suf in ("গুলো", "গুলি", "দের", "টার", "টির",
                                "টা", "টি", "কে", "এর", "তে", "য়",
                                "রা", "র", "ে")
                    if len(_norm_bn(w)) > len(_norm_bn(suf)) + 2):
                pass  # inflected প্রচলিত রূপ: শ্রেণীর, কাহিনীর
            elif lang in ("bn", "en") and checker.words \
                    and checker.known(w) and \
                    not (w in checker.words
                         or w.lower() in checker.words
                         or _norm_bn(w) in checker.words
                         or w in checker.extra
                         or w.lower() in checker.extra
                         or _norm_bn(w) in checker.extra
                         or w in BN_COMMON
                         or _norm_bn(w) in BN_COMMON
                         or w.lower() in EN_COMMON
                         or checker.freq_rank.get(
                             w, checker.freq_rank.get(
                                 w.lower(), checker.freq_rank.get(
                                     _norm_bn(w), 99999))) < 25000
                         or (lang == "en" and w.lower().endswith(
                             ("s", "es", "ed", "ing"))
                             and (w.lower().rstrip("s") in
                                  checker.words
                                  or w.lower()[:-2] in checker.words
                                  or w.lower()[:-3] in checker.words
                                  or w.lower()[:-3] + "e" in
                                  checker.words))
                         or (lang == "bn"
                             and _norm_bn(w) in BN_VARIANTS)) \
                    and len(w) >= 4 and not w[:1].isupper() \
                    and not (lang == "bn" and _norm_bn(w).endswith(
                        tuple(_norm_bn(x) for x in (
                            "ে", "য়", "তে", "কে", "এর", "র",
                            "গুলো", "গুলি", "টি", "টা", "দের",
                            "ছি", "ছে", "ছেন", "লাম", "লেন",
                            "বো", "বে", "বেন")))):
                # Round 18 suspicious-known: heuristic suffix
                # stripping waves typos through (famly=fam+ly,
                # evaning=Evan+ing, ঘোড়, খেলত, বক্ততা) when the
                # word itself is unattested and a frequent word
                # is one small edit away. Warning only; direct/
                # attested correct forms never reach here.
                _pw18 = tokens[ti - 1][0] if ti and \
                    tokens[ti - 1][3] == lang else None
                _nw18 = tokens[ti + 1][0] if ti + 1 < len(tokens) \
                    and tokens[ti + 1][3] == lang else None
                _s18 = checker.suggest(w, prev_word=_pw18,
                                       next_word=_nw18)
                if _s18 and not (
                        lang == "bn" and (
                            _norm_bn(w) in BN_SADHU_TO_CHOLITO
                            or _norm_bn(w)[:-1]
                            in BN_SADHU_TO_CHOLITO)) and \
                        checker.freq_rank.get(
                        _s18[0], checker.freq_rank.get(
                            _s18[0].lower(), checker.freq_rank.get(
                                _norm_bn(_s18[0]), 99999))) < (
                        2000 if lang == "bn" else 3000):
                    issues.append(_issue(
                        start, end, w, "spelling", lang,
                        _s18, severity="warning",
                        explanation="শব্দটা অভিধানে নেই — "
                                    "কাছাকাছি প্রচলিত শব্দটি "
                                    "হতে পারে।"))
            elif checker.words and not checker.known(w):
                prev_w = tokens[ti - 1][0] if ti and \
                    tokens[ti - 1][3] == lang else None
                next_w = tokens[ti + 1][0] if ti + 1 < len(tokens) \
                    and tokens[ti + 1][3] == lang else None
                _sugs = checker.suggest(w, prev_word=prev_w,
                                        next_word=next_w)
                _before = text[:start].rstrip(
                    " \t\n\"'“”‘’()")
                _sent_start = not _before or \
                    _before[-1] in ".!?।"
                if lang == "hi":
                    _sev = "error" if _sugs and _hi_cost(
                        w, _sugs[0]) <= 1.3 else "warning"
                    _expl = ("शब्द शब्दकोश में नहीं मिला — "
                             "वर्तनी गलत हो सकती है।")
                else:
                    _sev, _expl = _unknown_severity(
                        lang, w, _sugs, checker, _sent_start,
                        _same[w.lower()], next_w, prev_w)
                issues.append(_issue(
                    start, end, w, "spelling", lang, _sugs,
                    severity=_sev, explanation=_expl))
            prev = (w, start, end)
        # Space before punctuation is wrong only for a SINGLE mark.
        # Clusters ("!!!", "?!", "।।", "...!") are deliberate
        # emphasis/ellipsis, never flag them (owner test 2026-12-21:
        # "12345 !!!" was falsely flagged).
        for m in re.finditer(r"\s+([।,;:?!])(?![।,;:?!.])", text):
            issues.append(_issue(m.start(), m.end(), m.group(),
                                 "punct-space", "bn", [m.group(1)],
                                 severity="warning"))
        # No space after । , ? ! ; : before a letter (digit:digit
        # times and "?!" clusters are not matched: lookahead is a
        # letter and the mark must be single).
        for m in re.finditer(
                r"([।,?!;:])(?![।,?!;:.])"
                # Bengali digits ০-৯ (U+09E6-09EF) excluded:
                # ৩,৪৪০ is a number, not missing-space punctuation.
                r"(?=[\u0980-\u09e5\u09f0-\u09ffA-Za-z])", text):
            issues.append(_issue(m.start(), m.end(), m.group(),
                                 "punct-nospace", "bn",
                                 [m.group(1) + " "],
                                 severity="warning"))
        for m in re.finditer(r"(?<=\S) {2,}(?=\S)", text):
            issues.append(_issue(m.start(), m.end(), m.group(),
                                 "double-space", "bn", [" "],
                                 severity="warning"))
        issues = self._generic_issues(text, issues)
        # De-duplicate identical spans (rules can overlap; a
        # spelling duplicate of a grammar issue is noise).
        # Kind priority keeps established labels (wordiness).
        _prio = {"wordiness": 0, "grammar": 1, "tense": 1,
                 "spelling": 9}
        seen, uniq = {}, []
        for i in sorted(issues, key=lambda x: (
                x.start, x.end, _prio.get(x.kind, 5), x.kind)):
            key = (i.start, i.end)
            if key not in seen:
                seen[key] = len(uniq)
                uniq.append(i)
        # Learned corrections (features/learning.py): re-rank only,
        # never new flags; default no store = benchmark-identical.
        store = getattr(self, "learned", None)
        if store is not None:
            uniq = store.apply_to_issues(uniq)
        return uniq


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
        for p in (d / name, d / "packs" / name,
                  d / (name + ".gz"), d / "packs" / (name + ".gz")):
            if p.is_file():
                return p
    return None


_checker_cache: BnEnChecker | None = None
# The wake-hook thread may preload dictionaries while the GUI
# thread opens the panel: one lock, one load, same object.
import threading as _threading
_checker_lock = _threading.Lock()


def _load_language(stem: str):
    """(words, flags, affix) for one dictionary stem, e.g. bn_BD.
    Missing .dic = empty (that language reports nothing); missing
    .aff = wordlist-only checking. Never raises."""
    dic_path = find_dic(stem + ".dic")
    if not dic_path:
        return set(), {}, None
    affix = None
    aff_path = find_dic(stem + ".aff")
    if aff_path:
        try:
            affix = parse_aff(aff_path)
        except OSError:
            affix = None
    try:
        flags = load_dic_flags(
            dic_path,
            flag_mode=affix.flag_mode if affix else "char",
            aliases=affix.aliases if affix else None,
            encoding=affix.encoding if affix else "utf-8")
    except OSError:
        return set(), {}, None
    # Keep every root in flags (empty flag sets are one interned
    # frozenset, shared) so SpellChecker.words can be a view on
    # flags.keys() instead of a second set of the same strings.
    return flags.keys(), flags, affix


def _load_freq(name: str, lang: str) -> _FreqRank:
    """{word: rank} from a one-word-per-line frequency file
    (bn_freq.txt / en_freq.txt, most common first), packed as
    _FreqRank. Missing or unreadable = empty (ranking falls
    back to curated common words)."""
    path = find_dic(name)
    if not path:
        return _FreqRank()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return _FreqRank()
    out: dict[str, int] = {}
    for line in lines:
        w = line.strip()
        if not w or w.startswith("#"):
            continue
        w = _norm_bn(w) if lang == "bn" else \
            w if lang == "hi" else w.lower()
        out.setdefault(w, len(out))
    return _FreqRank(out.items())


def _load_extra(name: str) -> set[str]:
    """Supplementary teaching list (bn_extra.txt): names, places,
    religious/tech vocabulary, correct words the .dic misses."""
    path = find_dic(name)
    if not path:
        return set()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    return {w.strip() for w in lines
            if w.strip() and not w.strip().startswith("#")}


def _load_bigrams(name: str, lang: str) -> _BigramCounts:
    """{(prev, next): count} from bn_bigrams.txt/en_bigrams.txt
    (derived from Wikipedia article text, CC BY-SA 4.0; counts
    only, no article text), packed as _BigramCounts. Missing =
    empty (context falls back to curated collocations)."""
    path = find_dic(name)
    if not path:
        return _BigramCounts()
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return _BigramCounts()
    out: dict[tuple[str, str], int] = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 3 or line.startswith("#"):
            continue
        a, b, n = parts
        if lang == "bn":
            a, b = _norm_bn(a), _norm_bn(b)
        else:
            a, b = a.lower(), b.lower()
        try:
            out[(a, b)] = int(n)
        except ValueError:
            continue
    return _BigramCounts(out.items())


def unload_checker():
    """Drop all loaded dictionaries (idle sleep): frees the
    checker cache so RAM returns; next get_checker() reloads.
    Wired as the IdleWatcher unloader in the app."""
    global _checker_cache
    with _checker_lock:
        _checker_cache = None
    import gc
    gc.collect()


def _load_hindi(personal: set[str] | None = None):
    """Lazy Hindi pack: hi_IN.dic/.aff + hi_freq + hi_extra.
    Missing data = None (Hindi simply not flagged)."""
    words, flags, affix = _load_language("hi_IN")
    if not words:
        return None
    checker = SpellChecker(words, "hi", personal, flags, affix)
    checker.freq_rank = _load_freq("hi_freq.txt", "hi")
    checker.extra = _load_extra("hi_extra.txt")
    return checker


def _get_checker_impl(personal: set[str] | None = None,
                strict: bool = False,
                long_sentence_words: int = 30) -> BnEnChecker:
    """Lazily load bn_BD + en_US (.dic + .aff) once; missing file =
    that language simply reports no spelling issues (never a crash)."""
    global _checker_cache
    if _checker_cache is None:
        bn_words, bn_flags, bn_affix = _load_language("bn_BD")
        en_words, en_flags, en_affix = _load_language("en_US")
        _checker_cache = BnEnChecker(
            bn_words, en_words, personal,
            bn_flags, en_flags, bn_affix, en_affix, strict,
            long_sentence_words)
        _checker_cache.bn.bigrams = _load_bigrams("bn_bigrams.txt", "bn")
        _checker_cache.en.bigrams = _load_bigrams("en_bigrams.txt", "en")
        _checker_cache.bn.freq_rank = _load_freq("bn_freq.txt", "bn")
        _checker_cache.en.freq_rank = _load_freq("en_freq.txt", "en")
        _checker_cache.bn.extra = {
            _norm_bn(w) for w in _load_extra("bn_extra.txt")}
        # সাধু forms are correct words in সাধু register; the
        # mixing rule alone flags them in চলিত text.
        _checker_cache.bn.extra |= set(BN_SADHU_TO_CHOLITO)
        _checker_cache.en.extra = {
            w.lower() for w in _load_extra("en_extra.txt")}
        # Latin-script names taught in bn_extra (Chattogram,
        # Rabindranath...) must also count as known English.
        _checker_cache.en.extra |= {
            w.lower() for w in _load_extra("bn_extra.txt")
            if w.isascii() and w.isalpha()}
    else:
        _checker_cache.long_sentence_words = long_sentence_words
        if personal:
            _checker_cache.bn.personal |= {
                _norm_bn(w).lower() for w in personal}
            _checker_cache.en.personal |= {w.lower() for w in personal}
            _checker_cache.bn._known_cache.clear()
            _checker_cache.en._known_cache.clear()
            if _checker_cache._hi is not None:
                _checker_cache._hi.personal |= {
                    w.lower() for w in personal}
                _checker_cache._hi._known_cache.clear()
        _checker_cache.strict = strict
    return _checker_cache


def get_checker(personal: set[str] | None = None,
                strict: bool = False,
                long_sentence_words: int = 30) -> BnEnChecker:
    """Thread-safe get_checker (wake-hook preload vs panel)."""
    with _checker_lock:
        return _get_checker_impl(personal, strict,
                                 long_sentence_words)
