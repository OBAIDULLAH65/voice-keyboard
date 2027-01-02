"""Per-language font choice for Talkvia (pure Python, lazy Qt).

Owner request 2026-12-22: Bengali fonts (Unicode + SutonnyMJ /
Sonar Bangla) and other languages' fonts must be selectable while
writing. Rules honoured here:

- Internal text and spell check are ALWAYS Unicode. A font choice
  changes rendering (panel/preview) and, only for legacy Bijoy
  fonts, the encoding used when inserting into the target app
  (see features/bijoy.py). Unicode output is the default.
- Only clean-licence fonts are bundled: Hind Siliguri (SIL OFL
  1.1, Regular+Bold, ~0.54 MB) ships in features/data/fonts/ so
  Bengali renders correctly even on a PC with no Bengali font.
  SutonnyMJ / Sonar Bangla are proprietary legacy fonts -- never
  bundled; they are supported when already installed on the
  user's PC (conversion + font name), nothing more.
- Any font installed on the user's PC is selectable by name, for
  every language, through the same generic mechanism
  (config ``fonts``: {"bn": "...", "en": "...", "hi": ...}).
- Light: nothing loads at import or while the panel is closed.
  Bundled-font registration and installed-font enumeration happen
  only when settings/panel actually open (lazy Qt import).
"""
from __future__ import annotations

import os
import re

# "" means: let the system pick (no explicit family).
SYSTEM_FONT = ""

# Sensible per-language defaults. Bengali defaults to the bundled
# Hind Siliguri so conjuncts render correctly everywhere; English
# to Calibri (Word/office default on Windows).
DEFAULT_FONTS = {
    "bn": "Hind Siliguri",
    "en": "Calibri",
    "hi": "Noto Sans Devanagari",
    "mr": "Noto Sans Devanagari",
    "ne": "Noto Sans Devanagari",
    "ur": "Noto Nastaliq Urdu",
    "ar": "Noto Naskh Arabic",
    "fa": "Noto Naskh Arabic",
    "ta": "Noto Sans Tamil",
    "te": "Noto Sans Telugu",
    "kn": "Noto Sans Kannada",
    "ml": "Noto Sans Malayalam",
    "gu": "Noto Sans Gujarati",
    "pa": "Noto Sans Gurmukhi",
    "or": "Noto Sans Oriya",
    "as": "Noto Sans Bengali",
    "zh": "Noto Sans SC",
    "ja": "Noto Sans JP",
    "ko": "Noto Sans KR",
    "th": "Noto Sans Thai",
    "ru": "Noto Sans",
    "uk": "Noto Sans",
    "el": "Noto Sans",
    "he": "Noto Sans Hebrew",
}

# Suggested choices per language (the settings combo is editable:
# any installed font name can be typed/picked as well).
FONT_CHOICES = {
    "bn": [
        "Hind Siliguri",          # bundled, OFL
        "Noto Sans Bengali",
        "Nikosh",
        "SolaimanLipi",
        "Kalpurush",
        "Nirmala UI",
        "SutonnyMJ",              # legacy Bijoy, if installed
        "Sonar Bangla",           # legacy Bijoy, if installed
        SYSTEM_FONT,
    ],
    "en": [
        "Calibri", "Arial", "Times New Roman", "Cambria",
        "Georgia", "Segoe UI", SYSTEM_FONT,
    ],
    "hi": ["Noto Sans Devanagari", "Mangal", "Nirmala UI", SYSTEM_FONT],
    "ur": ["Noto Nastaliq Urdu", "Noto Naskh Arabic", SYSTEM_FONT],
    "ar": ["Noto Naskh Arabic", "Traditional Arabic", SYSTEM_FONT],
}

# Legacy Bijoy-encoded font families (name match, case-insensitive).
# Selecting one means: insert Bijoy codes (features/bijoy.py) so
# old Word/office files keep working. Everything else is Unicode.
_BIJOY_FONT_RE = re.compile(
    r"sutonny|sonar\s*bangla|bijoy|tonnymj|sulekha|boishakhi", re.I)

