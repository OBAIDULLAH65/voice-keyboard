# Language data — findings & roadmap (2026-12-22, worldwide)

Owner direction: ALL languages — Asia (India, Pakistan, Nepal,
Bhutan, East/Southeast/Central/West Asia) and worldwide
(Europe, Americas incl. Canada, Africa, Oceania). Registry:
`features/languages.py` — 262 languages, each with script,
tier, source/licence status and pack size. Attribution for
built packs: `PACKS.md` in this folder.

## Status summary
- **Core (bundled in app):** bn, en, hi — ~6 MB data.
- **Pack-ready (79):** clean-licence verified, pruned to
  ≤70,000 roots, gzip lazy-download packs in
  `features/data/packs/` (repo) → served to the app into
  `models/` only when chosen/locale-default. Typical pack
  0.1–0.3 MB compressed; all 79 together ~19 MB.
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
- **Planned (174):** registry entry with script/tier/source
  candidate; licence must be verified in the data itself
  before bundling (Urdu rule). Includes or, sa, mai, sat,
  ks, sd, doi, mni, brx, kok, ps, bal, skr, hno, brh, scl,
  khw, thr, tmg, new, tsj, dv, km, my, fil, jv, su, ky, tg,
  fi, zu, gn, ha, yo, ig, qu, ay, nah, sm, to, fj, haw and
  the rest. Checked 2026-12-22: km/my/ps/jv/su/tg/ha/yo/ig/
  qu/haw/sm/to/fj/fil have no clean hunspell source in
  LibreOffice/wooorm/Debian; eu (no licence file in wooorm
  package), rw (38 MB affix-generated .aff) and ky (Aspell
  cwl decode unverified) were attempted and not bundled.
- **Blocked (3):** ur (hunspell-ur licence text unverifiable,
  upstream dead), mn (readme restricts redistribution),
  he (AGPL-3.0+ in a commercial app — licence path undecided).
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

## Will 262 languages make the app heavy? No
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
- Tier 1 full grammar: bn, en, hi (done), ur (blocked),
  ar (pack now, grammar next).
- Tier 2 spelling + basic grammar: major world/Asian
  languages (es, fr, de, pt, it, ru, tr, id, ms, vi, th, fa,
  mr, ta, te, gu, pa, kn, ml, ne, si, ko, as, ps, km, my…).
- Tier 3 spelling only: everything else, grammar later
  per market demand.

## Hindi / Urdu notes (unchanged)
Hindi hi_IN GPL-2.0+, pruned 57,129 roots, lazy-load,
probe FP 0/20, catch/top-1 16/16. Urdu remains blocked:
only hunspell-ur 0.64 (2010), licence text unverifiable;
clean path is a Wiktionary CC BY-SA wordlist + RTL checks.

## Adding a language (checklist)
1. Registry entry (script, stem, tier, size, source/licence).
2. Verify licence text inside the data, not just metadata.
3. Build pruned gzip pack + attribution in PACKS.md.
4. Correct-text FP probe (error severity must be 0) + typo
   probe before enabling; benchmark bn/en/hi unchanged.
