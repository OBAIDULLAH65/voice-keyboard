# Language data — findings & roadmap (2026-12-22, worldwide)

Owner direction: ALL languages — Asia (India, Pakistan, Nepal,
Bhutan, East/Southeast/Central/West Asia) and worldwide
(Europe, Americas incl. Canada, Africa, Oceania). Registry:
`features/languages.py` — 269 languages, each with script,
tier, source/licence status and pack size. Attribution for
built packs: `PACKS.md` in this folder.

## Status summary
- **Core (bundled in app):** bn, en, hi — ~6 MB data.
- **Pack-ready (208):** clean-licence verified, pruned to
  ≤70,000 roots, gzip lazy-download packs in
  `features/data/packs/` (repo) → served to the app into
  `models/` only when chosen/locale-default. Typical pack
  0.1–0.3 MB compressed; all 208 together ~23 MB.
  Asia: ar, as, mr, te, ta, kn, gu, pa, ne, si, fa, id, vi,
  th, lo, ko, bo, ku, tr, ml, ms, tl, kk, uz (Cyrillic), hy,
  ka, tk, az, ckb, dz. Europe: es, fr, de, pt, it, nl, pl,
  cs, uk, ru, bg, hr, sr, bs, sl, sk, da, no, sv, is, gd, br,
  ca, gl, oc, an, sq, el, lv, lt, et, hu, ro, be, lij, mk, ga,
  cy, lb, fo, fy, fur, ia, la. Africa: sw, af, am.
  Oceania: mi. Global: eo.
  Batch 2 (2026-12-22) sources: Debian (ml, tl, kk, uz, dz),
  LibreOffice (ckb), wooorm (hy, ka, tk, mk, ga, cy, lb, fo,
  fy, fur, ia, la), GNU Aspell (ms, az, mi, am) — licence
  text verified inside each upstream package.
  Batch 3 (2026-12-22, +28 = 107): Wiktionary CC BY-SA 4.0
  wordlists via kaikki.org (ur, or, sa, ps, km, my, jv, zu,
  ha, yo, qu, sd, ks, dv, su, ceb; several thin starter
  lists), GNU Aspell (fi, mt, yi, grc, wa, gv, csb, hsb),
  wooorm (hyw, ie, ltg, nds). Registry grew 262→269 with
  ie/ltg/nds/wa/gv/csb/hsb.
  Batch 4 (2026-12-23, +8 = 115): mai/ig from Wiktionary
  CC BY-SA 4.0 lemma lists (no kaikki/Aspell/wooorm/Debian
  pack exists; mai thin 162-word starter, ig 4,406 with
  ig.wiktionary titles), xh/kok/sat/ss/sn/st via kaikki.org.
  Batch 5 (2026-12-23, +26 = 141): mag/mni/co/li/sc/nap/
  scn/tt/cv/sah/ilo/hil/ban/ace/tet/so/mg/ny/wo/ee/ak/ln/
  lus/eu/ky/tg via kaikki.org Wiktionary CC BY-SA 4.0
  (eu/ky pruned to 70k shortest forms; mag/mni thin).
  No kaikki file: vec/se/min/ht/gn/ay/nah/kha.
  Batch 6 (2026-12-23, +30 = 171): ast/ug/pi/io/ba/rm/krl/
  udm/myv/os/ce/av/tyv/za/shn/om/ti/bm/chr/iu/grt/haw/sm/
  to/fj/oj/dak/lkt/moh/cho via kaikki.org Wiktionary
  CC BY-SA 4.0 (ast/ug pruned to 70k shortest; pi
  Devanagari forms only; bm/iu/sm/to/fj/dak/lkt thin).
  No kaikki file for doi/bho/tn/ts/ve/nr/lg/ff/kg/kab/fil/
  rw and most remaining planned (checked 2026-12-23) —
  those need Wiktionary lemma lists or another clean source.
  Batch 7 (2026-12-23, +37 = 208): wal/arn/ik/nv/mah/pon/chk
  via kaikki.org (files missed in earlier checks) and
  ht/se/tpi/nr/yua/gez/bho/ve/ts/tcy/skr/rap/kg/tn/kab/hop/
  khw/pau/sid/ch/min/kha/bi/brh/hif/lg/na/ay/niu/jam from
  en.wiktionary CC BY-SA 4.0 lemma lists (jam via POS
  categories); lemma packs are thin starters, mostly
  100–550 words. xsr/lif/brx/awa held back (<100 usable
  words; lif auto-checks as a unique script, so a thin list
  would warn on most correct text).
- **Planned (53):** registry entry with script/tier/source
  candidate; licence must be verified in the data itself
  before bundling (Urdu rule). Includes doi, brx, bal, hno,
  scl, thr, tmg, new, tsj, fil, gn, nah, rw, ff and the
  rest. Checked 2026-12-23: no kaikki file and no
  en.wiktionary lemma category for gn/nah/vec/rw/ff/fil and
  most of the rest; native-Wiktionary title lists or another
  clean source are the remaining route.
  mai/ig shipped batch 4 from Wiktionary lemma lists;
  eu (no licence file in wooorm package), rw (38 MB
  affix-generated .aff) and ky (Aspell cwl decode
  unverified) were attempted and not bundled.
