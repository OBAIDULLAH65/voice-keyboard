# Language data — findings & roadmap (2026-12-22)

Bundled today: bn_BD + en_US + hi_IN (LibreOffice Hunspell,
GPL; see README.md in this folder). Registry with tier, size
estimate and source per language: `features/languages.py`
(65 languages). This file records the decisions.

## Hindi (hi_IN, Devanagari) — BUNDLED 2026-12-22
- Source: LibreOffice dictionaries `hi_IN/hi_IN.dic/.aff`
  (207,694 words upstream; pruned to 57,129 affix-bearing/frequent/curated roots, 1.3 MB dic + 13 KB aff — rare unflagged roots dropped for RAM/storage, they become amber warnings not errors). Copyright janabhaaratii
  Team, GPL-2.0-or-later (Copyright file in the source package;
  Fedora libreoffice-dict-hi metadata agrees). Licence text
  ships as LICENSE-GPL-2.0.txt.
- `hi_freq.txt`: top-20,000 from FrequencyWords hi (OpenSubtitles
  2018 via OPUS), CC BY-SA 4.0, ranking only. Corpus is small
  (21k words total) — ranking help is real but thinner than bn/en.
- `hi_extra.txt`: Bolun-curated modern/name vocabulary.
- Measured: correct Hindi probe FP error 0/20 sentences;
  error probe catch 16/16, top-1 16/16 (spelling + gender/
  number/postposition grammar). Affix parser handles hi flags.
- Lazy-load: Hindi data loads only on first Devanagari token.

## Urdu (ur_PK, Arabic/Nastaliq, RTL) — BLOCKED, not bundled
- Only known Hunspell source: hunspell-ur 0.64 (2010), Mozilla
  add-on dictionary by Kashif Aqeel, word list from CRULP +
  urduweb.org. Fedora/Oracle package metadata says
  LGPL-2.1-or-later, package size ~1.4 MB.
- Blocker, precisely: upstream (CodePlex) is dead; the original
  .xpi and its internal licence/credits text could not be
  retrieved and read, so we cannot verify the licence terms
  inside the data itself or its exact contents/quality.
  Shipping unverified-licence data in a commercial Store app
  is not acceptable.
- Until then: Arabic-script text is detected and NEVER flagged
  (we do not judge what we cannot check). Paths to unblock:
  (1) obtain the Fedora source RPM payload and read its
  CREDITS/licence, (2) build our own wordlist from clean
  sources (Urdu Wiktionary CC BY-SA headwords + frequency list
  ur, CC BY-SA, 9.6k words — thin but clean), (3) CRULP
  permission. Option 2 is the realistic one; needs RTL
  underline/card verification on Windows before enabling.

## Arabic (ar) — next Tier-1 candidate
LibreOffice `ar` dictionary (ayaspell, GPL/LGPL/MPL tri-licence,
~6 MB estimated). Grammarly does not offer Arabic. Needs
morphology care (clitics) + RTL checks like Urdu.

## Will 65 languages make the app heavy? No — by design
- Core app ships bn+en+hi data: ~6.0 MB uncompressed total.
- Every other language is a lazy-download pack, only if the
  user chooses it (or their locale defaults to it): typically
  2.5–6 MB each, German/Japanese/Chinese larger (8–15 MB,
  segmenter needed). All 65 packs together ≈ 269 MB — nobody
  downloads all of them; a normal user has 2 packs ≈ 5–10 MB.
- RAM: a pack loads only when its script appears, unloads
  after idle timeout (features/idle_watcher.py). Idle app
  holds no dictionaries.
- Storage format later: compressed packs (dic text compresses
  ~65–75%), so download sizes will be roughly 1–2 MB typical.

## Locale-based default packs (owner rule)
Bangladesh -> Bengali+English. France -> French+English (no
Bengali automatically). English always default second language.
Windows locale detection + manual override anytime:
`default_packs()` / `resolve_packs()` / `detect_locale()` in
features/languages.py, tested in features/test_languages.py.

## Tiered depth + effort order
- Tier 1 full grammar: bn, en, hi (done), ur (blocked above),
  ar (next).
- Tier 2 spelling + basic grammar: es, fr, de, pt, it, ru, tr,
  id, ms, vi, th, fa, mr, ta, te, gu, pa, kn, ml, ne, si, ko,
  ja, zh (ja/zh last: segmenter work).
- Tier 3 spelling only: Grammarly's remaining languages
  (pl, nl, cs, uk, hu, sv, ro, sk, da, fi, no, tl) + wide
  coverage (el, bg, hr, sr, lt, lv, et, sl, ca, he, az, kk,
  uz, mn, ka, hy, my, km, lo, sw, am, af, ps, ku).
- Effort per Tier-3 pack is small (data + FP probe + typo
  probe); Tier-2 adds a basic grammar rule set; Tier-1 is a
  real project per language. Order by market: ar, es, fr, id,
  pt, de, tr, vi, then South Asian languages, then the rest.

## Adding a language (checklist)
1. Registry entry in features/languages.py (script, stem,
   tier, size, source/licence).
2. .dic/.aff as lazy pack + licence + attribution here.
   Verify licence text inside the data, not just metadata.
3. Correct-text FP probe + typo probe; FP error must be 0
   before enabling flags.
4. Frequency/extra data if cleanly licensed (ranking).
5. Grammar rules only after spelling is proven.
