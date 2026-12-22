"""Language registry — bn/en today, Hindi/Urdu plug in the same way.

Each language is a data pack (Hunspell .dic/.aff + extra/freq/
bigram files) plus script routing. Adding a language must not
touch the bn/en paths: tokens are routed by Unicode script block,
and a language with no dictionary installed simply reports no
spelling issues (never flags correct text it cannot judge).

Data findings (2026-12-22, see features/data/LANGUAGES.md):
- Hindi hi_IN: LibreOffice dictionaries, GPL-2.0-or-later —
  same family as bn_BD already shipped; bundle after size/
  quality check with attribution.
- Urdu ur_PK/ur_IN: hunspell-ur 0.64 (Mozilla add-on dictionary,
  word list from CRULP), packaged LGPLv2+; old (2010) and not in
  LibreOffice — verify contents/licence text before bundling.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str            # bn | en | hi | ur
    name: str
    script: str          # bengali | latin | devanagari | arabic
    dic_stem: str        # Hunspell file stem, "" if none yet
    rtl: bool = False
    bundled: bool = False


LANGUAGES: dict[str, Language] = {
    "bn": Language("bn", "বাংলা", "bengali", "bn_BD", bundled=True),
    "en": Language("en", "English", "latin", "en_US", bundled=True),
    "hi": Language("hi", "हिन्दी", "devanagari", "hi_IN"),
    "ur": Language("ur", "اردو", "arabic", "ur_PK", rtl=True),
}

# Script blocks used for token routing. Arabic block covers Urdu
# (Nastaliq uses the same Unicode block; presentation forms are
# normalised by the checker before lookup when ur data lands).
_SCRIPT_RANGES = (
    ("bengali", 0x0980, 0x09FF),
    ("devanagari", 0x0900, 0x097F),
    ("arabic", 0x0600, 0x06FF),
    ("arabic", 0x0750, 0x077F),
    ("arabic", 0xFB50, 0xFDFF),
    ("arabic", 0xFE70, 0xFEFF),
)
_SCRIPT_LANG = {"bengali": "bn", "devanagari": "hi", "arabic": "ur"}

TOKEN_RE = re.compile(
    r"[\u0980-\u09FF\u200c\u200d]+"
    r"|[\u0900-\u097F\u200c\u200d]+"
    r"|[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF\u200c\u200d]+"
    r"|[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f]+"
    r"(?:'[A-Za-z\u00c0-\u00d6\u00d8-\u00f6\u00f8-\u024f]+)?")


def script_of(word: str) -> str:
    for ch in word:
        o = ord(ch)
        for name, lo, hi in _SCRIPT_RANGES:
            if lo <= o <= hi:
                return name
        if ch.isalpha() and o < 0x250:
            return "latin"
    return "latin"


def lang_of(word: str) -> str:
    return _SCRIPT_LANG.get(script_of(word), "en")


def tokens(text: str) -> list[tuple[str, int, int, str]]:
    """(word, start, end, lang) for every script Bolun knows."""
    return [(m.group(), m.start(), m.end(), lang_of(m.group()))
            for m in TOKEN_RE.finditer(text)]
