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

- `hi_IN.dic` / `hi_IN.aff` — Hindi Hunspell dictionary,
  LibreOffice dictionaries project
  (https://github.com/LibreOffice/dictionaries/tree/master/hi_IN),
  copyright the janabhaaratii Team, GNU GPL v2 or later
  (see `LICENSE-GPL-2.0.txt`). Bundled 2026-12-22, pruned from 207,694 to 57,129 roots (affix-bearing + frequent + curated) for RAM/storage; lazy-loaded
  on first Devanagari text.
- `hi_freq.txt` — top-20,000 Hindi frequency order, adapted
  from FrequencyWords (hi, OpenSubtitles 2018 via OPUS),
  CC BY-SA 4.0; ranking only, never marks a word known.
- `hi_extra.txt` — Talkvia-curated Hindi teaching list
  (modern/tech vocabulary, names), 2026-12-22.
- `LANGUAGES.md` — per-language source/licence/size/tier
  roadmap, Urdu pack, locale pack rules.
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
- `bn_extra.txt` — Talkvia-curated supplementary teaching list
  (Bangladesh districts/cities, common personal names,
  religious/tech vocabulary, correct common words measured
  missing from bn_BD). Factual names + curated words, 2026-12-21.
- `en_extra.txt` — Talkvia-curated English teaching list: British
  spellings (honour/colour/centre/realise…, Bangladesh follows
  British English but en_US flags them) + common abbreviations.
  Factual standard spellings, curated 2026-12-21.
- `GRAMMAR-SOURCES.md` — Bengali grammar sources read for the
  ণত্ব/ষত্ব/সন্ধি/প্রমিত বানান rules in `features/bn_check.py`,
  with license status. Rules implemented in own code/wording;
  no book text copied.

- `bn_bigrams.txt` / `en_bigrams.txt` — pruned word-pair counts
  derived 2026-12-21 from Bengali/English Wikipedia article
  introductions (https://bn.wikipedia.org, https://en.wikipedia.org),
  licensed CC BY-SA 4.0 (see `LICENSE-CC-BY-SA-4.0.txt`); these
  derived count lists are shared under the same license. Only
  pair counts are bundled, no article text. Used ONLY to
  re-rank suggestions by sentence context (both neighbours),
  never to mark a word known or create flags. A small
  hand-curated collocation list + pronoun-verb agreement in
  `bn_check.py` remains as well.
- `bn_extra.txt` also contains চলিত verb paradigms (all
  tenses/persons for common verbs), generated from standard
  Bengali conjugation patterns and hand-corrected for irregular
  perfect stems (রেখেছি, পেরেছি, এনেছি...), 2026-12-21.
- Round 2 (2026-12-21 night): `bn_extra.txt` gained curated
  country/state, language and common loanword names (standard
  Bengali spellings, factual names; gaps measured on fresh
  Bengali Wikipedia sentences, CC BY-SA 4.0) and `en_extra.txt`
  gained British spellings + demonym/language names measured
  missing from en_US on fresh English Wikipedia sentences
  (CC BY-SA 4.0). No article text is bundled, only the curated
  word lists. Unknown likely-name words are warning-level in
  `bn_check.py`, never hidden or auto-fixed.

- Round 3 (2026-12-21 night): `bn_extra.txt` gained standard
  science/loanword/place vocabulary (সঙ্গীত, বেরেট, পাণ্ডা,
  বেরিয়াম, ক্যাফেইন, লিপিড, ন্যানো, ব্যান্ড, টকশো, র্যাম…)
  and `en_extra.txt` gained foreign name particles
  (de/des/et/der/van/von…) + British/science spellings
  (gelatine, esker, pion, muon), gaps measured on fresh
  Bengali/English Wikipedia sentences disjoint from round 2
  (CC BY-SA 4.0). No article text is bundled, only the
  curated word lists.

- Round 4 (2026-12-21 night): English ESL/grammar + Bengali
  grammar gold probe (original sentences written for the
  round, no copied text). `en_extra.txt` gained British
  spellings measured flagged on correct text (maths,
  jewellery, favourite, behaviour); `bn_extra.txt` gained
  তুমি perfect verb forms (করেছ, গিয়েছ, খেয়েছ…). Grammar
  rules are general guarded rules in `bn_check.py`, risky
  ones warning-level, accept-only.

- Worldwide language packs (2026-12-22): `packs/*.dic.gz/.aff.gz`
  are lazy-download spelling packs built from the LibreOffice
  dictionaries project, Debian hunspell/Aspell packages, GNU
  Aspell dictionaries, wooorm/dictionaries and Wiktionary
  CC BY-SA 4.0 wordlists via kaikki.org (batches 2-3,
  2026-12-22, 115 packs; per-language licences GPL/LGPL/MPL/BSD/CC/MIT/
  Apache/EUPL/GFDL/public-domain as recorded in `PACKS.md`
  and `LANGUAGES.md`, licence text verified inside each
  upstream package), pruned to
  at most 70,000 roots and converted to UTF-8. They are NOT in
  the core app bundle; the app downloads only the user's
  locale/manual packs into `models/`. Licence texts for the
  core dictionaries ship as `LICENSE-GPL-2.0.txt` and
  `LICENSE-CC-BY-SA-4.0.txt`; each pack's licence is named in
  `PACKS.md` and must ship with that pack when served.