BUNDLED_FONTS = (
    ("Hind Siliguri", "HindSiliguri-Regular.ttf"),
    ("Hind Siliguri", "HindSiliguri-Bold.ttf"),
)
BUNDLED_FONT_LICENCE = "SIL Open Font License 1.1 (features/data/fonts/OFL-HindSiliguri.txt)"


def normalise_lang(lang: str) -> str:
    """'bn-BD' / 'BN' -> 'bn'; '' stays ''."""
    if not isinstance(lang, str):
        return ""
    return lang.strip().lower().replace("_", "-").split("-")[0]


def default_font(lang: str) -> str:
    return DEFAULT_FONTS.get(normalise_lang(lang), SYSTEM_FONT)


def font_choices(lang: str) -> list[str]:
    """Suggested fonts for a language; generic for every language."""
    code = normalise_lang(lang)
    choices = FONT_CHOICES.get(code)
    if choices is None:
        choices = [default_font(code), "Noto Sans", SYSTEM_FONT]
    # De-duplicate, keep order.
    seen, out = set(), []
    for name in choices:
        if name not in seen:
            seen.add(name)
            out.append(name)
    return out


def sanitise_font_name(name) -> str:
    """A font family name safe to store: str, trimmed, no control
    characters, bounded length. '' = system default."""
    if not isinstance(name, str):
        return SYSTEM_FONT
    name = "".join(c for c in name if c >= " " and c != "\x7f").strip()
    return name[:80]


def font_for(fonts: dict | None, lang: str) -> str:
    """Chosen font for a language from a config ``fonts`` dict,
    falling back to the per-language default."""
    code = normalise_lang(lang)
    if isinstance(fonts, dict):
        chosen = sanitise_font_name(fonts.get(code, ""))
        if chosen:
            return chosen
    return default_font(code)


def is_bijoy_font(name: str) -> bool:
    return bool(name) and bool(_BIJOY_FONT_RE.search(name))


def encoding_for_font(name: str) -> str:
    """'bijoy' for legacy Bijoy fonts, else 'unicode'."""
    return "bijoy" if is_bijoy_font(name) else "unicode"


def bundled_font_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "data", "fonts")


def bundled_font_paths() -> list[str]:
    base = bundled_font_dir()
    return [os.path.join(base, fname) for _fam, fname in BUNDLED_FONTS]


_registered = False


def register_bundled_fonts() -> list[str]:
    """Register bundled fonts with Qt (call when a window opens).

    Lazy and idempotent; returns the family names registered.
    Headless/no-Qt environments return [] instead of raising, so
    panel/settings code can call this unconditionally on open.
    """
    global _registered
    if _registered:
        return [fam for fam, _f in BUNDLED_FONTS]
    try:
        from PySide6.QtGui import QFontDatabase
    except Exception:
        return []
    families = []
    for family, fname in BUNDLED_FONTS:
        path = os.path.join(bundled_font_dir(), fname)
        if os.path.isfile(path):
            if QFontDatabase.addApplicationFont(path) >= 0:
                families.append(family)
    _registered = True
    return families


def installed_font_families() -> list[str]:
    """Fonts installed on this PC (settings picker), [] headless.

    Enumerated only when settings opens -- never at startup.
    """
    try:
        from PySide6.QtGui import QFontDatabase
        return sorted(QFontDatabase.families())
    except Exception:
        return []


def insert_encoding(font_mode: str, output_encoding: str = "unicode",
                    detected_font_name: str | None = None) -> str:
    """Encoding for text inserted at the cursor: 'bijoy'|'unicode'.

    Owner rule 2027-01-02: manual choice overrides; in "auto" mode
    the font already set at the cursor decides (Word file in
    SutonnyMJ/Sonar Bangla -> Bijoy codes, Unicode font -> Unicode).
    Unknown/undetected font falls back to Unicode, never guesses
    Bijoy. Internal text/check stay Unicode either way.
    """
    if output_encoding == "bijoy" or font_mode in ("sutonnymj",
                                                   "sonar_bangla"):
        return "bijoy"
    if font_mode == "auto" and detected_font_name:
        return encoding_for_font(detected_font_name)
    return "unicode"