- **Blocked (2):** mn (readme restricts redistribution),
  he (AGPL-3.0+ in a commercial app — licence path undecided).
  Urdu unblocked batch 3 via Wiktionary CC BY-SA wordlist
  (14,302 words; hunspell-ur still not bundled).
- **Segmenter (3):** zh, yue, ja — no word boundaries; never
  flagged until a segmenter ships.

## How checking routes (quality rules)
- Unique-script packs present on disk check automatically
  (Tamil, Telugu, Kannada, Gujarati, Gurmukhi, Sinhala,
  Hangul, Tibetan, Thai/Lao single words, Greek, Armenian…).
- Ambiguous scripts (Latin, Devanagari, Arabic, Cyrillic,
  Bengali) check against a pack only when the user selected
  that language (locale default or manual); a word known in
  the selected pack removes the core-language flag.
- Generic packs are **warning-only** (amber): a correct rare
  word or name must never become a red error. Core bn/en/hi
  keep their proven error behaviour and benchmark.
- Unknown script / missing pack / blocked language = never
  flagged. We do not judge what we cannot check.
- No-space scripts (Thai/Lao/Khmer/Myanmar/Han/Kana): long
  unsegmented runs are not flagged as one word.

## Locale defaults (owner rule)
Bangladesh→bn+en, France→fr+en (no Bengali), India→hi+en
(ta_IN→ta+en), Pakistan→ur+en, Nepal→ne+en, Bhutan→dz+en,
Canada→en+fr (fr_CA→fr+en), Australia→en, NZ→en+mi,
Belgium→nl+fr, Switzerland→de+fr, South Africa→af+en,
Paraguay→gn+es, … full table in `COUNTRY_PACKS`.
English is the default second language; manual choice wins.

## Will 269 languages make the app heavy? No
- Core ships bn+en+hi only. A normal user downloads 1–2
  packs ≈ 0.2–0.6 MB total.
- RAM: a pack loads only when its script appears or it is
  selected, unloads on idle (`features/idle_watcher.py`).
  bn/en active traced RAM ~28 MB (measured 2026-12-22);
  generic packs are ≤70k roots, loaded one at a time.
- Adding a language = registry entry + pack data. The
  generic loader handles FLAG char/long/num, AF aliases,
  legacy encodings (converted to UTF-8 at pack build) and
  gzip packs.

## Tiered depth
- Tier 1 full grammar: bn, en, hi, ur, ar (all done;
  ar grammar basics 2026-12-22, see Arabic notes).
- Tier 2 spelling + basic grammar: major world/Asian
  languages (es, fr, de, pt, it, ru, tr, id, ms, vi, th, fa,
  mr, ta, te, gu, pa, kn, ml, ne, si, ko, as, ps, km, my…).
- Tier 3 spelling only: everything else, grammar later
  per market demand.

## Hindi / Urdu notes
Hindi hi_IN GPL-2.0+, pruned 57,129 roots, lazy-load,
probe FP 0/20, catch/top-1 16/16. Urdu shipped batch 3
(2026-12-22) via the clean path: Wiktionary CC BY-SA 4.0
wordlist from kaikki.org, 7,856 lemmas + forms = 14,302
words, Arabic diacritics stripped so plain text matches,
warning-only when selected (ur+en locale), never flagged
unselected; hunspell-ur 0.64 still not bundled (licence
text unverifiable). Urdu grammar basics added 2026-12-22
(authored slot rules in bn_check.py, warning-only, only when
Urdu selected): کا/کی/کے + adjective gender, subject-verb
gender (habitual/perfective/تھا/future گا-گی), نے with
transitive perfectives (missing + spurious), oblique -ا
nouns + feminine plurals, کو dative/comparative, ہے/ہیں/
تھا/تھی/تھے agreement, کہ/کی, اور/طرف, standard variants,
repeated function word; pack +345 authored common words
(14,647 total). Probes: dev 55/55, holdout 42/42 + 38/38,
correct-text FP 0/215. Not covered: reflexive اپنا (میری ماں
is also correct), honorific verb choice, subjunctive/
imperative agreement beyond auxiliaries, compound-verb and
subordinate-clause agreement, unknown-name gender.

## Arabic notes
Arabic grammar basics added 2026-12-22 (authored slot rules in
bn_check.py, warning-only, only when Arabic selected and Urdu
not — same script): demonstrative/adjective/relative/كان-ليس
gender, pronoun-verb person (present+past, أنت never judged —
ambiguous without diacritics), plural/dual agreement, non-human
plural feminine-singular, verb-first singular, لم + past,
subjunctive ون -> وا, إضافة definite first term, ة written ه
(definite only — indefinite can be possessive), standard
variants (الى -> إلى), repeated function word. Authored
ar_extra.txt (7,131 common MSA forms: definite/possessive/
plural/verb forms the ar pack missed — الكتاب/الولد were
warning-flagged before). Probes: dev 44/44, holdout 42/42 +
36/36, correct-text FP 0/245. Not covered: case endings
(إعراب, usually unwritten), broken-plural generation beyond
listed plurals, weak-verb imperatives, dialect Arabic.

## Adding a language (checklist)
1. Registry entry (script, stem, tier, size, source/licence).
2. Verify licence text inside the data, not just metadata.
3. Build pruned gzip pack + attribution in PACKS.md.
4. Correct-text FP probe (error severity must be 0) + typo
   probe before enabling; benchmark bn/en/hi unchanged.
