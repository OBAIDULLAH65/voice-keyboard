"""Number words -> digits, Bengali + English (extra feature #3 support).

INTEGRATION (for the coordinator / main.py wiring — do NOT wire here):
  - Config fields (ui/config.py, coordinator-owned): none new strictly
    required. Spreadsheet mode (features/spreadsheet.py) calls
    words_to_digits() itself; a future ``smart_formatting`` toggle could
    gate calling this on general dictation, but this module takes no
    config of its own.
  - main.py hook point: after transcription, before review/type, call
    ``words_to_digits(text)`` when spreadsheet mode is active, or when
    the user enables number formatting. Never call it on text the user
    has already hand-edited in the review dialog.
  - Zero budget, offline only: pure stdlib, no model, no network.

What it does:
  words_to_digits(text) -> str — replaces number *words* with digits,
  in both languages, in one pass:
    Bengali: "পয়তাল্লিশ" -> 45, "একশো" -> 100, "এক হাজার দুইশো
      পঞ্চাশ" -> 1250, "দশমিক"/"পয়েন্ট" decimals ("শূন্য দশমিক
      পাঁচ" -> 0.5), counters stripped ("তিনটা" -> 3, "দুটি" -> 2).
      Bengali digits are normalised to Western digits ("৪৫" -> "45")
      so a spreadsheet always gets plain digits.
    English: "one hundred point five" -> 100.5, "forty-five" -> 45,
      "two thousand and three" -> 2003. Hyphenated forms work.
  Currency words are NOT eaten: "পয়তাল্লিশ ডলার" -> "45 ডলার",
  "forty-five dollars" -> "45 dollars". Text that is already digits
  is left untouched ("$45.77" stays "$45.77").

Deliberately NOT handled: ordinals ("first", "প্রথম"), "dozen",
fractions ("half"), dates. Those belong to smart formatting (#3),
not to this number-word pass.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Word tables
# ---------------------------------------------------------------------------

_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

# Bengali number words 0-99 (plus common variants). Values are plain ints;
# "একশো" (100) / "দুইশো" (200) ... sit in the same table so the scale
# algorithm below handles "একশো পঁচিশ" -> 125 naturally.
_BN_ONES = {
    "শূন্য": 0, "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5,
    "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "দশ": 10,
    "এগারো": 11, "বারো": 12, "তেরো": 13, "চৌদ্দ": 14, "পনেরো": 15,
    "ষোলো": 16, "সতেরো": 17, "আঠারো": 18, "উনিশ": 19, "বিশ": 20,
    "একুশ": 21, "বাইশ": 22, "তেইশ": 23, "চব্বিশ": 24, "পঁচিশ": 25,
    "ছাব্বিশ": 26, "সাতাশ": 27, "আটাশ": 28, "ঊনত্রিশ": 29, "ত্রিশ": 30,
    "একত্রিশ": 31, "বত্রিশ": 32, "তেত্রিশ": 33, "চৌত্রিশ": 34,
    "পঁয়ত্রিশ": 35, "ছত্রিশ": 36, "সাঁইত্রিশ": 37, "আটত্রিশ": 38,
    "ঊনচল্লিশ": 39, "চল্লিশ": 40, "একচল্লিশ": 41, "বিয়াল্লিশ": 42,
    "তেতাল্লিশ": 43, "চুয়াল্লিশ": 44, "পয়তাল্লিশ": 45,
    "ছেচল্লিশ": 46, "সাতচল্লিশ": 47, "আটচল্লিশ": 48,
    "ঊনপঞ্চাশ": 49, "পঞ্চাশ": 50, "একান্ন": 51, "বায়ান্ন": 52,
    "তিপ্পান্ন": 53, "চুয়ান্ন": 54, "পঞ্চান্ন": 55, "ছাপ্পান্ন": 56,
    "সাতান্ন": 57, "আটান্ন": 58, "ঊনষাট": 59, "ষাট": 60,
    "একষট্টি": 61, "বাষট্টি": 62, "তেষট্টি": 63, "চৌষট্টি": 64,
    "পঁয়ষট্টি": 65, "ছেষট্টি": 66, "সাতষট্টি": 67, "আটষট্টি": 68,
    "ঊনসত্তর": 69, "সত্তর": 70, "একাত্তর": 71, "বাহাত্তর": 72,
    "তিয়াত্তর": 73, "চুয়াত্তর": 74, "পঁচাত্তর": 75, "ছিয়াত্তর": 76,
    "সাতাত্তর": 77, "আটাত্তর": 78, "ঊনআশি": 79, "আশি": 80,
    "একাশি": 81, "বিরাশি": 82, "তিরাশি": 83, "চুরাশি": 84,
    "পঁচাশি": 85, "ছিয়াশি": 86, "সাতাশি": 87, "আটাশি": 88,
    "ঊননব্বই": 89, "নব্বই": 90, "একানব্বই": 91, "বিরানব্বই": 92,
    "তিরানব্বই": 93, "চুরানব্বই": 94, "পঁচানব্বই": 95,
    "ছিয়ানব্বই": 96, "সাতানব্বই": 97, "আটানব্বই": 98,
    "নিরানব্বই": 99,
    # Hundreds as plain values (see module docstring).
    "একশো": 100, "একশ": 100,
    "দুইশো": 200, "দুইশ": 200,
    "তিনশো": 300, "তিনশ": 300,
    "চারশো": 400, "চারশ": 400,
    "পাঁচশো": 500, "পাঁচশ": 500,
    "ছয়শো": 600, "ছয়শ": 600,
    "সাতশো": 700, "সাতশ": 700,
    "আটশো": 800, "আটশ": 800,
    "নয়শো": 900, "নয়শ": 900,
    # Colloquial "two" forms.
    "দুটো": 2, "দুটি": 2,
}

_BN_SCALES = {"শত": 100, "হাজার": 1000, "লাখ": 100000, "কোটি": 10000000}
_BN_DECIMAL = {"দশমিক", "পয়েন্ট"}
# Counters that follow a Bengali number and carry no value: strip them.
_BN_COUNTERS = ("খানা", "খানি", "জন", "টা", "টি")

_EN_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14,
    "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_EN_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_EN_SCALES = {"hundred": 100, "thousand": 1000,
              "million": 1000000, "billion": 1000000000}
_EN_DECIMAL = {"point", "decimal"}

# Single-digit words usable after a decimal marker ("point five").
_BN_DIGIT_WORDS = {
    "শূন্য": "0", "এক": "1", "দুই": "2", "তিন": "3", "চার": "4",
    "পাঁচ": "5", "ছয়": "6", "সাত": "7", "আট": "8", "নয়": "9",
    "দুটো": "2", "দুটি": "2",
}
_EN_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7", "eight": "8",
    "nine": "9",
}

_ALL_NUMBER_WORDS = (
    set(_BN_ONES) | set(_BN_SCALES) | _BN_DECIMAL
    | set(_EN_ONES) | set(_EN_TENS) | set(_EN_SCALES) | _EN_DECIMAL
    | {"and", "a", "an", "minus", "মাইনাস"}
)

_LEADING_PUNCT = "\"'([{“‘"
_TRAILING_PUNCT = "\"')]}.,!?;:।“”’"


def _split_token(raw: str):
    """Split one whitespace token into (lead, core, trail) punctuation."""
    lead, core, trail = "", raw, ""
    while core and core[0] in _LEADING_PUNCT:
        lead += core[0]
        core = core[1:]
    while core and core[-1] in _TRAILING_PUNCT:
        trail = core[-1] + trail
        core = core[:-1]
    return lead, core, trail


def _strip_bn_counter(word: str):
    """Strip a Bengali counter suffix ("তিনটা" -> "তিন"). Returns word.

    A whole word that is already a number ("দুটি" = 2) is left alone —
    stripping its "টি" would leave "দু", which is not a number word.
    """
    if word in _BN_ONES:
        return word
    for suffix in _BN_COUNTERS:
        if word.endswith(suffix) and len(word) > len(suffix):
            return word[:-len(suffix)]
    return word


def _word_value(word: str):
    """Value of a number word, or None. Bengali + English, one table."""
    w = word.lower()
    if w in _BN_ONES:
        return _BN_ONES[w]
    if w in _EN_ONES:
        return _EN_ONES[w]
    if w in _EN_TENS:
        return _EN_TENS[w]
    return None


def _word_scale(word: str):
    w = word.lower()
    if w in _BN_SCALES:
        return _BN_SCALES[w]
    if w in _EN_SCALES:
        return _EN_SCALES[w]
    return None


def _is_decimal_marker(word: str) -> bool:
    return word.lower() in _BN_DECIMAL or word.lower() in _EN_DECIMAL


def _digit_char_value(word: str):
    """A token that is already digits -> its Western-digit string, else None.

    Accepts Western and/or Bengali digits, with one decimal point
    ("৪৫.৫" -> "45.5"). A "$" or other prefix means "not this".
    """
    if not word:
        return None
    if re.fullmatch(r"[0-9০-৯]+(?:\.[0-9০-৯]+)?", word):
        return word.translate(_BN_DIGITS)
    return None


def _fraction_digit(word: str):
    """One digit after a decimal marker: word or digit char -> '0'..'9'."""
    w = word.lower()
    if w in _BN_DIGIT_WORDS:
        return _BN_DIGIT_WORDS[w]
    if w in _EN_DIGIT_WORDS:
        return _EN_DIGIT_WORDS[w]
    return _digit_char_value(word)


def _parse_number(cores, i):
    """Try to parse a number starting at token index *i*.

    *cores* is the list of cleaned token cores (counters already
    stripped). Returns (digit_string, next_index) or None.
    """
    n = len(cores)
    j = i
    negative = False
    if j < n and cores[j].lower() in ("minus", "মাইনাস"):
        j += 1
        negative = True

    # Decimal with no integer part: "point five" -> "0.5".
    if j < n and _is_decimal_marker(cores[j]):
        frac, j2 = _parse_fraction(cores, j + 1)
        if frac:
            return ("-" if negative else "") + "0." + frac, j2
        return None

    # Integer part: a run of digit chars, or number words + scales.
    digits = _digit_char_value(cores[j]) if j < n else None
    if digits is not None:
        j += 1
        if "." in digits:
            # Already a complete decimal ("45.5", "৪৫.৫"): nothing
            # more to parse — no scales or markers apply to it.
            return ("-" if negative else "") + digits, j
        value = int(digits)
        seen = True
        # "45 thousand" / "৪৫ হাজার": scales after plain digits.
        while j < n:
            scale = _word_scale(cores[j])
            if scale is None:
                break
            if scale == 100:
                value = value * 100
            else:
                value = value * scale
            j += 1
    else:
        value, j, seen = _parse_integer_words(cores, j)
        if not seen:
            return None

    # Optional decimal part: marker + digit words.
    if j < n and _is_decimal_marker(cores[j]):
        frac, j2 = _parse_fraction(cores, j + 1)
        if frac:
            return ("-" if negative else "") + str(value) + "." + frac, j2
    return ("-" if negative else "") + str(value), j


def _parse_integer_words(cores, i):
    """Scale algorithm over consecutive number words.

    Returns (value, next_index, seen_any). "and" between number words
    is skipped; "a"/"an" counts as 1 before a scale ("a hundred").
    """
    result = 0
    current = 0
    seen = False
    j = i
    while j < len(cores):
        w = cores[j].lower()
        if w in ("and",):
            # Only skip "and" inside a number ("one hundred and three").
            if seen and j + 1 < len(cores) and (
                    _word_value(cores[j + 1]) is not None
                    or _word_scale(cores[j + 1]) is not None):
                j += 1
                continue
            break
        if w in ("a", "an"):
            # "a hundred" / "a thousand" — 1 before a scale word only.
            if j + 1 < len(cores) and _word_scale(cores[j + 1]) is not None:
                current += 1
                seen = True
                j += 1
                continue
            break
        val = _word_value(cores[j])
        if val is not None:
            current += val
            seen = True
            j += 1
            continue
        scale = _word_scale(cores[j])
        if scale is not None:
            if scale == 100:
                current = (current or 1) * 100
            else:
                result += (current or 1) * scale
                current = 0
            seen = True
            j += 1
            continue
        break
    return result + current, j, seen


def _parse_fraction(cores, i):
    """Digit words after a decimal marker. Returns (digits, next_index)."""
    digits = []
    j = i
    while j < len(cores):
        d = _fraction_digit(cores[j])
        if d is None:
            break
        digits.append(d)
        j += 1
    return "".join(digits), j


def words_to_digits(text: str) -> str:
    """Replace number words with digits (Bengali + English). See module docstring."""
    if not text:
        return text
    tokens = [(m.start(), m.end(), m.group(0))
              for m in re.finditer(r"\S+", text)]
    cores = []
    for _, _, raw in tokens:
        _, core, _ = _split_token(raw)
        cores.append(_strip_bn_counter(core))

    out = []
    cursor = 0
    i = 0
    while i < len(tokens):
        start, end, raw = tokens[i]
        lead, core, trail = _split_token(raw)
        core = _strip_bn_counter(core)
        # Hyphenated English ("forty-five"): split and parse the parts.
        parts = [p for p in core.split("-") if p]
        if len(parts) >= 2 and "-" in core and all(
                p.lower() in _EN_TENS or p.lower() in _EN_ONES
                for p in parts):
            value = sum(_word_value(p) or 0 for p in parts)
            replacement = lead + str(value) + trail
            out.append(text[cursor:start])
            out.append(replacement)
            cursor = end
            i += 1
            continue
        parsed = _parse_number(cores, i)
        if parsed is not None:
            digits, nxt = parsed
            # Trailing punctuation of the last consumed token survives.
            last_trail = _split_token(tokens[nxt - 1][2])[2]
            out.append(text[cursor:start])
            out.append(lead + digits + last_trail)
            cursor = tokens[nxt - 1][1]
            i = nxt
            continue
        out.append(text[cursor:end])
        cursor = end
        i += 1
    out.append(text[cursor:])
    return "".join(out)
