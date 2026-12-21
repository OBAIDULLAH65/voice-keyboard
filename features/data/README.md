# Spell-check dictionaries (বানান পরীক্ষা)

- `bn_BD.dic` / `bn_BD.aff` — Bengali Hunspell dictionary,
  LibreOffice dictionaries project
  (https://github.com/LibreOffice/dictionaries/tree/master/bn_BD),
  GNU GPL v2 (see `LICENSE-GPL-2.0.txt`). Affix rules copyright
  2018 Jacob Thomas, Bengal Creative Media LTD (per the .aff file).
- `en_US.dic` / `en_US.aff` — English (US) Hunspell dictionary,
  same LibreOffice dictionaries project
  (https://github.com/LibreOffice/dictionaries/tree/master/en),
  derived from SCOWL; distributed there under GNU GPL v2
  (see `LICENSE-GPL-2.0.txt`).

Used offline by `features/bn_check.py`. No network at runtime.
The packaging spec bundles these files (including the license)
into the app; the loader also checks `<exe-dir>/models/` first,
so updated dictionary files can be dropped there without a rebuild.

- `bn_freq.txt` / `en_freq.txt` — top-30,000 word frequency order
  (word only, most common first), adapted from FrequencyWords by
  Hermit Dave (https://github.com/hermitdave/FrequencyWords,
  content/2018 bn_50k/en_50k, derived from the OpenSubtitles 2018
  corpus via OPUS), licensed CC BY-SA 4.0
  (see `LICENSE-CC-BY-SA-4.0.txt`); these adapted lists are shared
  under the same license. Changes: truncated to 30,000, counts
  dropped, script-filtered, Bengali nukta-normalized. Used ONLY
  to rank suggestions — never to mark a word known, because
  subtitle corpora contain common misspellings.
- `bn_extra.txt` — Bolun-curated supplementary teaching list
  (Bangladesh districts/cities, common personal names,
  religious/tech vocabulary, correct common words measured
  missing from bn_BD). Factual names + curated words, 2026-12-21.
- `GRAMMAR-SOURCES.md` — Bengali grammar sources read for the
  ণত্ব/ষত্ব/সন্ধি/প্রমিত বানান rules in `features/bn_check.py`,
  with license status. Rules implemented in own code/wording;
  no book text copied.
