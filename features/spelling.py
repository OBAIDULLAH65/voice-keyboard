"""Spelling alphabet — spell a name out loud, letter by letter (feature #8).

Say "spell ShopMartify" (or Bengali "বানান করে ...") and then the
letter-words; the app types the name exactly and learns it into the
dictionary (features/dictionary.py, the #4 store).

Two tables:
  * NATO for Latin letters (alpha = A, bravo = B, ...).
  * A Bengali letter-word table designed for this app: one distinct,
    speakable Bengali word per letter (ক -> কলম, ম -> মাছ, ...).
    Letters no Bengali word starts with (ঙ, ঞ, ণ, ং, ঃ, ঁ, ৎ, য়, ড়, ঢ়)
    use a common word CONTAINING the letter (ঙ -> রং, ণ -> বর্ণ).

INTEGRATION (for the coordinator — this module does NOT wire itself in):
  Config fields needed (ui/config.py DEFAULTS):
    - ``spelling_enabled`` (bool, default True): master switch for
      the spell command.
    - ``dictionary_path`` / ``dictionary_enabled`` — same as
      features/dictionary.py (a spelled word is learned there via
      ``spell_and_learn()``).
  main.py hook points:
    - In ``on_transcript_ready`` (BEFORE ReviewDialog opens, and
      before ``dictionary.apply_hotwords``): call
      ``spell_and_learn(text, dictionary)``; when it returns a word,
      replace the transcript with that word for this turn (the user
      was spelling, not dictating a sentence) — or, if the transcript
      mixes spelling with other dictation, replace just the spelled
      segment. Coordinator to decide the exact UX; the function
      returns the spelled word (or None) and already learns it.
    - The spelled word lands in the dictionary with
      spelling=<the letter-words spoken>, so feature #4's store and
      the hotwords list both gain it at once.
  No new config for the tables: they are fixed data in this module.
"""
from __future__ import annotations

import re

from .dictionary import Dictionary

# -- NATO alphabet ------------------------------------------------------
NATO_TABLE = {
    "a": "alpha", "b": "bravo", "c": "charlie", "d": "delta",
    "e": "echo", "f": "foxtrot", "g": "golf", "h": "hotel",
    "i": "india", "j": "juliett", "k": "kilo", "l": "lima",
    "m": "mike", "n": "november", "o": "oscar", "p": "papa",
    "q": "quebec", "r": "romeo", "s": "sierra", "t": "tango",
    "u": "uniform", "v": "victor", "w": "whiskey", "x": "xray",
    "y": "yankee", "z": "zulu",
}
NATO_WORD_TO_LETTER = {v: k for k, v in NATO_TABLE.items()}

# -- Bengali letter-word table (designed for this app) ------------------
# One distinct, speakable word per letter. "*" marks letters no word
# starts with: the word CONTAINS the letter instead.
BENGALI_TABLE = {
    # vowels
    "অ": "অজগর", "আ": "আম", "ই": "ইঁদুর", "ঈ": "ঈগল",
    "উ": "উট", "ঊ": "ঊষা", "ঋ": "ঋষি", "এ": "এলাচ",
    "ঐ": "ঐরাবত", "ও": "ওল", "ঔ": "ঔষধ",
    # consonants
    "ক": "কলম", "খ": "খাতা", "গ": "গরু", "ঘ": "ঘড়ি",
    "ঙ": "রং",      # * contains ঙ
    "চ": "চশমা", "ছ": "ছাতা", "জ": "জাহাজ", "ঝ": "ঝড়",
    "ঞ": "জ্ঞান",   # * contains ঞ
    "ট": "টমেটো", "ঠ": "ঠাকুর", "ড": "ডালিম", "ঢ": "ঢাকা",
    "ণ": "বর্ণ",    # * contains ণ
    "ত": "তালা", "থ": "থালা", "দ": "দরজা", "ধ": "ধান",
    "ন": "নদী", "প": "পাখি", "ফ": "ফুল", "ব": "বই",
    "ভ": "ভাত", "ম": "মাছ", "য": "যান", "র": "রবি",
    "ল": "লতা", "শ": "শাপলা", "ষ": "ষাঁড়", "স": "সূর্য",
    "হ": "হাতি",
    "ড়": "গাড়ি", "ঢ়": "আষাঢ়", "য়": "ময়ূর",
    "ৎ": "হঠাৎ", "ং": "বাংলা", "ঃ": "দুঃখ", "ঁ": "চাঁদ",
}
BENGALI_WORD_TO_LETTER = {v: k for k, v in BENGALI_TABLE.items()}

# -- digits --------------------------------------------------------------
ENGLISH_DIGIT_WORDS = {
    "zero": "0", "oh": "0", "one": "1", "two": "2", "three": "3",
    "four": "4", "five": "5", "six": "6", "seven": "7",
    "eight": "8", "nine": "9",
}
BENGALI_DIGIT_WORDS = {
    "শূন্য": "0", "এক": "1", "দুই": "2", "তিন": "3", "চার": "4",
    "পাঁচ": "5", "ছয়": "6", "সাত": "7", "আট": "8", "নয়": "9",
}
BENGALI_DIGITS = {"০": "0", "১": "1", "২": "2", "৩": "3", "৪": "4",
                  "৫": "5", "৬": "6", "৭": "7", "৮": "8", "৯": "9"}

