"""Language registry + locale-based default pack selection.

Owner rules (2026-12-22, expanded same day to ALL languages):
- Every major written language worldwide is in the registry:
  Asia first (India, Pakistan, Nepal, Bhutan, East/Southeast/
  Central/West Asia), then Europe, the Americas (incl. Canada),
  Africa and Oceania. 180+ entries.
- Language packs follow country/locale: Bangladesh gets
  Bengali+English; France gets French+English, NOT Bengali;
  Canada gets English+French; Australia English. English is the
  default second language almost everywhere. Manual choice wins.
- Core app stays light: only bn+en+hi data ships in the core.
  Every other language is a lazy-download pack (data in
  features/data/packs/ in the repo, served as a download; the
  shipped app fetches only chosen packs into models/). A pack
  loads into RAM only when its script appears / it is selected,
  and unloads on idle.
- Tiered depth: Tier 1 full grammar (bn/en/hi/ur, ar planned),
  Tier 2 spelling + basic grammar, Tier 3 spelling only.
- Status per language: "core" (bundled), "pack" (clean-licence
  data verified + pack built, lazy download), "planned" (source
  identified, licence/data not yet verified), "blocked"
  (licence unverifiable/restrictive today), "segmenter"
  (no word boundaries; needs a segmenter, never flagged).
  Adding a language = registry entry + pack data; the generic
  loader in features/bn_check.py does the rest.

Grammarly's languages (verified 2026-12-22): English, Spanish,
French, German, Portuguese, Italian, Turkish, Polish, Dutch,
Czech, Ukrainian, Vietnamese, Hungarian, Swedish, Romanian,
Indonesian, Slovak, Danish, Finnish, Norwegian, Tagalog,
Korean, Hindi, Japanese, Chinese. NOT Bengali, Urdu or Arabic.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str            # bn | en | hi | ur | fr ...
    name: str            # native name
    script: str
    dic_stem: str        # Hunspell file stem, "" if none yet
    rtl: bool = False
    bundled: bool = False   # ships in core app (bn/en/hi only)
    tier: int = 3        # 1 full grammar, 2 basic, 3 spelling
    size_mb: float = 3.0  # pack size estimate/measured, uncompressed
    source: str = "source/licence to verify before bundling"
    english: str = ""    # English name
    region: str = ""     # asia | europe | americas | africa | oceania
    status: str = "planned"  # core|pack|planned|blocked|segmenter


# (code, english, native, script, stem, tier, size_mb, status,
#  source, region, rtl)
_LO = "LibreOffice dictionaries"
_VERIFY = ("Hunspell/wordlist source to verify "
           "(LibreOffice/wooorm/Debian/Wiktionary)")

_RAW = [
    # ---- Tier 1 core / moat ----
    ("bn", "Bengali", "বাংলা", "bengali", "bn_BD", 1, 3.4, "core",
     f"{_LO} bn_BD, GPL-2.0 (measured)", "asia", False),
    ("en", "English", "English", "latin", "en_US", 1, 0.9, "core",
     f"{_LO} en_US, GPL-2.0 (measured)", "global", False),
    ("hi", "Hindi", "हिन्दी", "devanagari", "hi_IN", 1, 1.7, "core",
     f"{_LO} hi_IN pruned, GPL-2.0+ (measured)", "asia", False),
    ("ur", "Urdu", "اردو", "arabic", "ur_PK", 1, 1.5, "pack",
     "Wiktionary (Urdu) via kaikki.org wiktextract, CC BY-SA 4.0; wordlist-only, diacritics stripped (hunspell-ur still not bundled)",
     "asia", True),
    ("ar", "Arabic", "العربية", "arabic", "ar", 1, 6.0, "pack",
     f"{_LO} ar (ayaspell), GPL-2.0+/LGPL-2.1+/MPL-1.1 tri-licence",
     "asia", True),
    # ---- South Asia: India ----
    ("as", "Assamese", "অসমীয়া", "bengali", "as_IN", 2, 1.9, "pack",
     f"{_LO} as_IN (Lachit), GPL-3.0", "asia", False),
    ("mr", "Marathi", "मराठी", "devanagari", "mr_IN", 2, 1.1, "pack",
     f"{_LO} mr_IN, GPL-2.0", "asia", False),
    ("te", "Telugu", "తెలుగు", "telugu", "te_IN", 2, 3.4, "pack",
     f"{_LO} te_IN (IndLinux Aspell adaptation), GPL-2.0+",
     "asia", False),
    ("ta", "Tamil", "தமிழ்", "tamil", "ta_IN", 2, 2.5, "pack",
     f"{_LO} ta_IN, MPL-1.1", "asia", False),
    ("kn", "Kannada", "ಕನ್ನಡ", "kannada", "kn_IN", 2, 0.1, "pack",
     f"{_LO} kn_IN, GPL-2.0+ (Aspell wordlist)", "asia", False),
    ("ml", "Malayalam", "മലയാളം", "malayalam", "ml_IN", 2, 3.5,
     "pack",
     "Debian hunspell-ml 0.1-3 (SMC), GPL-3+ (copyright in package)", "asia", False),
    ("gu", "Gujarati", "ગુજરાતી", "gujarati", "gu_IN", 2, 3.8,
     "pack", f"{_LO} gu_IN (Utkarsh), GPL", "asia", False),
    ("pa", "Punjabi", "ਪੰਜਾਬੀ", "gurmukhi", "pa_IN", 2, 0.1, "pack",
     f"{_LO} pa_IN, GPL-2.0-or-later (Fedora metadata); "
     "small wordlist, Shahmukhi (Arabic script) variant planned",
     "asia", False),
    ("or", "Odia", "ଓଡ଼ିଆ", "odia", "or_IN", 2, 0.1, "pack",
     "Wiktionary (Odia) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("sa", "Sanskrit", "संस्कृतम्", "devanagari", "sa_IN", 3, 15.5,
     "pack", "Wiktionary (Sanskrit) via kaikki.org, CC BY-SA 4.0; wordlist-only",
     "asia", False),
    ("mai", "Maithili", "मैथिली", "devanagari", "mai_IN", 3, 3.0,
     "pack", "Wiktionary (Maithili lemmas, en.wiktionary) CC BY-SA 4.0; wordlist-only, thin starter (no kaikki/Aspell/wooorm/Debian pack)", "asia", False),
    ("sat", "Santali", "ᱥᱟᱱᱛᱟᱲᱤ", "olchiki", "sat_IN", 3, 2.0,
     "pack", "Wiktionary (Santali, Ol Chiki) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("ks", "Kashmiri", "کٲشیر", "arabic", "ks_IN", 3, 2.5,
     "pack", "Wiktionary (Kashmiri) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", True),
    ("sd", "Sindhi", "سنڌي", "arabic", "sd_PK", 3, 2.5, "pack",
     "Wiktionary (Sindhi) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin; Devanagari variant planned", "asia", True),
    ("doi", "Dogri", "डोगरी", "devanagari", "doi_IN", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("mni", "Manipuri", "ꯃꯩꯇꯩꯂꯣꯟ", "meetei", "mni_IN", 3, 2.0,
     "pack", "Wiktionary (Manipuri) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin, Meetei Mayek only", "asia", False),
    ("brx", "Bodo", "बर'", "devanagari", "brx_IN", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("kok", "Konkani", "कोंकणी", "devanagari", "kok_IN", 3, 2.5,
     "pack", "Wiktionary (Konkani) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("bho", "Bhojpuri", "भोजपुरी", "devanagari", "bho_IN", 3, 0.001,
     "pack", "Wiktionary (Bhojpuri) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("mag", "Magahi", "मगही", "devanagari", "mag_IN", 3, 2.0,
     "pack", "Wiktionary (Magahi) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("raj", "Rajasthani", "राजस्थानी", "devanagari", "raj_IN", 3,
     2.5, "planned", _VERIFY, "asia", False),
    ("hne", "Chhattisgarhi", "छत्तीसगढ़ी", "devanagari", "hne_IN",
     3, 2.0, "planned", _VERIFY, "asia", False),
    ("awa", "Awadhi", "अवधी", "devanagari", "awa_IN", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("tcy", "Tulu", "ತುಳು", "kannada", "tcy_IN", 3, 0.001, "pack",
     "Wiktionary (Tulu) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("kha", "Khasi", "Khasi", "latin", "kha_IN", 3, 0.001, "pack",
     "Wiktionary (Khasi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("lus", "Mizo", "Mizo ṭawng", "latin", "lus_IN", 3, 2.0,
     "pack", "Wiktionary (Mizo) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("grt", "Garo", "A·chik", "latin", "grt_IN", 3, 0.003, "pack", "Wiktionary (Garo) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("njo", "Ao Naga", "Ao", "latin", "njo_IN", 3, 2.0, "planned",
     _VERIFY, "asia", False),
    # ---- Pakistan ----
    ("ps", "Pashto", "پښتو", "arabic", "ps_AF", 2, 3.0, "pack",
     "Wiktionary (Pashto) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", True),
    ("bal", "Balochi", "بلوچی", "arabic", "bal_PK", 3, 2.5,
     "planned", _VERIFY, "asia", True),
    ("skr", "Saraiki", "سرائیکی", "arabic", "skr_PK", 3, 0.001,
     "pack", "Wiktionary (Saraiki) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", True),
    ("hno", "Hindko", "ہندکو", "arabic", "hno_PK", 3, 2.0,
     "planned", _VERIFY, "asia", True),
    ("brh", "Brahui", "براہوئی", "arabic", "brh_PK", 3, 0.001,
     "pack", "Wiktionary (Brahui) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", True),
    ("scl", "Shina", "شینا", "arabic", "scl_PK", 3, 2.0, "planned",
     _VERIFY, "asia", True),
    ("khw", "Khowar", "کھوار", "arabic", "khw_PK", 3, 0.001,
     "pack", "Wiktionary (Khowar) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", True),
    ("pbu", "Northern Pashto", "پښتو", "arabic", "pbu_PK", 3, 2.5,
     "planned", _VERIFY, "asia", True),
    # ---- Nepal / Bhutan / Sri Lanka / Maldives ----
    ("ne", "Nepali", "नेपाली", "devanagari", "ne_NP", 2, 0.9, "pack",
     f"{_LO} ne_NP (Madan Puraskar Pustakalaya), LGPL-2.1",
     "asia", False),
    ("thr", "Tharu", "थारू", "devanagari", "thr_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("tmg", "Tamang", "तामाङ", "devanagari", "tmg_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("new", "Nepal Bhasa", "नेपाल भाषा", "devanagari", "new_NP", 3,
     2.5, "planned", _VERIFY, "asia", False),
    ("bjj", "Bajjika", "बज्जिका", "devanagari", "bjj_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("mgp", "Magar", "मगर", "devanagari", "mgp_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("dty", "Doteli", "डोटेली", "devanagari", "dty_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("lif", "Limbu", "ᤕᤠᤰᤌᤢᤱᤒᤠ", "limbu", "lif_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("gvr", "Gurung", "गुरुङ", "devanagari", "gvr_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("kir", "Rai", "राई", "devanagari", "kir_NP", 3, 2.0, "planned",
     _VERIFY, "asia", False),
    ("xsr", "Sherpa", "शेर्पा", "devanagari", "xsr_NP", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("dz", "Dzongkha", "རྫོང་ཁ", "tibetan", "dz_BT", 3, 2.5,
     "pack",
     "Debian hunspell-dz 0.1.0, CC0-1.0 (copyright in package); small 401-root list",
     "asia", False),
    ("tsj", "Tshangla", "ཚང་ལ", "tibetan", "tsj_BT", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    ("si", "Sinhala", "සිංහල", "sinhala", "si_LK", 2, 1.1, "pack",
     f"{_LO} si_LK, GPL-3.0", "asia", False),
    ("dv", "Dhivehi", "ދިވެހި", "thaana", "dv_MV", 3, 2.5, "pack",
     "Wiktionary (Dhivehi) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", True),
    # ---- East Asia ----
    ("zh", "Chinese", "中文", "han", "", 2, 15.0, "segmenter",
     "no word boundaries; needs segmenter + dictionary — last",
     "asia", False),
    ("yue", "Cantonese", "廣東話", "han", "", 3, 12.0, "segmenter",
     "no word boundaries; needs segmenter", "asia", False),
    ("ja", "Japanese", "日本語", "japanese", "", 2, 12.0,
     "segmenter",
     "no word boundaries; needs segmenter (e.g. Sudachi "
     "Apache-2.0) — big, last", "asia", False),
    ("ko", "Korean", "한국어", "hangul", "ko_KR", 2, 2.9, "pack",
     f"{_LO} ko_KR (spellcheck-ko), GPL-3.0; affix file huge "
     "upstream, pack is wordlist-first", "asia", False),
    ("mn", "Mongolian", "Монгол", "cyrillic", "mn_MN", 3, 18.0,
     "blocked", f"{_LO} mn_MN readme restricts redistribution "
     "despite LPPL file — not bundled until clarified",
     "asia", False),
    ("bo", "Tibetan", "བོད་སྐད", "tibetan", "bo", 3, 0.1, "pack",
     f"{_LO} bo (Classical Tibetan syllables), CC0",
     "asia", False),
    ("ug", "Uyghur", "ئۇيغۇرچە", "arabic", "ug_CN", 3, 0.194,
     "pack", "Wiktionary (Uyghur) via kaikki.org, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms", "asia", True),
    ("ii", "Yi", "ꆈꌠ꒿", "yi", "ii_CN", 3, 3.0, "planned", _VERIFY,
     "asia", False),
    ("za", "Zhuang", "Sawcuengh", "latin", "za_CN", 3, 0.009,
     "pack", "Wiktionary (Zhuang) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    # ---- Southeast Asia ----
    ("id", "Indonesian", "Bahasa Indonesia", "latin", "id_ID", 2,
     0.5, "pack", f"{_LO} id (hunspell-id), LGPL-3.0",
     "asia", False),
    ("ms", "Malay", "Bahasa Melayu", "latin", "ms_MY", 2, 2.5,
     "pack",
     "GNU Aspell ms 0.50-0 (MIMOS ms_MY), GFDL-1.2/OpenOffice PDL dual, no invariant sections (Copyright in package); wordlist-only pack", "asia", False),
    ("vi", "Vietnamese", "Tiếng Việt", "latin", "vi_VN", 2, 0.1,
     "pack", f"{_LO} vi, GPL-2.0", "asia", False),
    ("th", "Thai", "ไทย", "thai", "th_TH", 2, 1.3, "pack",
     f"{_LO} th_TH (LEXiTRON/libthai), LGPL; no word spaces — "
     "warning-only token check", "asia", False),
    ("lo", "Lao", "ລາວ", "lao", "lo_LA", 3, 0.7, "pack",
     f"{_LO} lo_LA, LGPL", "asia", False),
    ("km", "Khmer", "ខ្មែរ", "khmer", "km_KH", 2, 3.0, "pack",
     "Wiktionary (Khmer) via kaikki.org, CC BY-SA 4.0; wordlist-only, no word spaces", "asia", False),
    ("my", "Burmese", "မြန်မာ", "myanmar", "my_MM", 2, 3.0,
     "pack", "Wiktionary (Burmese) via kaikki.org, CC BY-SA 4.0; wordlist-only, no word spaces", "asia", False),
    ("tl", "Tagalog", "Tagalog", "latin", "tl_PH", 3, 2.5,
     "pack",
     "Debian aspell-tl 0.4-0 (tl-wordlist), GPL-2+ (Copyright in package); wordlist-only pack", "asia", False),
    ("fil", "Filipino", "Filipino", "latin", "fil_PH", 3, 2.5,
     "planned", _VERIFY, "asia", False),
    ("jv", "Javanese", "Basa Jawa", "latin", "jv_ID", 3, 2.5,
     "pack", "Wiktionary (Javanese) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("su", "Sundanese", "Basa Sunda", "latin", "su_ID", 3, 2.5,
     "pack", "Wiktionary (Sundanese) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("ceb", "Cebuano", "Cebuano", "latin", "ceb_PH", 3, 2.5,
     "pack", "Wiktionary (Cebuano) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("ilo", "Ilocano", "Ilokano", "latin", "ilo_PH", 3, 2.5,
     "pack", "Wiktionary (Ilocano) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("hil", "Hiligaynon", "Hiligaynon", "latin", "hil_PH", 3, 2.5,
     "pack", "Wiktionary (Hiligaynon) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("min", "Minangkabau", "Baso Minangkabau", "latin", "min_ID",
     3, 0.001, "pack", "Wiktionary (Minangkabau) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "asia", False),
    ("ban", "Balinese", "Basa Bali", "latin", "ban_ID", 3, 2.0,
     "pack", "Wiktionary (Balinese) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("ace", "Acehnese", "Bahsa Acèh", "latin", "ace_ID", 3, 2.0,
     "pack", "Wiktionary (Acehnese) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("tet", "Tetum", "Tetun", "latin", "tet_TL", 3, 2.0, "pack", "Wiktionary (Tetum) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("shn", "Shan", "ၽႃႇသႃႇတႆး", "myanmar", "shn_MM", 3, 0.014,
     "pack", "Wiktionary (Shan) via kaikki.org, CC BY-SA 4.0; wordlist-only, no word spaces", "asia", False),
    ("ksw", "S'gaw Karen", "ကညီ", "myanmar", "ksw_MM", 3, 2.0,
     "planned", _VERIFY, "asia", False),
    # ---- Central Asia ----
    ("kk", "Kazakh", "Қазақша", "cyrillic", "kk_KZ", 3, 4.0,
     "pack",
     "Debian hunspell-kk 1.1.2, GPL-2+/LGPL-2.1+/MPL-1.1+ tri-licence (copyright in package)",
     "asia", False),
    ("uz", "Uzbek", "O'zbek", "cyrillic", "uz_UZ", 3, 3.0, "pack",
     "Debian uzbek-wordlist 0.6, GPL-2+ (Copyright in package); Cyrillic-script wordlist, Latin-script Uzbek planned; wordlist-only pack", "asia", False),
    ("ky", "Kyrgyz", "Кыргызча", "cyrillic", "ky_KG", 3, 3.5,
     "pack", "Wiktionary (Kyrgyz) via kaikki.org, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms; Aspell cwl decode unverified, not used", "asia", False),
    ("tg", "Tajik", "Тоҷикӣ", "cyrillic", "tg_TJ", 3, 3.5,
     "pack", "Wiktionary (Tajik) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("tk", "Turkmen", "Türkmençe", "latin", "tk_TM", 3, 3.0,
     "pack",
     "wooorm dictionary-tk 3.0.0, Apache-2.0 (license file in package)",
     "asia", False),
    ("az", "Azerbaijani", "Azərbaycan", "latin", "az_AZ", 3, 3.5,
     "pack",
     "GNU Aspell az 0.02-0, GPL-2+ (Copyright in package); wordlist-only pack",
     "asia", False),
    ("tt", "Tatar", "Татарча", "cyrillic", "tt_RU", 3, 3.5,
     "pack", "Wiktionary (Tatar) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("ba", "Bashkir", "Башҡорт", "cyrillic", "ba_RU", 3, 0.059,
     "pack", "Wiktionary (Bashkir) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("cv", "Chuvash", "Чӑвашла", "cyrillic", "cv_RU", 3, 3.0,
     "pack", "Wiktionary (Chuvash) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("sah", "Sakha", "Саха тыла", "cyrillic", "sah_RU", 3, 3.0,
     "pack", "Wiktionary (Yakut) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("tyv", "Tuvan", "Тыва дыл", "cyrillic", "tyv_RU", 3, 0.014,
     "pack", "Wiktionary (Tuvan) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    # ---- West Asia ----
    ("fa", "Persian", "فارسی", "arabic", "fa_IR", 2, 2.6, "pack",
     f"{_LO} fa_IR (Lilak), Apache-2.0", "asia", True),
    ("prs", "Dari", "دری", "arabic", "prs_AF", 3, 2.5, "planned",
     _VERIFY, "asia", True),
    ("tr", "Turkish", "Türkçe", "latin", "tr_TR", 2, 6.0, "pack",
     f"{_LO} tr_TR (tdd-ai hunspell-tr), MPL-2.0; upstream "
     "35 MB pruned for pack", "asia", False),
    ("ku", "Kurdish (Kurmanji)", "Kurdî", "latin", "kmr_Latn", 3,
     0.1, "pack", f"{_LO} kmr_Latn, GPL-3.0/LGPL-2.1/MPL-1.1",
     "asia", False),
    ("ckb", "Kurdish (Sorani)", "کوردی", "arabic", "ckb_IQ", 3, 3.0,
     "pack",
     "LibreOffice dictionaries ckb, CC-BY-SA-4.0 (LICENSES-en.txt in package, Sina Ahmadi)",
     "asia", True),
    ("he", "Hebrew", "עברית", "hebrew", "he_IL", 3, 7.9, "blocked",
     f"{_LO} he_IL (Hspell), AGPL-3.0+ — not bundled in a "
     "commercial app until licence path decided", "asia", True),
    ("hy", "Armenian", "Հայերեն", "armenian", "hy_AM", 3, 3.5,
     "pack",
     "wooorm dictionary-hy 2.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 tri-licence (license file in package)",
     "asia", False),
    ("hyw", "Western Armenian", "Արեւմտահայերէն", "armenian",
     "hyw_AM", 3, 3.5, "pack",
     "wooorm dictionary-hyw 2.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 tri-licence (license file in package)", "asia", False),
    ("ka", "Georgian", "ქართული", "georgian", "ka_GE", 3, 3.5,
     "pack",
     "wooorm dictionary-ka 2.0.0, MIT (license file in package)",
     "asia", False),
    ("syr", "Syriac", "ܣܘܪܝܝܐ", "syriac", "syr_SY", 3, 2.5,
     "planned", _VERIFY, "asia", True),
    # ---- Europe ----
    ("es", "Spanish", "Español", "latin", "es_ES", 2, 4.0, "pack",
     f"{_LO} es, licence in pack dir", "europe", False),
    ("fr", "French", "Français", "latin", "fr_FR", 2, 4.5, "pack",
     f"{_LO} fr_FR, MPL-2.0 (Grammalecte/Dicollecte)",
     "europe", False),
    ("de", "German", "Deutsch", "latin", "de_DE", 2, 8.0, "pack",
     f"{_LO} de, GPL-2.0/GPL-3.0 (igerman98)", "europe", False),
    ("pt", "Portuguese", "Português", "latin", "pt_BR", 2, 4.0,
     "pack", f"{_LO} pt_BR, LGPL-3.0", "europe", False),
    ("it", "Italian", "Italiano", "latin", "it_IT", 2, 3.5, "pack",
     f"{_LO} it_IT, GPL-3.0", "europe", False),
    ("nl", "Dutch", "Nederlands", "latin", "nl_NL", 3, 4.0, "pack",
     f"{_LO} nl_NL, BSD/GPL/LGPL (OpenTaal)", "europe", False),
    ("pl", "Polish", "Polski", "latin", "pl_PL", 3, 6.0, "pack",
     f"{_LO} pl_PL, GPL/LGPL/MPL tri-licence", "europe", False),
    ("cs", "Czech", "Čeština", "latin", "cs_CZ", 3, 4.5, "pack",
     f"{_LO} cs_CZ, GPL-2.0", "europe", False),
    ("uk", "Ukrainian", "Українська", "cyrillic", "uk_UA", 3, 5.0,
     "pack", f"{_LO} uk_UA, GPL-3.0", "europe", False),
    ("ru", "Russian", "Русский", "cyrillic", "ru_RU", 2, 5.0,
     "pack", f"{_LO} ru_RU, LGPL-3.0", "europe", False),
    ("bg", "Bulgarian", "Български", "cyrillic", "bg_BG", 3, 4.5,
     "pack", f"{_LO} bg_BG, GPL-2.0+", "europe", False),
    ("hr", "Croatian", "Hrvatski", "latin", "hr_HR", 3, 4.5,
     "pack", f"{_LO} hr_HR, LGPL-2.1+", "europe", False),
    ("sr", "Serbian", "Српски", "cyrillic", "sr_RS", 3, 4.5, "pack",
     f"{_LO} sr, GPL-2.0+/LGPL-2.1+/MPL-1.1/CC-BY-SA-3.0",
     "europe", False),
    ("bs", "Bosnian", "Bosanski", "latin", "bs_BA", 3, 4.0, "pack",
     f"{_LO} bs_BA, licence in pack dir", "europe", False),
    ("mk", "Macedonian", "Македонски", "cyrillic", "mk_MK", 3, 4.0,
     "pack",
     "wooorm dictionary-mk 2.0.0, GPL-3.0 (license file in package)",
     "europe", False),
    ("sl", "Slovenian", "Slovenščina", "latin", "sl_SI", 3, 4.0,
     "pack", f"{_LO} sl_SI, GPL/LGPL", "europe", False),
    ("sk", "Slovak", "Slovenčina", "latin", "sk_SK", 3, 4.5,
     "pack", f"{_LO} sk_SK, GPL-2.0/LGPL-2.1/MPL-1.1",
     "europe", False),
    ("da", "Danish", "Dansk", "latin", "da_DK", 3, 4.0, "pack",
     f"{_LO} da_DK, GPL-2.0/LGPL-2.1/MPL-1.1", "europe", False),
    ("fi", "Finnish", "Suomi", "latin", "fi_FI", 3, 6.0, "pack",
     "GNU Aspell fi 0.7-0, GPL-2+ (Copyright+COPYING in package); wordlist-only, pruned", "europe", False),
    ("no", "Norwegian", "Norsk", "latin", "nb_NO", 3, 4.0, "pack",
     f"{_LO} no, GPL-2.0", "europe", False),
    ("sv", "Swedish", "Svenska", "latin", "sv_SE", 3, 3.5, "pack",
     f"{_LO} sv_SE, LGPL-3.0", "europe", False),
    ("is", "Icelandic", "Íslenska", "latin", "is_IS", 3, 5.0,
     "pack", f"{_LO} is, licence in pack dir", "europe", False),
    ("ga", "Irish", "Gaeilge", "latin", "ga_IE", 3, 3.5, "pack",
     "wooorm dictionary-ga 3.0.0 (hunspell-gaeilge), GPL-2.0 (license file in package)", "europe", False),
    ("cy", "Welsh", "Cymraeg", "latin", "cy_GB", 3, 3.5, "pack",
     "wooorm dictionary-cy 2.0.0, LGPL-3.0 (license file in package)", "europe", False),
    ("gd", "Scottish Gaelic", "Gàidhlig", "latin", "gd_GB", 3,
     3.0, "pack", f"{_LO} gd_GB, licence in pack dir",
     "europe", False),
    ("br", "Breton", "Brezhoneg", "latin", "br_FR", 3, 3.5, "pack",
     f"{_LO} br_FR, LGPL-2.1+", "europe", False),
    ("eu", "Basque", "Euskara", "latin", "eu_ES", 3, 4.0, "pack", "Wiktionary (Basque) via kaikki.org, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms; wooorm package licence unverified, not used", "europe", False),
    ("ca", "Catalan", "Català", "latin", "ca_ES", 3, 4.0, "pack",
     f"{_LO} ca, GPL-2.0/LGPL-2.1", "europe", False),
    ("gl", "Galician", "Galego", "latin", "gl_ES", 3, 3.5, "pack",
     f"{_LO} gl, licence in pack dir", "europe", False),
    ("oc", "Occitan", "Occitan", "latin", "oc_FR", 3, 3.5, "pack",
     f"{_LO} oc_FR, licence in pack dir", "europe", False),
    ("ast", "Asturian", "Asturianu", "latin", "ast_ES", 3, 0.175,
     "pack", "Wiktionary (Asturian) via kaikki.org, CC BY-SA 4.0; wordlist-only, pruned to 70,000 shortest forms", "europe", False),
    ("an", "Aragonese", "Aragonés", "latin", "an_ES", 3, 3.0,
     "pack", f"{_LO} an_ES, licence in pack dir", "europe", False),
    ("lb", "Luxembourgish", "Lëtzebuergesch", "latin", "lb_LU", 3,
     3.0, "pack",
     "wooorm dictionary-lb 4.0.0, EUPL-1.1 (license file in package)",
     "europe", False),
    ("mt", "Maltese", "Malti", "latin", "mt_MT", 3, 3.0, "pack",
     "GNU Aspell mt 0.50-0, LGPL (Copyright+COPYING in package); wordlist-only, pruned", "europe", False),
    ("sq", "Albanian", "Shqip", "latin", "sq_AL", 3, 3.5, "pack",
     f"{_LO} sq_AL, licence in pack dir", "europe", False),
    ("el", "Greek", "Ελληνικά", "greek", "el_GR", 3, 4.5, "pack",
     f"{_LO} el_GR, GPL-2.0/LGPL-2.1/MPL-1.1", "europe", False),
    ("lv", "Latvian", "Latviešu", "latin", "lv_LV", 3, 4.0, "pack",
     f"{_LO} lv_LV, LGPL-2.1", "europe", False),
    ("lt", "Lithuanian", "Lietuvių", "latin", "lt_LT", 3, 4.5,
     "pack", f"{_LO} lt_LT, BSD", "europe", False),
    ("et", "Estonian", "Eesti", "latin", "et_EE", 3, 4.0, "pack",
     f"{_LO} et_EE, LGPL-2.1+", "europe", False),
    ("hu", "Hungarian", "Magyar", "latin", "hu_HU", 3, 7.0, "pack",
     f"{_LO} hu_HU, GPL-2.0/LGPL-2.1/MPL-1.1", "europe", False),
    ("ro", "Romanian", "Română", "latin", "ro_RO", 3, 4.0, "pack",
     f"{_LO} ro, GPL-2.0/LGPL-2.1/MPL-1.1", "europe", False),
    ("be", "Belarusian", "Беларуская", "cyrillic", "be_BY", 3, 4.5,
     "pack", f"{_LO} be_BY, CC-BY-SA-4.0/LGPL-3.0", "europe",
     False),
    ("yi", "Yiddish", "ייִדיש", "hebrew", "yi_IL", 3, 3.0, "pack",
     "GNU Aspell yi 0.01.1-1, GPL-2+ (Copyright+COPYING in package); wordlist-only, pruned", "europe", True),
    ("fo", "Faroese", "Føroyskt", "latin", "fo_FO", 3, 3.0,
     "pack",
     "wooorm dictionary-fo 3.0.0, GPL-2.0/LGPL-2.1/MPL-1.1 (license file in package)",
     "europe", False),
    ("rm", "Romansh", "Rumantsch", "latin", "rm_CH", 3, 0.012,
     "pack", "Wiktionary (Romansh) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("co", "Corsican", "Corsu", "latin", "co_FR", 3, 3.0, "pack", "Wiktionary (Corsican) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("fy", "Western Frisian", "Frysk", "latin", "fy_NL", 3, 3.0,
     "pack",
     "wooorm dictionary-fy 2.0.0, GPL-3.0 (license file in package); upstream .aff 7 MB, pack wordlist-only",
     "europe", False),
    ("li", "Limburgish", "Lèmburgs", "latin", "li_NL", 3, 3.0,
     "pack", "Wiktionary (Limburgish) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("sc", "Sardinian", "Sardu", "latin", "sc_IT", 3, 3.0,
     "pack", "Wiktionary (Sardinian) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("lij", "Ligurian", "Lìgure", "latin", "lij_IT", 3, 3.0,
     "pack", f"{_LO} lij_IT, licence in pack dir", "europe",
     False),
    ("fur", "Friulian", "Furlan", "latin", "fur_IT", 3, 3.0,
     "pack",
     "wooorm dictionary-fur 2.0.0, GPL-2.0 (license file in package)",
     "europe", False),
    ("vec", "Venetian", "Vèneto", "latin", "vec_IT", 3, 0.016,
     "pack", "Wiktionary (Venetian) title list via vec.wiktionary.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("nap", "Neapolitan", "Napulitano", "latin", "nap_IT", 3, 3.0,
     "pack", "Wiktionary (Neapolitan) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("scn", "Sicilian", "Sicilianu", "latin", "scn_IT", 3, 3.0,
     "pack", "Wiktionary (Sicilian) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("se", "Northern Sami", "Davvisámegiella", "latin", "se_NO",
     3, 0.014, "pack", "Wiktionary (Northern Sami) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("krl", "Karelian", "Karjalan", "latin", "krl_RU", 3, 0.046,
     "pack", "Wiktionary (Karelian) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("udm", "Udmurt", "Удмурт", "cyrillic", "udm_RU", 3, 0.056,
     "pack", "Wiktionary (Udmurt) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("mhr", "Meadow Mari", "Олык марий", "cyrillic", "mhr_RU", 3,
     3.0, "planned", _VERIFY, "europe", False),
    ("myv", "Erzya", "Эрзянь", "cyrillic", "myv_RU", 3, 0.01,
     "pack", "Wiktionary (Erzya) via kaikki.org, CC BY-SA 4.0; wordlist-only", "europe", False),
    ("os", "Ossetian", "Ирон", "cyrillic", "os_RU", 3, 0.005,
     "pack", "Wiktionary (Ossetian) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "europe", False),
    ("ce", "Chechen", "Нохчийн", "cyrillic", "ce_RU", 3, 0.019,
     "pack", "Wiktionary (Chechen) via kaikki.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    ("av", "Avar", "Авар", "cyrillic", "av_RU", 3, 0.006, "pack", "Wiktionary (Avar) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "asia", False),
    ("lez", "Lezgian", "Лезги", "cyrillic", "lez_RU", 3, 3.0,
     "planned", _VERIFY, "asia", False),
    ("kbd", "Kabardian", "Адыгэбзэ", "cyrillic", "kbd_RU", 3, 0.102,
     "pack", "Wiktionary (Kabardian) title list via kbd.wiktionary.org, CC BY-SA 4.0; wordlist-only", "asia", False),
    # ---- Africa ----
    ("sw", "Swahili", "Kiswahili", "latin", "sw_TZ", 3, 2.5, "pack",
     f"{_LO} sw_TZ, licence in pack dir", "africa", False),
    ("am", "Amharic", "አማርኛ", "ethiopic", "am_ET", 3, 3.0,
     "pack",
     "GNU Aspell am 0.03-1 (Ge'ez Frontier Foundation), public domain (Copyright in package); wordlist-only pack",
     "africa", False),
    ("ha", "Hausa", "Hausa", "latin", "ha_NG", 3, 2.5, "pack",
     "Wiktionary (Hausa) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "africa", False),
    ("yo", "Yoruba", "Yorùbá", "latin", "yo_NG", 3, 2.5, "pack",
     "Wiktionary (Yoruba) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("ig", "Igbo", "Igbo", "latin", "ig_NG", 3, 2.5, "pack",
     "Wiktionary (Igbo lemmas en.wiktionary + ig.wiktionary titles) CC BY-SA 4.0; wordlist-only", "africa", False),
    ("zu", "Zulu", "isiZulu", "latin", "zu_ZA", 3, 3.0, "pack",
     "Wiktionary (Zulu) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("xh", "Xhosa", "isiXhosa", "latin", "xh_ZA", 3, 3.0, "pack",
     "Wiktionary (Xhosa) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("af", "Afrikaans", "Afrikaans", "latin", "af_ZA", 3, 3.0,
     "pack", f"{_LO} af_ZA, LGPL-2.1+", "africa", False),
    ("st", "Southern Sotho", "Sesotho", "latin", "st_ZA", 3, 2.5,
     "pack", "Wiktionary (Sotho) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "africa", False),
    ("nso", "Northern Sotho", "Sepedi", "latin", "nso_ZA", 3, 2.5,
     "planned", _VERIFY, "africa", False),
    ("tn", "Tswana", "Setswana", "latin", "tn_ZA", 3, 0.001,
     "pack", "Wiktionary (Tswana) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("ts", "Tsonga", "Xitsonga", "latin", "ts_ZA", 3, 0.001,
     "pack", "Wiktionary (Tsonga) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("ve", "Venda", "Tshivenḓa", "latin", "ve_ZA", 3, 0.001,
     "pack", "Wiktionary (Venda) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("nr", "Southern Ndebele", "isiNdebele", "latin", "nr_ZA", 3,
     0.002, "pack", "Wiktionary (Southern Ndebele) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("ss", "Swazi", "siSwati", "latin", "ss_ZA", 3, 2.5, "pack",
     "Wiktionary (Swazi) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("sn", "Shona", "chiShona", "latin", "sn_ZW", 3, 2.5, "pack",
     "Wiktionary (Shona) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "africa", False),
    ("rw", "Kinyarwanda", "Ikinyarwanda", "latin", "rw_RW", 3, 0.001,
     "pack", "Wiktionary (Kinyarwanda) title list via rw.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter (wooorm dictionary-rw affix-generated/too heavy, not used)", "africa", False),
    ("lg", "Luganda", "Luganda", "latin", "lg_UG", 3, 0.001,
     "pack", "Wiktionary (Luganda) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("om", "Oromo", "Afaan Oromoo", "latin", "om_ET", 3, 0.005,
     "pack", "Wiktionary (Oromo) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "africa", False),
    ("ti", "Tigrinya", "ትግርኛ", "ethiopic", "ti_ER", 3, 0.012,
     "pack", "Wiktionary (Tigrinya) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("so", "Somali", "Soomaali", "latin", "so_SO", 3, 2.5,
     "pack", "Wiktionary (Somali) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("mg", "Malagasy", "Malagasy", "latin", "mg_MG", 3, 2.5,
     "pack", "Wiktionary (Malagasy) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("ny", "Chichewa", "Chichewa", "latin", "ny_MW", 3, 2.5,
     "pack", "Wiktionary (Chichewa) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("wo", "Wolof", "Wolof", "latin", "wo_SN", 3, 2.5, "pack", "Wiktionary (Wolof) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "africa", False),
    ("ff", "Fulfulde", "Fulfulde", "latin", "ff_SN", 3, 2.5,
     "planned", _VERIFY, "africa", False),
    ("bm", "Bambara", "Bamanankan", "latin", "bm_ML", 3, 0.002,
     "pack", "Wiktionary (Bambara) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("ee", "Ewe", "Eʋegbe", "latin", "ee_GH", 3, 2.5, "pack", "Wiktionary (Ewe) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("ak", "Akan", "Akan", "latin", "ak_GH", 3, 2.5, "pack", "Wiktionary (Akan) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("ln", "Lingala", "Lingála", "latin", "ln_CD", 3, 2.5,
     "pack", "Wiktionary (Lingala) via kaikki.org, CC BY-SA 4.0; wordlist-only", "africa", False),
    ("kg", "Kongo", "Kikongo", "latin", "kg_CD", 3, 0.001, "pack",
     "Wiktionary (Kongo) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("kr", "Kanuri", "Kanuri", "latin", "kr_NG", 3, 2.5, "planned",
     _VERIFY, "africa", False),
    ("sid", "Sidamo", "Sidaamu Afoo", "latin", "sid_ET", 3, 0.001,
     "pack", "Wiktionary (Sidamo) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("wal", "Wolaytta", "Wolayttatto", "latin", "wal_ET", 3, 0.002,
     "pack", "Wiktionary (Wolaytta) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("gez", "Ge'ez", "ግዕዝ", "ethiopic", "gez_ET", 3, 0.002, "pack",
     "Wiktionary (Ge'ez) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("kab", "Kabyle", "Taqbaylit", "latin", "kab_DZ", 3, 0.001,
     "pack", "Wiktionary (Kabyle) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    ("zgh", "Moroccan Tamazight", "ⵜⴰⵎⴰⵣⵉⵖⵜ", "tifinagh",
     "zgh_MA", 3, 0.004, "pack", "Wiktionary (Moroccan Tamazight) Tifinagh title list via zgh.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "africa", False),
    # ---- Americas ----
    ("ht", "Haitian Creole", "Kreyòl ayisyen", "latin", "ht_HT",
     3, 0.006, "pack", "Wiktionary (Haitian Creole) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("qu", "Quechua", "Runasimi", "latin", "qu_PE", 3, 2.5,
     "pack", "Wiktionary (Quechua) via kaikki.org, CC BY-SA 4.0; wordlist-only, pruned", "americas", False),
    ("gn", "Guarani", "Avañe'ẽ", "latin", "gug_PY", 3, 0.006,
     "pack", "Wiktionary (Guarani) title list via gn.wiktionary.org, CC BY-SA 4.0; wordlist-only (LibreOffice gug licence unverified, not used)",
     "americas", False),
    ("ay", "Aymara", "Aymar aru", "latin", "ay_BO", 3, 0.001,
     "pack", "Wiktionary (Aymara) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("nah", "Nahuatl", "Nāhuatl", "latin", "nah_MX", 3, 0.034,
     "pack", "Wiktionary (Nahuatl) title list via nah.wiktionary.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("yua", "Yucatec Maya", "Maaya t'aan", "latin", "yua_MX", 3,
     0.002, "pack", "Wiktionary (Yucatec Maya) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("arn", "Mapudungun", "Mapudungun", "latin", "arn_CL", 3, 0.01,
     "pack", "Wiktionary (Mapudungun) via kaikki.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("chr", "Cherokee", "ᏣᎳᎩ", "cherokee", "chr_US", 3, 0.007,
     "pack", "Wiktionary (Cherokee) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "americas", False),
    ("iu", "Inuktitut", "ᐃᓄᒃᑎᑐᑦ", "canadian", "iu_CA", 3, 0.001,
     "pack", "Wiktionary (Inuktitut) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("ike", "Eastern Canadian Inuktitut", "ᐃᓄᒃᑎᑐᑦ", "canadian",
     "ike_CA", 3, 2.5, "planned", _VERIFY, "americas", False),
    ("ik", "Inupiaq", "Iñupiaq", "latin", "ik_US", 3, 0.004,
     "pack", "Wiktionary (Inupiaq) via kaikki.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("oj", "Ojibwe", "Anishinaabemowin", "latin", "oj_CA", 3, 0.021,
     "pack", "Wiktionary (Ojibwe) via kaikki.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("cr", "Cree", "ᓀᐦᐃᔭᐍᐏᐣ", "canadian", "cr_CA", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    ("nv", "Navajo", "Diné bizaad", "latin", "nv_US", 3, 0.097,
     "pack", "Wiktionary (Navajo) via kaikki.org, CC BY-SA 4.0; wordlist-only", "americas", False),
    ("dak", "Dakota", "Dakȟótiyapi", "latin", "dak_US", 3, 0.003,
     "pack", "Wiktionary (Dakota) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("lkt", "Lakota", "Lakȟótiyapi", "latin", "lkt_US", 3, 0.003,
     "pack", "Wiktionary (Lakota) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("hop", "Hopi", "Hopìlavayi", "latin", "hop_US", 3, 0.001,
     "pack", "Wiktionary (Hopi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("mic", "Mi'kmaq", "Mi'kmawi'simk", "latin", "mic_CA", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    ("atj", "Atikamekw", "Atikamekw", "latin", "atj_CA", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    ("inn", "Innu-aimun", "Innu-aimun", "latin", "inn_CA", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    ("pap", "Papiamento", "Papiamentu", "latin", "pap_AW", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    ("jam", "Jamaican Patois", "Jumiekan Patwa", "latin", "jam_JM",
     3, 0.002, "pack", "Wiktionary (Jamaican Creole) POS-category lemma lists via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "americas", False),
    ("grn", "Guarani (Paraguay)", "Avañe'ẽ", "latin", "gn_PY", 3,
     2.5, "planned", "see gn pack", "americas", False),
    ("moh", "Mohawk", "Kanien'kéha", "latin", "moh_CA", 3, 0.005,
     "pack", "Wiktionary (Mohawk) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "americas", False),
    ("cho", "Choctaw", "Chahta", "latin", "cho_US", 3, 0.005,
     "pack", "Wiktionary (Choctaw) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin", "americas", False),
    ("mus", "Muscogee", "Mvskoke", "latin", "mus_US", 3, 2.5,
     "planned", _VERIFY, "americas", False),
    # ---- Oceania ----
    ("mi", "Maori", "Te reo Māori", "latin", "mi_NZ", 3, 2.5,
     "pack",
     "GNU Aspell mi 0.50-0 (OpenOffice.org Maori), LGPL-2.1+ (Copyright in package); wordlist-only pack",
     "oceania", False),
    ("sm", "Samoan", "Gagana Sāmoa", "latin", "sm_WS", 3, 0.002,
     "pack", "Wiktionary (Samoan) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("to", "Tongan", "Lea faka-Tonga", "latin", "to_TO", 3, 0.001,
     "pack", "Wiktionary (Tongan) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("fj", "Fijian", "Vosa Vakaviti", "latin", "fj_FJ", 3, 0.002,
     "pack", "Wiktionary (Fijian) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("ty", "Tahitian", "Reo Tahiti", "latin", "ty_PF", 3, 2.5,
     "planned", _VERIFY, "oceania", False),
    ("haw", "Hawaiian", "ʻŌlelo Hawaiʻi", "latin", "haw_US", 3,
     0.008, "pack", "Wiktionary (Hawaiian) via kaikki.org, CC BY-SA 4.0; wordlist-only", "oceania", False),
    ("ch", "Chamorro", "Chamoru", "latin", "ch_GU", 3, 0.001,
     "pack", "Wiktionary (Chamorro) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("bi", "Bislama", "Bislama", "latin", "bi_VU", 3, 0.001,
     "pack", "Wiktionary (Bislama) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("tpi", "Tok Pisin", "Tok Pisin", "latin", "tpi_PG", 3, 0.005,
     "pack", "Wiktionary (Tok Pisin) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only", "oceania", False),
    ("hif", "Fiji Hindi", "Fiji Baat", "latin", "hif_FJ", 3, 0.001,
     "pack", "Wiktionary (Fiji Hindi) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("rar", "Cook Islands Maori", "Te reo Māori Kūki 'Āirani",
     "latin", "rar_CK", 3, 2.5, "planned", _VERIFY, "oceania",
     False),
    ("niu", "Niuean", "ko e vagahau Niuē", "latin", "niu_NU", 3,
     0.001, "pack", "Wiktionary (Niuean) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("tvl", "Tuvaluan", "Te Ggana Tuuvalu", "latin", "tvl_TV", 3,
     2.5, "planned", _VERIFY, "oceania", False),
    ("gil", "Gilbertese", "Te taetae ni Kiribati", "latin",
     "gil_KI", 3, 2.5, "planned", _VERIFY, "oceania", False),
    ("mah", "Marshallese", "Kajin M̧ajeļ", "latin", "mah_MH", 3,
     0.006, "pack", "Wiktionary (Marshallese) via kaikki.org, CC BY-SA 4.0; wordlist-only", "oceania", False),
    ("pau", "Palauan", "a tekoi er a Belau", "latin", "pau_PW", 3,
     0.001, "pack", "Wiktionary (Palauan) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("yap", "Yapese", "Thin nu Wa'ab", "latin", "yap_FM", 3, 2.5,
     "planned", _VERIFY, "oceania", False),
    ("kos", "Kosraean", "Kosraean", "latin", "kos_FM", 3, 2.5,
     "planned", _VERIFY, "oceania", False),
    ("pon", "Pohnpeian", "Mahsen en Pohnpei", "latin", "pon_FM", 3,
     0.002, "pack", "Wiktionary (Pohnpeian) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("chk", "Chuukese", "Fosun Chuuk", "latin", "chk_FM", 3, 0.002,
     "pack", "Wiktionary (Chuukese) via kaikki.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("na", "Nauruan", "Dorerin Naoero", "latin", "na_NR", 3, 0.001,
     "pack", "Wiktionary (Nauruan) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("pih", "Norfolk", "Norf'k", "latin", "pih_NF", 3, 2.5,
     "planned", _VERIFY, "oceania", False),
    ("rap", "Rapa Nui", "Vananga rapa nui", "latin", "rap_CL", 3,
     0.001, "pack", "Wiktionary (Rapa Nui) lemma list via en.wiktionary.org, CC BY-SA 4.0; wordlist-only, thin starter", "oceania", False),
    ("ho", "Hiri Motu", "Hiri Motu", "latin", "ho_PG", 3, 2.5,
     "planned", _VERIFY, "oceania", False),
    # ---- Classical / constructed ----
    ("la", "Latin", "Latina", "latin", "la_VA", 3, 4.0, "pack",
     "wooorm dictionary-la 2.0.0, GPL-2.0 (license file in package)",
     "europe", False),
    ("grc", "Ancient Greek", "Ἑλληνική", "greek", "grc_GR", 3, 4.0,
     "pack", "GNU Aspell grc 0.02-0 (Perseus data), GPL-3 (Copyright+COPYING in package); wordlist-only, pruned", "europe", False),
    ("pi", "Pali", "पालि", "devanagari", "pi_IN", 3, 0.034, "pack", "Wiktionary (Pali) via kaikki.org, CC BY-SA 4.0; wordlist-only, Devanagari forms only", "asia", False),
    ("eo", "Esperanto", "Esperanto", "latin", "eo", 3, 3.0, "pack",
     f"{_LO} eo, licence in pack dir", "global", False),
    ("io", "Ido", "Ido", "latin", "io", 3, 0.132, "pack", "Wiktionary (Ido) via kaikki.org, CC BY-SA 4.0; wordlist-only", "global", False),
    ("ia", "Interlingua", "Interlingua", "latin", "ia", 3, 2.5,
     "pack",
     "wooorm dictionary-ia 2.0.0, GPL-3.0 (license file in package)",
     "global", False),
    ("ie", "Interlingue", "Interlingue", "latin", "ie", 3, 2.5,
     "pack",
     "wooorm dictionary-ie 2.0.0, Apache-2.0 (license file in package)",
     "global", False),
    ("ltg", "Latgalian", "Latgalīšu", "latin", "ltg_LV", 3, 2.5,
     "pack",
     "wooorm dictionary-ltg 2.0.0, LGPL-2.1 (license file in package)",
     "europe", False),
    ("nds", "Low German", "Plattdüütsch", "latin", "nds_DE", 3, 2.5,
     "pack",
     "wooorm dictionary-nds 2.0.0, GPL-3.0 (license file in package)",
     "europe", False),
    ("wa", "Walloon", "Walon", "latin", "wa_BE", 3, 2.5, "pack",
     "GNU Aspell wa 0.50-0, GPL (Copyright+COPYING in package); wordlist-only, pruned",
     "europe", False),
    ("gv", "Manx", "Gaelg", "latin", "gv_IM", 3, 2.5, "pack",
     "GNU Aspell gv 0.50-0, GPL-2+ (Copyright+COPYING in package); wordlist-only",
     "europe", False),
    ("csb", "Kashubian", "Kaszëbsczi", "latin", "csb_PL", 3, 2.5,
     "pack",
     "GNU Aspell csb 0.02-0, GPL-2+ (Copyright+COPYING in package); wordlist-only",
     "europe", False),
    ("hsb", "Upper Sorbian", "Hornjoserbsce", "latin", "hsb_DE", 3,
     2.5, "pack",
     "GNU Aspell hsb 0.02-0, GPL-2+ (Copyright+COPYING in package); wordlist-only",
     "europe", False),
]

LANGUAGES: dict[str, Language] = {}
for _code, _eng, _native, _script, _stem, _tier, _size, _status, \
        _source, _region, _rtl in _RAW:
    LANGUAGES[_code] = Language(
        code=_code, name=_native, script=_script, dic_stem=_stem,
        rtl=_rtl, bundled=(_status == "core"), tier=_tier,
        size_mb=_size, source=_source, english=_eng,
        region=_region, status=_status)


# Measured lazy-download sizes (gzip pack on disk, MB).
_PACK_MB = {'ar': 0.23, 'as': 0.23, 'mr': 0.2, 'te': 0.26, 'ta': 0.28, 'kn': 0.02, 'gu': 0.22, 'pa': 0.01, 'ne': 0.15, 'si': 0.28, 'fa': 0.26, 'id': 0.17, 'vi': 0.02, 'th': 0.24, 'lo': 0.13, 'ko': 0.26, 'bo': 0.0, 'ku': 0.02, 'tr': 0.17, 'es': 0.23, 'fr': 0.28, 'de': 0.29, 'pt': 0.34, 'it': 0.26, 'nl': 0.3, 'pl': 0.29, 'cs': 0.24, 'uk': 0.31, 'ru': 0.29, 'bg': 0.27, 'hr': 0.22, 'sr': 0.39, 'bs': 0.11, 'sl': 0.23, 'sk': 0.27, 'da': 0.28, 'no': 0.17, 'sv': 0.3, 'is': 0.26, 'gd': 0.19, 'br': 0.21, 'ca': 0.24, 'gl': 0.39, 'oc': 0.24, 'an': 0.28, 'sq': 0.22, 'el': 0.21, 'lv': 0.32, 'lt': 0.26, 'et': 0.23, 'hu': 0.63, 'ro': 0.23, 'be': 0.7, 'lij': 0.12, 'eo': 0.15, 'sw': 0.23, 'af': 0.27, 'ml': 0.34, 'ms': 0.06, 'tl': 0.06, 'kk': 0.25, 'uz': 0.28, 'hy': 0.35, 'ka': 0.28, 'tk': 0.31, 'az': 0.07, 'mi': 0.08, 'am': 0.05, 'ckb': 0.11, 'dz': 0.0, 'mk': 0.65, 'ga': 0.27, 'cy': 0.28, 'lb': 0.37, 'fo': 0.37, 'fy': 0.21, 'fur': 0.14, 'ia': 0.24, 'la': 0.27, 'ceb': 0.05, 'csb': 0.017, 'dv': 0.007, 'fi': 0.196, 'grc': 0.197, 'gv': 0.077, 'ha': 0.012, 'hsb': 0.134, 'hyw': 0.304, 'ie': 0.091, 'jv': 0.009, 'km': 0.053, 'ks': 0.006, 'ltg': 0.071, 'mt': 0.175, 'my': 0.037, 'nds': 0.042, 'or': 0.008, 'ps': 0.011, 'qu': 0.167, 'sa': 0.216, 'sd': 0.005, 'su': 0.008, 'ur': 0.042, 'wa': 0.174, 'yi': 0.213, 'yo': 0.026, 'zu': 0.088, 'mai': 0.001, 'ig': 0.016, 'xh': 0.048, 'kok': 0.01, 'sat': 0.013, 'ss': 0.015, 'sn': 0.004, 'st': 0.003, 'mag': 0.0, 'mni': 0.002, 'co': 0.01, 'li': 0.018, 'sc': 0.01, 'nap': 0.008, 'scn': 0.024, 'tt': 0.045, 'cv': 0.006, 'sah': 0.018, 'ilo': 0.011, 'hil': 0.01, 'ban': 0.002, 'ace': 0.002, 'tet': 0.002, 'so': 0.008, 'mg': 0.012, 'ny': 0.01, 'wo': 0.002, 'ee': 0.004, 'ak': 0.006, 'ln': 0.006, 'lus': 0.002, 'eu': 0.159, 'ky': 0.19, 'tg': 0.032}
for _c, _mb in _PACK_MB.items():
    if _c in LANGUAGES:
        from dataclasses import replace as _replace
        LANGUAGES[_c] = _replace(LANGUAGES[_c], size_mb=_mb)

# Country -> default packs (local language(s) + English second).
# Multi-language countries list both official majors.
COUNTRY_PACKS: dict[str, list[str]] = {
    "CA": ["en", "fr"], "AU": ["en"], "NZ": ["en", "mi"],
    "BE": ["nl", "fr"], "CH": ["de", "fr"], "ZA": ["af", "en"],
    "PY": ["gn", "es"], "IN": ["hi", "en"], "PK": ["ur", "en"],
    "BD": ["bn", "en"], "FR": ["fr", "en"], "US": ["en"],
    "GB": ["en"], "IE": ["en", "ga"], "SG": ["en"], "NG": ["en"],
    "GH": ["en"], "FJ": ["fj", "en"], "PG": ["tpi", "en"],
    "WS": ["sm", "en"], "TO": ["to", "en"], "LK": ["si", "en"],
    "NP": ["ne", "en"], "BT": ["dz", "en"], "MV": ["dv", "en"],
    "MM": ["my", "en"], "KH": ["km", "en"], "LA": ["lo", "en"],
    "TH": ["th", "en"], "VN": ["vi", "en"], "ID": ["id", "en"],
    "MY": ["ms", "en"], "PH": ["tl", "en"], "BN": ["ms", "en"],
    "TL": ["tet", "pt"], "CN": ["zh", "en"], "TW": ["zh", "en"],
    "HK": ["zh", "en"], "JP": ["ja", "en"], "KR": ["ko", "en"],
    "MN": ["mn", "en"], "KZ": ["kk", "en"], "UZ": ["uz", "en"],
    "KG": ["ky", "en"], "TJ": ["tg", "en"], "TM": ["tk", "en"],
    "AZ": ["az", "en"], "GE": ["ka", "en"], "AM": ["hy", "en"],
    "IR": ["fa", "en"], "AF": ["ps", "en"], "IQ": ["ar", "en"],
    "SY": ["ar", "en"], "LB": ["ar", "en"], "JO": ["ar", "en"],
    "IL": ["he", "en"], "PS": ["ar", "en"], "YE": ["ar", "en"],
    "OM": ["ar", "en"], "QA": ["ar", "en"], "KW": ["ar", "en"],
    "BH": ["ar", "en"], "AE": ["ar", "en"], "SA": ["ar", "en"],
    "EG": ["ar", "en"], "LY": ["ar", "en"], "TN": ["ar", "en"],
    "DZ": ["ar", "fr"], "MA": ["ar", "fr"], "SD": ["ar", "en"],
    "MR": ["ar", "fr"], "SO": ["so", "en"], "ET": ["am", "en"],
    "ER": ["ti", "en"], "KE": ["sw", "en"], "TZ": ["sw", "en"],
    "UG": ["sw", "en"], "RW": ["rw", "en"], "ZW": ["sn", "en"],
    "MZ": ["pt", "en"], "AO": ["pt", "en"], "SN": ["fr", "en"],
    "CI": ["fr", "en"], "CM": ["fr", "en"], "ML": ["fr", "en"],
    "BF": ["fr", "en"], "NE": ["fr", "en"], "TD": ["fr", "ar"],
    "MG": ["mg", "fr"], "MU": ["fr", "en"], "DE": ["de", "en"],
    "AT": ["de", "en"], "ES": ["es", "en"], "MX": ["es", "en"],
    "AR": ["es", "en"], "CO": ["es", "en"], "CL": ["es", "en"],
    "PE": ["es", "en"], "VE": ["es", "en"], "EC": ["es", "en"],
    "BO": ["es", "en"], "UY": ["es", "en"], "CU": ["es", "en"],
    "DO": ["es", "en"], "GT": ["es", "en"], "HN": ["es", "en"],
    "SV": ["es", "en"], "NI": ["es", "en"], "CR": ["es", "en"],
    "PA": ["es", "en"], "HT": ["ht", "fr"], "JM": ["en"],
    "TT": ["en"], "GY": ["en"], "SR": ["nl", "en"], "BZ": ["en"],
    "BR": ["pt", "en"], "PT": ["pt", "en"], "IT": ["it", "en"],
    "NL": ["nl", "en"], "PL": ["pl", "en"], "CZ": ["cs", "en"],
    "SK": ["sk", "en"], "HU": ["hu", "en"], "RO": ["ro", "en"],
    "BG": ["bg", "en"], "GR": ["el", "en"], "HR": ["hr", "en"],
    "RS": ["sr", "en"], "BA": ["bs", "en"], "SI": ["sl", "en"],
    "AL": ["sq", "en"], "MK": ["mk", "en"], "UA": ["uk", "en"],
    "RU": ["ru", "en"], "BY": ["be", "ru"], "LT": ["lt", "en"],
    "LV": ["lv", "en"], "EE": ["et", "en"], "FI": ["fi", "en"],
    "SE": ["sv", "en"], "NO": ["no", "en"], "DK": ["da", "en"],
    "IS": ["is", "en"], "TR": ["tr", "en"], "CY": ["el", "tr"],
    "MT": ["mt", "en"], "LU": ["lb", "fr"], "AD": ["ca", "es"],
    "MC": ["fr", "en"], "LI": ["de", "en"], "ME": ["sr", "en"],
    "XK": ["sq", "sr"], "MD": ["ro", "en"], "KI": ["gil", "en"],
    "FM": ["en"], "MH": ["mah", "en"], "PW": ["pau", "en"],
    "NR": ["na", "en"], "TV": ["tvl", "en"], "CK": ["rar", "en"],
    "NU": ["niu", "en"], "PF": ["ty", "fr"], "VU": ["bi", "en"],
    "SB": ["en"], "GU": ["ch", "en"], "AS": ["sm", "en"],
}
COUNTRY_LANG = {c: p[0] for c, p in COUNTRY_PACKS.items()}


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
    """Default packs for a locale: local language(s) first,
    English second. BD->[bn,en], FR->[fr,en] (no Bengali),
    CA->[en,fr], AU->[en], ta_IN->[ta,en], unknown->[en]."""
    lang, country = parse_locale(locale)
    # A specific regional language locale beats the country
    # default (ta_IN -> Tamil, fr_CA -> French+English).
    if lang in LANGUAGES and lang != "en" and country in (
            "IN", "PK", "NP", "CA", "CH", "BE", "ES", "GB"):
        packs = [lang, "en"] if lang != "fr" or country != "CA" \
            else ["fr", "en"]
        return [c for c in dict.fromkeys(packs) if c in LANGUAGES]
    if country in COUNTRY_PACKS:
        return [c for c in COUNTRY_PACKS[country]
                if c in LANGUAGES]
    first = lang if lang in LANGUAGES else ""
    packs = [c for c in dict.fromkeys((first, "en"))
             if c and c in LANGUAGES]
    return packs or ["en"]


def resolve_packs(locale: str | None = None,
                  user_selected: list[str] | None = None,
                  ) -> list[str]:
    """Manual user choice always wins; else locale default."""
    if user_selected:
        packs = [c for c in user_selected if c in LANGUAGES]
        if packs:
            return packs
    return default_packs(locale)


def detect_locale() -> str:
    """Best-effort OS locale; never raises."""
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
    """Chosen packs + download size (core bn/en/hi already in
    the app; every other pack is a lazy download)."""
    packs = resolve_packs(locale, user_selected)
    return {
        "packs": packs,
        "download_mb": round(sum(
            LANGUAGES[c].size_mb for c in packs
            if not LANGUAGES[c].bundled), 1),
        "total_mb": round(sum(
            LANGUAGES[c].size_mb for c in packs), 1),
        "tiers": {c: LANGUAGES[c].tier for c in packs},
        "status": {c: LANGUAGES[c].status for c in packs},
    }


# ---- Script detection (all major scripts) ----
# (script, [(lo, hi), ...]) — ranges include combining marks.
_SCRIPT_RANGES: tuple[tuple[str, tuple[tuple[int, int], ...]], ...] = (
    ("bengali", ((0x0980, 0x09FF),)),
    ("devanagari", ((0x0900, 0x097F), (0xA8E0, 0xA8FF))),
    ("gurmukhi", ((0x0A00, 0x0A7F),)),
    ("gujarati", ((0x0A80, 0x0AFF),)),
    ("odia", ((0x0B00, 0x0B7F),)),
    ("tamil", ((0x0B80, 0x0BFF),)),
    ("telugu", ((0x0C00, 0x0C7F),)),
    ("kannada", ((0x0C80, 0x0CFF),)),
    ("malayalam", ((0x0D00, 0x0D7F),)),
    ("sinhala", ((0x0D80, 0x0DFF),)),
    ("thai", ((0x0E00, 0x0E7F),)),
    ("lao", ((0x0E80, 0x0EFF),)),
    ("tibetan", ((0x0F00, 0x0FFF),)),
    ("myanmar", ((0x1000, 0x109F), (0xA9E0, 0xA9FF),
                 (0xAA60, 0xAA7F))),
    ("georgian", ((0x10A0, 0x10FF), (0x2D00, 0x2D2F),
                  (0x1C90, 0x1CBF))),
    ("hangul", ((0xAC00, 0xD7AF), (0x1100, 0x11FF),
                (0x3130, 0x318F))),
    ("ethiopic", ((0x1200, 0x137F), (0x1380, 0x139F),
                  (0x2D80, 0x2DDF))),
    ("cherokee", ((0x13A0, 0x13FF), (0xAB70, 0xABBF))),
    ("canadian", ((0x1400, 0x167F), (0x18B0, 0x18FF))),
    ("khmer", ((0x1780, 0x17FF),)),
    ("mongolian", ((0x1800, 0x18AF),)),
    ("limbu", ((0x1900, 0x194F),)),
    ("olchiki", ((0x1C50, 0x1C7F),)),
    ("meetei", ((0xABC0, 0xABFF), (0xAAE0, 0xAAFF))),
    ("yi", ((0xA000, 0xA48F),)),
    ("thaana", ((0x0780, 0x07BF),)),
    ("syriac", ((0x0700, 0x074F),)),
    ("tifinagh", ((0x2D30, 0x2D7F),)),
    ("hebrew", ((0x0590, 0x05FF), (0xFB1D, 0xFB4F))),
    ("arabic", ((0x0600, 0x06FF), (0x0750, 0x077F),
                (0x08A0, 0x08FF), (0xFB50, 0xFDFF),
                (0xFE70, 0xFEFF))),
    ("armenian", ((0x0530, 0x058F), (0xFB13, 0xFB17))),
    ("greek", ((0x0370, 0x03FF), (0x1F00, 0x1FFF))),
    ("cyrillic", ((0x0400, 0x04FF), (0x0500, 0x052F),
                  (0x2DE0, 0x2DFF), (0xA640, 0xA69F),
                  (0x1C80, 0x1C8F))),
    ("japanese", ((0x3040, 0x30FF), (0x31F0, 0x31FF))),
    ("han", ((0x4E00, 0x9FFF), (0x3400, 0x4DBF),
             (0xF900, 0xFAFF))),
)

# Default language per script when the user has not selected one.
# Ambiguous scripts (latin/devanagari/arabic/cyrillic/bengali)
# default to the core/regional major; a user-selected pack for
# the same script takes over in the checker. Unknown scripts
# are NEVER flagged.
SCRIPT_DEFAULT_LANG = {
    "bengali": "bn", "devanagari": "hi", "arabic": "ur",
    "latin": "en", "gurmukhi": "pa", "gujarati": "gu",
    "odia": "or", "tamil": "ta", "telugu": "te",
    "kannada": "kn", "malayalam": "ml", "sinhala": "si",
    "thai": "th", "lao": "lo", "tibetan": "bo",
    "myanmar": "my", "georgian": "ka", "hangul": "ko",
    "ethiopic": "am", "cherokee": "chr", "canadian": "iu",
    "khmer": "km", "mongolian": "mn", "limbu": "lif",
    "olchiki": "sat", "meetei": "mni", "yi": "ii",
    "thaana": "dv", "syriac": "syr", "tifinagh": "zgh",
    "hebrew": "he", "armenian": "hy", "greek": "el",
    "cyrillic": "ru", "japanese": "ja", "han": "zh",
}
_SCRIPT_LANG = SCRIPT_DEFAULT_LANG


def script_of(word: str) -> str:
    # Kana anywhere means Japanese, even with kanji first.
    if any(0x3040 <= ord(ch) <= 0x30FF for ch in word):
        return "japanese"
    for ch in word:
        o = ord(ch)
        for name, ranges in _SCRIPT_RANGES:
            for lo, hi in ranges:
                if lo <= o <= hi:
                    return name
        if ch.isalpha() and o < 0x2B0:
            return "latin"
        if 0x1E00 <= o <= 0x1EFF:  # Latin Extended Additional
            return "latin"
    return "latin"


def lang_of(word: str) -> str:
    return SCRIPT_DEFAULT_LANG.get(script_of(word), "en")


def _token_pattern() -> re.Pattern:
    parts = []
    for _name, ranges in _SCRIPT_RANGES:
        cls = "".join(
            f"\\u{lo:04x}-\\u{hi:04x}" if hi > 0xFFFF
            else f"\\u{lo:04x}-\\u{hi:04x}"
            for lo, hi in ranges)
        parts.append(f"[{cls}][{cls}\\u0300-\\u036f\\u200c\\u200d]*")
    # Latin incl. IPA letters used as orthography (Ewe/Akan
    # ɛ ɔ ʋ, schwa), modifier letters (Hawaiian ʻokina
    # U+02BB, Mohawk ʼ U+02BC) and combining tone marks, so a
    # pack word never splits into core-flagged fragments.
    _lat = r"A-Za-z\u00c0-\u02ff\u1e00-\u1eff"
    parts.append(
        f"[{_lat}][{_lat}\u0300-\u036f]*"
        f"(?:['\u2019][{_lat}][{_lat}\u0300-\u036f]*)?")
    return re.compile("|".join(parts))


TOKEN_RE = _token_pattern()


def tokens(text: str) -> list[tuple[str, int, int, str]]:
    """(word, start, end, lang) for every known script."""
    out = []
    for m in TOKEN_RE.finditer(text):
        w, st, en = m.group(), m.start(), m.end()
        # Arabic-script punctuation (۔ ؟ ، ؛) is inside the
        # Arabic block and glues onto words (ہے۔): trim it so
        # pack lookup sees the bare word.
        while w and w[0] in "\u060c\u061b\u061f\u06d4":
            w, st = w[1:], st + 1
        while w and w[-1] in "\u060c\u061b\u061f\u06d4":
            w, en = w[:-1], en - 1
        if w:
            out.append((w, st, en, lang_of(w)))
    return out


def registry_summary() -> dict:
    """Counts by status/region/tier (reports + tests)."""
    from collections import Counter
    return {
        "total": len(LANGUAGES),
        "status": dict(Counter(l.status for l in LANGUAGES.values())),
        "region": dict(Counter(l.region for l in LANGUAGES.values())),
        "tier": dict(Counter(l.tier for l in LANGUAGES.values())),
        "pack_mb_total": round(sum(
            l.size_mb for l in LANGUAGES.values()
            if l.status in ("pack", "core")), 1),
    }
