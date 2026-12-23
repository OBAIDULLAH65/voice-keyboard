"""Unicode Bengali <-> Bijoy (SutonnyMJ) conversion, pure Python.

Talkvia keeps ALL internal text Unicode: dictation, spell check,
learning and the panel never see Bijoy codes. Conversion happens
only at the moment text is inserted into the target app, and only
when the user explicitly selects Bijoy output (settings
``output_encoding="bijoy"`` or legacy ``font_mode="sutonnymj"``).
Unicode is the default everywhere.

Why our own converter: the old path used the PyPI
``legacy-font-converter`` package (unknown licence for a sale
product, an extra dependency to bundle, and its reverse leg
mangles mixed text). The Bijoy ANSI glyph positions are a factual
legacy encoding; this module is an original implementation written
from published mapping charts -- see features/data/FONTS-SOURCES.md
for the sources consulted. No SutonnyMJ/Sonar Bangla font file is
bundled (proprietary); Bijoy output renders only where the user
already has such a font installed, which is exactly the legacy
Word/office-file situation it exists for.

Safety (owner rule: correct text must never be spoiled):
``unicode_to_bijoy_safe`` verifies its own output by converting
every Bengali run back to Unicode and comparing. If anything
cannot be mapped, or the round-trip does not reproduce the input,
it returns the ORIGINAL Unicode text unchanged with ``ok=False``
-- inserting readable Unicode is always better than broken Bijoy.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

VIRAMA = "\u09cd"
ZWNJ = "\u200c"
ZWJ = "\u200d"
NUKTA = "\u09bc"

# Independent vowels: Unicode -> Bijoy code.
VOWELS = {
    "অ": "A", "আ": "Av", "ই": "B", "ঈ": "C", "উ": "D", "ঊ": "E",
    "ঋ": "F", "এ": "G", "ঐ": "H", "ও": "I", "ঔ": "J",
}

# Consonants (ড়/ঢ়/য় in precomposed form; nukta sequences are
# normalised to these before encoding).
CONSONANTS = {
    "ক": "K", "খ": "L", "গ": "M", "ঘ": "N", "ঙ": "O",
    "চ": "P", "ছ": "Q", "জ": "R", "ঝ": "S", "ঞ": "T",
    "ট": "U", "ঠ": "V", "ড": "W", "ঢ": "X", "ণ": "Y",
    "ত": "Z", "থ": "_", "দ": "`", "ধ": "a", "ন": "b",
    "প": "c", "ফ": "d", "ব": "e", "ভ": "f", "ম": "g",
    "য": "h", "র": "i", "ল": "j", "শ": "k", "ষ": "l",
    "স": "m", "হ": "n", "\u09dc": "o", "\u09dd": "p", "\u09df": "q",  # ড় ঢ় য়
    "ৎ": "r",
}

DIGITS = {chr(0x09E6 + i): str(i) for i in range(10)}

# Marks that follow the syllable: ং ঃ ঁ
MARKS = {"ং": "s", "ঃ": "t", "ঁ": "u"}

# Vowel signs. Pre-kars (ি ে ৈ) are written BEFORE the consonant
# cluster in Bijoy; ো/ৌ split around it (ে before, া/ৗ after).
PRE_KARS = {"ি": "w", "ে": "‡", "ৈ": "‰"}
POST_KARS = {
    "া": "v", "ী": "x", "ু": "y", "ূ": "~", "ৃ": "…", "ৗ": "Š",
}
# Composed kars -> (before-cluster code, after-cluster code).
SPLIT_KARS = {"ো": ("‡", "v"), "ৌ": ("‡", "Š")}

# Dedicated single-glyph conjuncts / special syllables in SutonnyMJ.
DEDICATED = {
    "ক্ক": "°", "ক্ট": "±", "ক্ত": "³", "ক্ম": "´", "ক্র": "µ",
    "ক্ষ": "¶", "ক্স": "·", "গু": "¸", "গ্দ": "º", "গ্ধ": "»",
    "ঙ্ক": "¼", "ঙ্গ": "½", "জ্জ": "¾", "জ্ঝ": "À", "জ্ঞ": "Á",
    "ঞ্চ": "Â", "ঞ্ছ": "Ã", "ঞ্জ": "Ä", "ঞ্ঝ": "Å", "ট্ট": "Æ",
    "ড্ড": "Ç", "ণ্ট": "È", "ণ্ঠ": "É", "ণ্ড": "Ê", "ত্ত": "Ë",
    "ত্থ": "Ì", "ত্র": "Î", "দ্দ": "Ï", "দ্ধ": "×", "দ্ব": "Ø",
    "দ্ম": "Ù", "ন্ঠ": "Ú", "ন্ড": "Û", "ন্ধ": "Ü", "ন্স": "Ý",
    "প্ট": "Þ", "প্ত": "ß", "প্প": "à", "প্স": "á", "ব্জ": "â",
    "ব্দ": "ã", "ব্ধ": "ä", "ভ্র": "å", "ম্ফ": "ç", "ল্ক": "é",
    "ল্গ": "ê", "ল্ট": "ë", "ল্ড": "ì", "ল্প": "í", "ল্ফ": "î",
    "শু": "ï", "শ্চ": "ð", "শ্ছ": "ñ", "ষ্ট": "ó", "ষ্ঠ": "ô",
    "ষ্ণ": "ò", "ষ্ফ": "õ", "স্খ": "ö", "স্ট": "÷", "স্ফ": "ù",
    "হু": "û", "হৃ": "ü", "হ্ন": "ý", "হ্ম": "þ", "ক্ষ্ণ": "²",
}

# Half-form prefix glyphs: consonant + virama written before the
# next consonant (ঙ্ = •, স্ = ¯, ...).
HALF_PREFIX = {
    "ঙ": "•", "চ": "”", "দ": "˜", "ন": "š", "ম": "¤",
    "ষ": "®", "স": "¯",
}

# Subscript/phala suffix glyphs: virama + consonant written after
# the previous consonant (্র = ª, ্য = ¨, ্ল = ø, ্ব = ¡, ...).
PHALA_SUFFIX = {
    "র": "ª", "য": "¨", "ল": "ø", "ব": "¡", "ভ": "¢",
    "ন": "œ", "ম": "¥", "ক": "‹", "থ": "’", "ত": "—",
    "প": "ú",
}

# Whole-cluster spellings that differ from the generic composition
# (variant suffix glyphs SutonnyMJ uses after specific consonants).
CLUSTER_SPELLING = {
    "ক্ব": "K¡", "জ্ব": "R¡", "ট্ব": "U¡", "ত্ব": "Z¡", "থ্ব": "_¡",
    "ধ্ব": "aŸ", "ব্ব": "eŸ", "ল্ব": "j¦", "শ্ব": "k¦",
    "ণ্ব": "Y^", "ন্ব": "š^", "ম্ব": "¤^", "স্ব": "¯^",
    "ক্ল": "K¬", "ফ্ল": "d¬", "হ্ল": "n¬", "গ্ল": "Mø",
    "প্ল": "cø", "ব্ল": "eø", "ল্ল": "jø", "শ্ল": "kø",
    "ম্ল": "¤j", "স্ল": "¯j",
    "গ্ন": "Mœ", "ত্ন": "Zœ", "ন্ন": "bœ", "প্ন": "cœ",
    "ম্ন": "gœ", "শ্ন": "kœ", "স্ন": "mœ", "হ্ণ": "nè",
    "গ্ম": "M¥", "ট্ম": "U¥", "ত্ম": "Z¥", "ধ্ম": "a¥",
    "ন্ম": "b¥", "ল্ম": "j¥", "শ্ম": "k¥",
    "ষ্ম": "®§", "স্ম": "¯§", "ম্ম": "¤§",
    "ম্প": "¤ú", "ষ্প": "®ú", "স্প": "¯ú",
    "ষ্ক": "®‹", "স্ক": "¯‹",
    "দ্গ": "˜M", "দ্ঘ": "˜N", "দ্ভ": "™¢",
    "ঙ্ক্ষ": "•¶", "ঙ্খ": "•L", "ঙ্ঘ": "•N",
    "চ্চ": "”P", "চ্ছ": "”Q", "চ্ঞ": "”T",
    "ন্ট": "›U", "ন্ত": "š—", "ন্থ": "š’", "ন্দ": "›`",
    "স্ত": "¯—", "স্থ": "¯’",
    "প্র": "cÖ",
    "স্ক্র": "¯Œ", "ষ্ক্র": "®Œ", "স্ত্র": "¯¿", "ন্ত্র": "š¿",
    "ম্ভ": "¤¢", "ম্ভ্র": "¤£", "দ্ভ্র": "™£",
    "ত্ত্ব": "Ë¡", "ন্ত্ব": "š—¡", "জ্জ্ব": "¾¡", "চ্ছ্ব": "”Q¡",
    "ন্দ্ব": "›Ø",
    # Special u-kar syllables (generic consonant+y also reads back,
    # but these are the glyphs SutonnyMJ documents actually use).
    "ন্তু": "š‘", "স্তু": "¯‘", "রূ": "iƒ", "দ্রু": "`ª“",
}

_NUKTA_FORMS = {"ড": "\u09dc", "ঢ": "\u09dd", "য": "\u09df"}


class UnmappableError(ValueError):
    """Text contains Bengali that cannot be encoded safely."""


def canonical_bengali(text: str) -> str:
    """Normalise decomposed forms: ড+় -> ড়, অা -> আ,
    ে+া -> ো, ে+ৗ -> ৌ (all occur in real Bengali text)."""
    text = text.replace("\u09b0\u200c\u09cd\u09af", "\ue001") \
               .replace("\u200c", "").replace("\u200d", "") \
               .replace("\ue001", "\u09b0\u200c\u09cd\u09af")
    text = text.replace("\u0985\u09be", "\u0986") \
               .replace("\u09c7\u09be", "\u09cb") \
               .replace("\u09c7\u09d7", "\u09cc")
    out = []
    for ch in text:
        if ch == NUKTA and out and out[-1] in _NUKTA_FORMS:
            out[-1] = _NUKTA_FORMS[out[-1]]
        else:
            out.append(ch)
    return "".join(out)


def _encode_cluster(cons: list[str]) -> str:
    """Encode a consonant cluster (virama-joined) to Bijoy codes."""
    joined = VIRAMA.join(cons)
    if joined in DEDICATED:
        return DEDICATED[joined]
    if joined in CLUSTER_SPELLING:
        return CLUSTER_SPELLING[joined]
    if len(cons) == 1:
        return CONSONANTS[cons[0]]
    if cons[-1] in PHALA_SUFFIX:
        return _encode_cluster(cons[:-1]) + PHALA_SUFFIX[cons[-1]]
    if cons[0] in HALF_PREFIX:
        return HALF_PREFIX[cons[0]] + _encode_cluster(cons[1:])
    # Last resort: explicit hasant between full forms. Renders with
    # a visible hasant in SutonnyMJ, but is unambiguous and reads
    # back exactly -- never a wrong letter.
    return CONSONANTS[cons[0]] + "&" + _encode_cluster(cons[1:])


def _is_bengali(ch: str) -> bool:
    return "\u0980" <= ch <= "\u09ff"


# Typographic punctuation common in dictated/edited text. In Bijoy
# these codepoints are Bengali glyph codes (“ = ু, – = ু, — = ্ত,
# … = ৃ, ’ = ্থ), so passing them through would spoil the inserted
# text; their ASCII equivalents share the Bijoy codes and render
# as the intended punctuation in SutonnyMJ.
_PUNCT_SUBS = {
    "\u2014": "--", "\u2013": "-", "\u2026": "...",
    "\u201c": '"', "\u201d": '"',
    "\u2018": "'", "\u2019": "'",
    "\u2022": "*", "\u2039": "<", "\u203a": ">",
}


def unicode_to_bijoy(text: str) -> str:
    """Unicode Bengali -> Bijoy (SutonnyMJ) codes.

    Latin letters, ASCII digits, punctuation and whitespace pass
    through unchanged (they share the same codes in Bijoy).
    Bengali digits become ASCII digits (the Bijoy glyphs), and
    the danda । becomes |. Raises UnmappableError for Bengali
    characters with no safe Bijoy encoding -- callers that insert
    text should use unicode_to_bijoy_safe instead.
    """
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    text = canonical_bengali(text)
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in DIGITS:
            out.append(DIGITS[ch])
            i += 1
            continue
        if ch == "।":
            out.append("|")
            i += 1
            continue
        if ch in VOWELS:
            out.append(VOWELS[ch])
            i += 1
            # Vowel + phala: অ্যা = A¨v, এ্য = G¨ (virama+য after a
            # vowel is common in loanwords: অ্যাকাউন্ট).
            if (i + 1 < n and text[i] == VIRAMA
                    and text[i + 1] in PHALA_SUFFIX):
                out.append(PHALA_SUFFIX[text[i + 1]])
                i += 2
                if i < n and text[i] in POST_KARS:
                    out.append(POST_KARS[text[i]])
                    i += 1
            while i < n and text[i] in MARKS:
                out.append(MARKS[text[i]])
                i += 1
            continue
        if ch == VIRAMA and i + 1 < n and text[i + 1] in PHALA_SUFFIX:
            # Stray initial phala (্যা at word start in some text).
            phala = PHALA_SUFFIX[text[i + 1]]
            i += 2
            if i < n and text[i] in PRE_KARS:
                out.append(PRE_KARS[text[i]] + phala)
                i += 1
            elif i < n and text[i] in SPLIT_KARS:
                out.append(SPLIT_KARS[text[i]][0] + phala
                           + SPLIT_KARS[text[i]][1])
                i += 1
            else:
                out.append(phala)
                if i < n and text[i] in POST_KARS:
                    out.append(POST_KARS[text[i]])
                    i += 1
            while i < n and text[i] in MARKS:
                out.append(MARKS[text[i]])
                i += 1
            continue
        if ch in CONSONANTS:
            # র‌্য (র + ZWNJ + virama + য): ra with ya-phala, i¨ --
            # distinct from র্য (reph over য).
            if (ch == "র" and text[i + 1:i + 4] == ZWNJ + VIRAMA + "য"):
                cons = ["র‌্য"]  # sentinel handled below
                i += 4
                cluster_code = "i¨"
                reph = False
            else:
                cons = [ch]
                i += 1
                while (i + 1 < n and text[i] == VIRAMA
                       and text[i + 1] in CONSONANTS):
                    cons.append(text[i + 1])
                    i += 2
                # Reph: র্ at the head of a cluster is written after
                # the rest of the cluster (কর্ম = Kg©).
                reph = len(cons) > 1 and cons[0] == "র"
                cluster_code = _encode_cluster(cons[1:] if reph else cons)
            # Trailing explicit hasant (ক্ at word end).
            hasant = False
            if i < n and text[i] == VIRAMA:
                hasant = True
                i += 1
            kar = ""
            if i < n and (text[i] in PRE_KARS or text[i] in POST_KARS
                          or text[i] in SPLIT_KARS):
                kar = text[i]
                i += 1
            marks = []
            while i < n and text[i] in MARKS:
                marks.append(MARKS[text[i]])
                i += 1
            # Special u-kar / ri-kar syllable glyphs.
            special = None
            if kar in ("ু", "ূ", "ৃ") and not reph and not hasant:
                joined = VIRAMA.join(cons) + kar
                if joined in DEDICATED:
                    special = DEDICATED[joined]
                elif joined in CLUSTER_SPELLING:
                    special = CLUSTER_SPELLING[joined]
            if special is not None:
                out.append(special)
            else:
                if kar in PRE_KARS:
                    out.append(PRE_KARS[kar])
                elif kar in SPLIT_KARS:
                    out.append(SPLIT_KARS[kar][0])
                out.append(cluster_code)
                if reph:
                    out.append("©")
                if hasant:
                    out.append("&")
                if kar in POST_KARS:
                    out.append(POST_KARS[kar])
                elif kar in SPLIT_KARS:
                    out.append(SPLIT_KARS[kar][1])
            out.extend(marks)
            continue
        if _is_bengali(ch) or ch in (ZWNJ, ZWJ):
            raise UnmappableError(
                "no safe Bijoy encoding for U+%04X %r" % (ord(ch), ch))
        if ch in _PUNCT_SUBS:
            out.append(_PUNCT_SUBS[ch])
            i += 1
            continue
        if ord(ch) > 127 and ch in _REVERSE_TOKENS:
            # This codepoint IS a Bijoy glyph code (e.g. © = reph,
            # “ = ু): passing it through would render as a Bengali
            # glyph in SutonnyMJ and spoil the text. Refuse, so the
            # safe wrapper falls back to the original Unicode.
            raise UnmappableError(
                "no safe Bijoy encoding for U+%04X %r" % (ord(ch), ch))
        out.append(ch)
        i += 1
    return "".join(out)


# ------------------------------------------------------------------
# Bijoy -> Unicode (for reading old files and round-trip proof).
# Input is assumed to BE Bijoy text: its codes are Latin letters,
# so English words in the input would also convert -- that is a
# property of the encoding, not a bug. Never run this on text that
# is not known to be Bijoy.
# ------------------------------------------------------------------

_REVERSE_TOKENS: dict[str, str] = {}


def _build_reverse() -> None:
    rev = _REVERSE_TOKENS
    for uni, code in VOWELS.items():
        rev.setdefault(code, uni)
    for uni, code in CONSONANTS.items():
        rev[code] = uni
    for uni, code in DIGITS.items():
        rev[code] = uni
    for uni, code in MARKS.items():
        rev[code] = uni
    for uni, code in PRE_KARS.items():
        rev[code] = uni
    for uni, code in POST_KARS.items():
        rev[code] = uni
    for uni, code in DEDICATED.items():
        rev.setdefault(code, uni)
    for uni, code in CLUSTER_SPELLING.items():
        rev.setdefault(code, uni)
    for cons, code in HALF_PREFIX.items():
        rev.setdefault(code, cons + VIRAMA)
    for cons, code in PHALA_SUFFIX.items():
        rev.setdefault(code, VIRAMA + cons)
    rev.update({
        "&": VIRAMA, "|": "।",
        # Variant glyphs found in real Bijoy documents.
        "ÿ": "ক্ষ", "¹": "জ্ঞ", "†": "ে", "ˆ": "ৈ",
        "æ": "ু", "“": "ু", "–": "ু", "z": "ু",
        "ƒ": "ূ", "‚": "ূ", "„": "ৃ",
        "«": "্র", "Ö": "্র", "¬": "্ল", "¦": "্ব", "Ÿ": "্ব",
        "^": "্ব", "§": "্ম", "è": "্ন", "›": "ন্", "™": "দ্",
        "Í": "ত",  # after a halant prefix: šÍ = ন্ত, ¯Í = স্ত
        "©": "\ue000", "i¨": "র\u200c\u09cdয",
        "Ò": "“", "Ó": "”", "Ô": "‘", "Õ": "’",
        "Ð": "-", "Ñ": "-",
    })


_build_reverse()
_MAX_TOKEN = max(len(t) for t in _REVERSE_TOKENS)

_PRE_KAR_CHARS = set(PRE_KARS)
_KAR_CHARS = set(PRE_KARS) | set(POST_KARS) | set(SPLIT_KARS) | {"ৗ"}
_MARK_CHARS = set(MARKS)


def _tokenise_bijoy(text: str) -> str:
    out = []
    i, n = 0, len(text)
    while i < n:
        for size in range(min(_MAX_TOKEN, n - i), 0, -1):
            token = text[i:i + size]
            if token in _REVERSE_TOKENS:
                out.append(_REVERSE_TOKENS[token])
                i += size
                break
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _move_pre_kars(s: str) -> str:
    """ি/ে/ৈ sit before their cluster in Bijoy; move after it,
    combining ে+া -> ো and ে+ৗ -> ৌ across the cluster."""
    out = []
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if c in _PRE_KAR_CHARS and i + 1 < n and s[i + 1] in CONSONANTS:
            j = i + 1
            while (j + 2 < n and s[j + 1] == VIRAMA
                   and s[j + 2] in CONSONANTS):
                j += 2
            cluster = s[i + 1:j + 1]
            tail = j + 1
            if c == "ে" and tail < n and s[tail] == "া":
                out.append(cluster + "ো")
                i = tail + 1
            elif c == "ে" and tail < n and s[tail] == "ৗ":
                out.append(cluster + "ৌ")
                i = tail + 1
            else:
                out.append(cluster + c)
                i = tail
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _move_reph(s: str) -> str:
    """র্ (reph) is written after its cluster in Bijoy; move it to
    the head of the cluster (over an intervening kar)."""
    out: list[str] = []
    i, n = 0, len(s)
    while i < n:
        if s[i] == "\ue000":  # reph glyph ©
            # Walk left over [kar] consonant (virama consonant)*
            j = len(out)
            if j > 0 and out[j - 1] in _KAR_CHARS | _MARK_CHARS:
                j -= 1
            k = j
            while k > 0 and out[k - 1] in CONSONANTS:
                if k > 2 and out[k - 2] == VIRAMA \
                        and out[k - 3] in CONSONANTS:
                    k -= 2
                else:
                    k -= 1
                    break
            if k < j and out[k] in CONSONANTS:
                cluster = out[k:]
                del out[k:]
                out.append("র" + VIRAMA)
                out.extend(cluster)
                i += 1
                continue
        out.append(s[i])
        i += 1
    return "".join(out)


def bijoy_to_unicode(text: str) -> str:
    """Bijoy (SutonnyMJ) codes -> Unicode Bengali.

    Assumes the input really is Bijoy text (see module note):
    Latin letters are Bijoy codes here, so English words would
    convert too. Punctuation/space pass through; ASCII digits
    become Bengali digits, | becomes the danda ।.
    """
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    s = _tokenise_bijoy(text)
    s = _move_pre_kars(s)
    s = _move_reph(s)
    # Chandrabindu typed before its kar in some documents (Puv`):
    # Unicode order is kar first, then ঁ.
    s = s.replace("ঁা", "াঁ").replace("ঁী", "ীঁ") \
         .replace("ঁু", "ুঁ").replace("ঁূ", "ূঁ")
    s = s.replace("অা", "আ")
    s = s.replace("\u09c7\u09be", "\u09cb") \
         .replace("\u09c7\u09d7", "\u09cc")
    # A reph that could not be placed (word-initial ©) still reads
    # as র্ rather than vanishing.
    return s.replace("\ue000", "র" + VIRAMA)


def _bengali_runs(text: str):
    """Yield (start, end) spans of Bengali-script runs."""
    i, n = 0, len(text)
    while i < n:
        if _is_bengali(text[i]) or text[i] in (ZWNJ, ZWJ):
            j = i
            while j < n and (_is_bengali(text[j])
                             or text[j] in (ZWNJ, ZWJ)):
                j += 1
            yield i, j
            i = j
        else:
            i += 1


def unicode_to_bijoy_safe(text: str) -> tuple[str, bool, str]:
    """Convert for insertion; never spoil text.

    Returns (text_to_insert, converted_ok, reason). On any
    unmappable character or round-trip mismatch the ORIGINAL
    Unicode text is returned with converted_ok=False.
    """
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    if not any(_is_bengali(c) for c in text):
        return text, True, "no Bengali text; unchanged"
    try:
        converted = unicode_to_bijoy(text)
    except UnmappableError as exc:
        logger.warning("Bijoy conversion skipped, inserting Unicode "
                       "unchanged: %s", exc)
        return text, False, str(exc)
    # Verify: every Bengali run must round-trip exactly (canonical
    # nukta form). Latin/digits/punctuation pass through by design,
    # so they are not part of the check.
    canonical = canonical_bengali(text)
    for start, end in _bengali_runs(canonical):
        run = canonical[start:end]
        try:
            back = bijoy_to_unicode(unicode_to_bijoy(run))
        except UnmappableError as exc:  # pragma: no cover - defensive
            logger.warning("Bijoy verify failed: %s", exc)
            return text, False, "verify failed: %s" % exc
        if back != run:
            logger.warning(
                "Bijoy round-trip mismatch %r -> %r; inserting "
                "Unicode unchanged", run, back)
            return text, False, "round-trip mismatch on %r" % run
    return converted, True, "converted and round-trip verified"