TRIGGERS = ("spell that", "spell", "বানান করে", "বানানটা", "বানান")
# NOTE: no \b after the trigger -- Bengali vowel signs (e.g. the ে in
# করে) are Unicode marks, not \w, so \b fails after them and the
# longer "বানান করে" alternative would never match. (?=\s|$) is the
# boundary instead: the trigger must end at whitespace / end-of-text.
_TRIGGER_RE = re.compile(
    r"(spell that|spell|বানান করে|বানানটা|বানান)(?=\s|$)\s*",
    re.IGNORECASE)


# Independent vowel -> dependent vowel sign, used when a vowel letter
# is spelled right after a consonant: ম + আ is written মা, not মআ.
# (অ is the inherent vowel: ম + অ is just ম.) Applied only when the
# whole spelled sequence is Bengali letters.
_BENGALI_VOWEL_SIGNS = {
    "আ": "া", "ই": "ি", "ঈ": "ী", "উ": "ু", "ঊ": "ূ",
    "ঋ": "ৃ", "এ": "ে", "ঐ": "ৈ", "ও": "ো", "ঔ": "ৌ",
}
_BENGALI_RANGE = ("\u0980", "\u09FF")


def _join_letters(letters: list[str]) -> str:
    """Join spelled letters into a word, honouring Bengali spelling.

    A Bengali vowel spelled after a consonant becomes its dependent
    sign (ম + আ -> মা), so spelling "মাছ আম মাছ আম" yields "মামা".
    Latin / mixed sequences join plainly.
    """
    if not letters:
        return ""
    if all(_BENGALI_RANGE[0] <= ch <= _BENGALI_RANGE[1] for ch in letters):
        out: list[str] = []
        for ch in letters:
            if ch == "অ" and out:
                continue  # inherent vowel: adds nothing after a consonant
            if ch in _BENGALI_VOWEL_SIGNS and out:
                out.append(_BENGALI_VOWEL_SIGNS[ch])
            else:
                out.append(ch)
        return "".join(out)
    return "".join(letters)


def _token_to_char(token: str) -> str | None:
    """Map one spoken token to a single letter/digit, or None."""
    tok = token.strip().strip(",.?!")
    if not tok:
        return None
    low = tok.lower()
    if low in NATO_WORD_TO_LETTER:
        return NATO_WORD_TO_LETTER[low]
    if low in ENGLISH_DIGIT_WORDS:
        return ENGLISH_DIGIT_WORDS[low]
    if tok in BENGALI_WORD_TO_LETTER:
        return BENGALI_WORD_TO_LETTER[tok]
    if tok in BENGALI_DIGIT_WORDS:
        return BENGALI_DIGIT_WORDS[tok]
    if tok in BENGALI_DIGITS:
        return BENGALI_DIGITS[tok]
    if len(tok) == 1 and (tok.isalpha() or tok.isdigit()):
        # A bare letter/digit spoken as itself: "s", "হ", "7".
        return tok
    if tok.isdigit():
        return tok  # multi-digit run spoken as one token, e.g. "70"
    return None


def parse_spelling(transcript: str,
                   dictionary: Dictionary | None = None) -> str | None:
    """Parse a spelling command from *transcript*.

    Detects a trigger ("spell", "spell that", "বানান", "বানান করে",
    ...), maps the letter-words after it to letters, and returns the
    spelled word — or None when there is no trigger or any following
    word is unknown. Digits work too ("seven" -> "7", "০" -> "0").

    When *dictionary* is given and the spelled letters match a known
    word case-insensitively, the dictionary's canonical casing is
    returned (so spelling S-H-O-P-... yields "ShopMartify", not
    "shopmartify").
    """
    if not transcript:
        return None
    match = _TRIGGER_RE.search(transcript)
    if not match:
        return None
    rest = transcript[match.end():].strip()
    if not rest:
        return None
    tokens = rest.split()
    letters: list[str] = []
    for tok in tokens:
        ch = _token_to_char(tok)
        if ch is None:
            return None
        letters.append(ch)
    if not letters:
        return None
    spelled = _join_letters(letters)
    if dictionary is not None:
        entry = dictionary.lookup(spelled)
        if entry:
            return entry["word"]
        # A spelled word that differs only by case from a known word
        # is already handled by lookup(); nothing else to canonicalise.
    return spelled


def spell_and_learn(transcript: str,
                    dictionary: Dictionary | None = None) -> str | None:
    """Parse a spelling command and learn the word into the dictionary.

    Returns the spelled word, or None when there is no spelling
    command. The word is added with spelling=<the letter-words as
    spoken>, source="spelling", so it joins the hotwords list and the
    #4 auto-learn store at once. With no dictionary given, parsing
    still happens but nothing is learned.
    """
    if not transcript:
        return None
    match = _TRIGGER_RE.search(transcript)
    if not match:
        return None
    rest = transcript[match.end():].strip()
    word = parse_spelling(transcript, dictionary)
    if word is None:
        return None
    if dictionary is not None:
        dictionary.add(word, spelling=rest, source="spelling")
    return word
