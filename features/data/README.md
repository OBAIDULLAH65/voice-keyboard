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
