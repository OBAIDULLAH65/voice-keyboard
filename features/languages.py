"""Language registry + locale-based default pack selection.

Owner rules (2026-12-22):
- Language packs follow country/locale: Bangladesh gets
  Bengali+English; a user in France gets French+English, NOT
  Bengali automatically. English is always the default second
  language. The user can change/add languages manually anytime;
  a manual choice always wins over the locale default.
- Core app stays small: language packs download lazily, only
  chosen languages; a pack loads into RAM only when text in that
  script actually appears (Hindi already works this way).
- Tiered depth: Tier 1 full grammar (bn/en/hi/ur/ar), Tier 2
  spelling + basic grammar, Tier 3 spelling only.

Grammarly's languages (verified 2026-12-22): English, Spanish,
French, German, Portuguese, Italian, Turkish, Polish, Dutch,
Czech, Ukrainian, Vietnamese, Hungarian, Swedish, Romanian,
Indonesian, Slovak, Danish, Finnish, Norwegian, Tagalog,
Korean, Hindi, Japanese, Chinese. NOT Bengali, Urdu or Arabic —
that gap is Bolun's opening.

Sizes are honest estimates for a Hunspell pack (.dic+.aff+
frequency list, uncompressed) unless marked measured. Actual
size depends on the dictionary chosen; morphologically rich
languages (German, Turkish, Finnish, Arabic) run larger.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str            # bn | en | hi | ur | fr ...
    name: str
    script: str
    dic_stem: str        # Hunspell file stem, "" if none yet
    rtl: bool = False
    bundled: bool = False
    tier: int = 3        # 1 full grammar, 2 basic, 3 spelling
    size_mb: float = 3.0  # estimated pack size, uncompressed
    source: str = "LibreOffice Hunspell (check licence per pack)"


def _L(code, name, script, stem, tier=3, size=3.0, rtl=False,
       bundled=False, source="LibreOffice Hunspell"):
    return Language(code, name, script, stem, rtl, bundled,
                    tier, size, source)


LANGUAGES: dict[str, Language] = {lang.code: lang for lang in [
    # Tier 1 — full grammar (our moat + biggest markets)
    _L("bn", "বাংলা", "bengali", "bn_BD", 1, 3.4, bundled=True,
       source="LibreOffice bn_BD, GPL-2.0 (measured 3.4 MB)"),
    _L("en", "English", "latin", "en_US", 1, 0.9, bundled=True,
       source="LibreOffice en_US, GPL-2.0 (measured 0.9 MB)"),
    _L("hi", "हिन्दी", "devanagari", "hi_IN", 1, 1.7,
       bundled=True,
       source="LibreOffice hi_IN pruned, GPL-2.0+ (measured 1.7 MB)"),
    _L("ur", "اردو", "arabic", "ur_PK", 1, 1.5, rtl=True,
       source="hunspell-ur 0.64, LGPL-2.1+ metadata; upstream "
              "dead, licence text unverified — NOT bundled"),
    _L("ar", "العربية", "arabic", "ar", 1, 6.0, rtl=True,
       source="LibreOffice ar (ayaspell), GPL/LGPL/MPL tri-licence"),
    # Tier 2 — spelling + basic grammar (Grammarly's big ones
    # plus large South/Southeast Asian languages)
    _L("es", "Español", "latin", "es_ES", 2, 4.0),
    _L("fr", "Français", "latin", "fr_FR", 2, 4.5),
    _L("de", "Deutsch", "latin", "de_DE", 2, 8.0),
    _L("pt", "Português", "latin", "pt_BR", 2, 4.0),
    _L("it", "Italiano", "latin", "it_IT", 2, 3.5),
    _L("ru", "Русский", "cyrillic", "ru_RU", 2, 5.0),
    _L("tr", "Türkçe", "latin", "tr_TR", 2, 4.0),
    _L("id", "Bahasa Indonesia", "latin", "id_ID", 2, 2.5),
    _L("ms", "Bahasa Melayu", "latin", "ms_MY", 2, 2.5),
    _L("vi", "Tiếng Việt", "latin", "vi_VN", 2, 3.0),
    _L("th", "ไทย", "thai", "th_TH", 2, 3.0),
    _L("fa", "فارسی", "arabic", "fa_IR", 2, 3.5, rtl=True),
    _L("mr", "मराठी", "devanagari", "mr_IN", 2, 3.5),
    _L("ta", "தமிழ்", "tamil", "ta_IN", 2, 3.5),
    _L("te", "తెలుగు", "telugu", "te_IN", 2, 3.5),
    _L("gu", "ગુજરાતી", "gujarati", "gu_IN", 2, 3.0),
    _L("pa", "ਪੰਜਾਬੀ", "gurmukhi", "pa_IN", 2, 3.0),
    _L("kn", "ಕನ್ನಡ", "kannada", "kn_IN", 2, 3.5),
    _L("ml", "മലയാളം", "malayalam", "ml_IN", 2, 4.0),
    _L("ne", "नेपाली", "devanagari", "ne_NP", 2, 3.0),
    _L("si", "සිංහල", "sinhala", "si_LK", 2, 3.0),
    _L("ko", "한국어", "hangul", "ko_KR", 2, 5.0,
       source="spellcheck-ko hunspell-dict-ko (licence check)"),
    _L("ja", "日本語", "japanese", "", 2, 12.0,
       source="No Hunspell word-boundary model; needs segmenter "
              "+ dictionary (e.g. Sudachi, Apache-2.0) — big"),
    _L("zh", "中文", "han", "", 2, 15.0,
       source="No Hunspell word-boundary model; needs segmenter "
              "+ dictionary — biggest pack, last"),
    # Tier 3 — spelling only (Grammarly's rest + wide coverage)
    _L("pl", "Polski", "latin", "pl_PL", 3, 6.0),
    _L("nl", "Nederlands", "latin", "nl_NL", 3, 4.0),
    _L("cs", "Čeština", "latin", "cs_CZ", 3, 4.5),
    _L("uk", "Українська", "cyrillic", "uk_UA", 3, 5.0),
    _L("hu", "Magyar", "latin", "hu_HU", 3, 7.0),
    _L("sv", "Svenska", "latin", "sv_SE", 3, 3.5),
    _L("ro", "Română", "latin", "ro_RO", 3, 4.0),
    _L("sk", "Slovenčina", "latin", "sk_SK", 3, 4.5),
    _L("da", "Dansk", "latin", "da_DK", 3, 4.0),
    _L("fi", "Suomi", "latin", "fi_FI", 3, 6.0),
    _L("no", "Norsk", "latin", "nb_NO", 3, 4.0),
    _L("tl", "Tagalog", "latin", "tl_PH", 3, 2.5),
    _L("el", "Ελληνικά", "greek", "el_GR", 3, 4.5),
    _L("bg", "Български", "cyrillic", "bg_BG", 3, 4.5),
    _L("hr", "Hrvatski", "latin", "hr_HR", 3, 4.5),
    _L("sr", "Српски", "cyrillic", "sr_RS", 3, 4.5),
    _L("lt", "Lietuvių", "latin", "lt_LT", 3, 4.5),
    _L("lv", "Latviešu", "latin", "lv_LV", 3, 4.0),
    _L("et", "Eesti", "latin", "et_EE", 3, 4.0),
    _L("sl", "Slovenščina", "latin", "sl_SI", 3, 4.0),
    _L("ca", "Català", "latin", "ca_ES", 3, 4.0),
    _L("he", "עברית", "hebrew", "he_IL", 3, 4.0, rtl=True,
       source="LibreOffice he_IL, AGPL-3+ (check before bundle)"),
    _L("az", "Azərbaycan", "latin", "az_AZ", 3, 3.5),
    _L("kk", "Қазақша", "cyrillic", "kk_KZ", 3, 4.0),
    _L("uz", "O'zbek", "latin", "uz_UZ", 3, 3.0),
    _L("mn", "Монгол", "cyrillic", "mn_MN", 3, 3.5),
    _L("ka", "ქართული", "georgian", "ka_GE", 3, 3.5),
    _L("hy", "Հայերեն", "armenian", "hy_AM", 3, 3.5),
    _L("my", "မြန်မာ", "myanmar", "my_MM", 3, 3.0),
    _L("km", "ខ្មែរ", "khmer", "km_KH", 3, 3.0),
    _L("lo", "ລາວ", "lao", "lo_LA", 3, 2.5),
    _L("sw", "Kiswahili", "latin", "sw_KE", 3, 2.5),
    _L("am", "አማርኛ", "ethiopic", "am_ET", 3, 3.0),
    _L("af", "Afrikaans", "latin", "af_ZA", 3, 3.0),
    _L("ps", "پښتو", "arabic", "ps_AF", 3, 3.0, rtl=True),
    _L("ku", "Kurdî", "latin", "ku_TR", 3, 3.0),
]}

# Country -> default first language (locale country wins over
# locale language when they disagree, e.g. en_FR -> French).
COUNTRY_LANG = {
    "BD": "bn", "IN": "hi", "PK": "ur", "FR": "fr", "DE": "de",
    "ES": "es", "MX": "es", "AR": "es", "CO": "es", "PT": "pt",
    "BR": "pt", "IT": "it", "TR": "tr", "PL": "pl", "NL": "nl",
    "CZ": "cs", "UA": "uk", "VN": "vi", "HU": "hu", "SE": "sv",
    "RO": "ro", "ID": "id", "MY": "ms", "SK": "sk", "DK": "da",
    "FI": "fi", "NO": "no", "PH": "tl", "KR": "ko", "JP": "ja",
    "CN": "zh", "TW": "zh", "HK": "zh", "RU": "ru", "TH": "th",
    "IR": "fa", "AF": "ps", "EG": "ar", "SA": "ar", "AE": "ar",
    "IQ": "ar", "DZ": "ar", "MA": "ar", "LK": "si", "NP": "ne",
    "MM": "my", "KH": "km", "LA": "lo", "IL": "he", "GR": "el",
    "BG": "bg", "HR": "hr", "RS": "sr", "LT": "lt", "LV": "lv",
    "EE": "et", "SI": "sl", "KE": "sw", "ET": "am", "ZA": "af",
    "GE": "ka", "AM": "hy", "AZ": "az", "KZ": "kk", "UZ": "uz",
    "MN": "mn",
}
# Indian states are not in the locale country; language part of
# the locale (ta_IN, mr_IN...) still routes correctly below.


def parse_locale(locale: str | None) -> tuple[str, str]:
    """'bn_BD.UTF-8' / 'fr-FR' -> ('bn', 'BD')."""
    if not locale:
        return "", ""
    loc = locale.split(".")[0].split("@")[0].replace("-", "_")
    parts = [p for p in loc.split("_") if p]
    lang = parts[0].lower() if parts else ""
    country = parts[1].upper() if len(parts) > 1 else ""
    return lang, country


def default_packs(locale: str | None = None) -> list[str]:
    """Default language packs for a locale: local language first,
    English always second. Bangladesh -> [bn, en]; France ->
    [fr, en] (no Bengali); en_US -> [en]; unknown -> [en]."""
    lang, country = parse_locale(locale)
    first = COUNTRY_LANG.get(country) or (
        lang if lang in LANGUAGES else "")
    # A specific Indian language locale (ta_IN) beats Hindi.
    if country == "IN" and lang in LANGUAGES and lang != "en":
        first = lang
    packs = []
    for code in (first, "en"):
        if code and code in LANGUAGES and code not in packs:
            packs.append(code)
    return packs or ["en"]


def resolve_packs(locale: str | None = None,
                  user_selected: list[str] | None = None,
                  ) -> list[str]:
    """Manual user choice always wins; else locale default.
    Unknown codes are dropped, English kept available."""
    if user_selected:
        packs = [c for c in user_selected if c in LANGUAGES]
        if packs:
            return packs
    return default_packs(locale)


def detect_locale() -> str:
    """Best-effort OS locale: Windows user locale first, then
    environment, then Python locale. Never raises."""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(85)
        if ctypes.windll.kernel32.GetUserDefaultLocaleName(
                buf, len(buf)):
            return buf.value
    except Exception:
        pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        val = os.environ.get(var)
        if val and val not in ("C", "POSIX"):
            return val.split(":")[0]
    try:
        import locale as _locale
        return _locale.getdefaultlocale()[0] or ""
    except Exception:
        return ""


def pack_plan(locale: str | None = None,
              user_selected: list[str] | None = None) -> dict:
    """What to download/load: chosen packs, sizes, bundled ones
    already present. Core app ships bn+en+hi data today; other
    packs are lazy downloads of roughly size_mb each."""
    packs = resolve_packs(locale, user_selected)
    return {
        "packs": packs,
        "download_mb": round(sum(
            LANGUAGES[c].size_mb for c in packs
            if not LANGUAGES[c].bundled), 1),
        "total_mb": round(sum(
            LANGUAGES[c].size_mb for c in packs), 1),
        "tiers": {c: LANGUAGES[c].tier for c in packs},
    }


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
    r"|[\u0900-\u0963\u0970-\u097F\u200c\u200d]+"
    r"|[\u0600-\u06FF\u0750-\u077F\uFB50-\uFDFF\uFE70-\uFEFF"
    r"\u200c\u200d]+"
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
