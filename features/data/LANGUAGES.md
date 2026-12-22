# Language data — findings (2026-12-22)

Bundled today: bn_BD + en_US (LibreOffice Hunspell, GPL, see
README.md in this folder).

## Hindi (hi_IN, Devanagari)
- Source: LibreOffice dictionaries (`hi/hi_IN.dic/.aff`), the
  same collection bn_BD came from; packaged in Fedora/Debian as
  hunspell-hi / libreoffice-dict-hi.
- Licence: GPL-2.0-or-later (Fedora package metadata).
- Verdict: clean to bundle like bn_BD, with licence text +
  attribution. Before bundling: check size, affix complexity
  against our reverse-affix parser, and false-positive rate on
  correct Hindi text (benchmark gate). Not bundled yet.

## Urdu (ur_PK / ur_IN, Arabic/Nastaliq, RTL)
- Source: hunspell-ur 0.64, originally a Mozilla add-on
  dictionary by Kashif Aqeel, word list from CRULP
  (www.crulp.org) + urduweb.org contributors; packaged in
  Oracle/Fedora-family repos with ur_PK and ur_IN .dic/.aff.
- Licence: LGPLv2+ per package metadata. Not part of
  LibreOffice dictionaries (no hunspell-ur there).
- Verdict: probably clean, but the data is old (2010) and the
  licence text inside the package must be read before bundling.
  Also needs RTL underline/card checks in the overlay and
  presentation-form normalisation. Not bundled yet.

## Adding a language (checklist)
1. Registry entry in features/languages.py (script + dic stem).
2. .dic/.aff in features/data/ + licence + attribution here.
3. Correct-text FP probe + typo probe for that language;
   FP must be 0 before enabling flags.
4. Frequency/bigram/extra data if cleanly licensed (ranking).
5. Grammar rules only after spelling is proven.
