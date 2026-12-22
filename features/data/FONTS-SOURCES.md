# Fonts + Bijoy conversion — sources and licences

Added 2026-12-22 (owner request: Bengali + other-language font
choice, SutonnyMJ/Bijoy support for legacy Word/office files).

## Bundled font (only clean-licence fonts ship)

- **Hind Siliguri** Regular + Bold (`fonts/HindSiliguri-*.ttf`,
  ~0.54 MB total) — Copyright (c) 2015 Indian Type Foundry,
  **SIL Open Font License 1.1** (full text:
  `fonts/OFL-HindSiliguri.txt`). OFL allows bundling/redistribution
  with the licence kept alongside; the font is not sold by itself.
  Obtained from the google/fonts repository
  (`ofl/hindsiliguri/`), no signup, $0. SHA-256:
  Regular `45071a7da902a74877f432722f525d00502d61aef71fca4cab3da8a23156c33d`,
  Bold `d135765781d1a4aebc7dd4a2af221427ec8689060121d8a48b19bca3eeb3977e`.
- **SutonnyMJ / Sonar Bangla are NOT bundled** — proprietary legacy
  Bijoy fonts with no open redistribution licence. Lingvox supports
  them only when already installed on the user's PC: the user picks
  Bijoy output and Lingvox converts Unicode -> Bijoy codes at
  insert time. No other third-party font files ship; every other
  font choice names a font installed on the user's PC.

## Bijoy (SutonnyMJ) encoding

`features/bijoy.py` is an original pure-Python implementation. The
Bijoy ANSI glyph positions are a factual legacy encoding; the
mapping was written from published charts and cross-checked
against known converter examples, not copied from any codebase:

- BanglaTools "Unicode to Bijoy Conversion Chart" (221-entry
  mapping chart: vowels, consonants, kars, reph, hasanta,
  conjuncts, digits) — banglatools.com/bijoy-unicode-mapping-chart
- Open-source Bijoy->Unicode mapping tables (glyph-position facts
  and variant glyphs such as ÿ=ক্ষ, ¹=জ্ঞ, Í after halant prefix),
  e.g. github.com/rabiulislam-xyz/bijoy-to-unicode-converter-python
- Worked examples published by Bijoy converter tools
  (আমার=Avgvi, ধর্ম=ag©, প্রকাশ=cÖKvk, কিন্তু=wKš‘, কর্ত্রী=KÎ©x,
  বাংলাদেশ=evsjv‡`k) and the known pair previously recorded in
  `vk_typing/test_typing.py`.

This replaced the PyPI `legacy-font-converter` dependency
(removed from requirements/packaging 2026-12-22).

## Safety contract

Internal text and spell check are always Unicode. Bijoy conversion
runs only when inserting into the target app with Bijoy output
explicitly selected (Unicode is the default), and
`unicode_to_bijoy_safe` verifies the result by round-tripping every
Bengali run back to Unicode; anything unmappable or unverifiable
inserts the original Unicode unchanged. Real SutonnyMJ rendering
in Word on the owner's laptop is still to be proven there.
