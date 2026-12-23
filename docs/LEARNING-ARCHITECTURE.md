# Talkvia learning architecture (owner design, 2026-12-22)

Goal: match Grammarly's feature set, with Bengali first (Grammarly
has no Bengali writing check), offline-first, $0 to start,
Microsoft Store freemium later.

## The idea in one line
AI is the teacher, the offline engine is the student. Hard cases go
online once; the correction is distilled into the offline engine,
so the same class never needs the AI again. Online calls — and
cost — fall over time while the offline engine gets stronger.

## Layers
1. **Offline engine first** (`features/bn_check.py`): spelling,
   grammar, punctuation, context. Benchmark bn 99.7/95.8,
   en 99.4/96.5, correct-text FP 0. Works with no internet.
2. **Confidence routing** (`features/learning.py`): every issue
   carries a confidence. Only low-confidence (uncertain) sentences
   are candidates for online — never the whole document.
3. **VPS gateway** (owner's server, very light RAM, **no AI model
   installed**): auth, per-user daily limit, cache of
   wrong→right pairs, and forwarding to an external API.
   Estimated RAM 50–200 MB; it is a door, not a brain.
4. **External AI API** behind the gateway: free tier first
   (e.g. Gemini/Groq/Cloudflare class services), paid when users
   and revenue arrive. Provider is swappable server-side; the app
   only speaks the gateway JSON (`features/online_check.py`).
5. **Learning store** (`features/learning.py`): wrong→right pairs
   with language, count, source. Sources: AI teaching, user
   accepting a suggestion (human-verified, free), user marking a
   word correct. Personal learning applies immediately on that
   machine. **Global** rollout only after validation — repeated
   confirmation (≥3, no rejects) or owner approval — and the
   frozen benchmark must not regress (benchmark gate) before a
   rule pack ships to all users.
6. **Rule packs**: versioned JSON (`bolun-rule-pack` v1) exported
   from validated entries, imported by the app. Signed packs and
   auto-update channel are Phase 2.

## Safety rules (never break)
- Accept-only, never auto-fix. Online replies are suggestions.
- Learned pairs only re-rank/supply suggestions on issues the
  checker already raised — they never create a flag, so wrong
  learning cannot spoil correct text or add false positives.
- Conflicting teaching never overwrites a validated pair.
- Privacy: only wrong→right pairs + counts leave the machine,
  never sentences, and only with online check enabled by the
  user (Store policy: disclose + consent). Default OFF.
- Online failure = silent offline fallback.

## Grammarly parity roadmap
Done offline: in-place underline+card everywhere, bn+en spelling,
grammar, punctuation, capitalisation, context confusables, why
explanations in Bengali, personal dictionary, ignore/undo, stats,
thesaurus, long-sentence/wordiness warnings, voice dictation
(Grammarly lacks both Bengali and this dictation form).
Via gateway API later: tone detection/adjustment, full-sentence
rewrite/clarity, translation, fluency. Not planned: plagiarism
(needs a huge web database), AI-text detection (unreliable),
team style guide/snippets (wrong audience for now).
Platforms: Windows first (Store), then browser extension/mobile
only if users demand it.

## Languages
Registry in `features/languages.py`: 65 languages with tier,
size estimate and source/licence each. Bundled: bn, en, hi
(Hindi offline spell+grammar shipped 2026-12-22, probe FP 0,
catch/top-1 16/16). Urdu blocked on unverifiable licence text
(upstream dead; details + unblock paths in
`features/data/LANGUAGES.md`) — Arabic-script text is detected
and never flagged until data is clean. Arabic is the next
Tier-1 candidate (Grammarly offers neither Bengali, Urdu nor
Arabic — that gap is the opening).

Locale-based default packs (owner rule): Bangladesh ->
Bengali+English; France -> French+English, no Bengali
automatically; English always default second language; user
can change/add manually anytime and manual choice wins.
Windows locale detection in `detect_locale()`.

Heavy? No: core ships ~6.0 MB of language data; other packs
are lazy downloads (~2.5-6 MB typical, compressed ~1-2 MB),
only chosen languages; all 65 packs ≈ 269 MB nobody downloads.
Tier 1 full grammar bn/en/hi/ur/ar; Tier 2 spelling+basic
grammar; Tier 3 spelling only. Effort order in LANGUAGES.md.

## Idle / resource rule (owner, 2026-12-22)
Very little RAM/storage, no GPU. Unused = asleep using
~nothing; wakes by itself on intent — typing in a text field,
focus change to an editable control, dictation hotkey/bubble —
no click required, no polling loops. `features/idle_watcher.py`
is the event-driven state machine: dictionaries/engine
lazy-load on wake, unload after idle timeout (default 5 min),
RAM returned via gc. Hindi already lazy-loads on first
Devanagari token. Windows event hooks (UIA focus events,
hotkey) call `notify(event)` from the UI layer — wiring those
hooks into the bubble/overlay is the remaining UI step; the
state machine and loader are tested now.

## Store / money path
Free: full offline check. Free online: daily-limited AI second
opinion through the gateway. Premium later: higher/unlimited AI,
tone, rewrite, translation — revenue funds the paid API/VPS.

## Grammarly feature list — honest parity status (owner photo, 2026-12-22)
| Feature | Status |
|---|---|
| Grammar Checker | HAVE (bn+en offline, benchmark 95%+, in-place) |
| Generative AI (draft/reply/summarise) | API-NEEDED (gateway, later phase) |
| Tone Detector | HAVE-OFFLINE (lexicon signals bn+en, panel; depth API later) |
| Brand Tones / tone adjustment | API-NEEDED |
| Style Guide | HAVE-OFFLINE (prefer/avoid rules, JSON store; team sync later) |
| Snippets | HAVE-OFFLINE (shortcut expansion, local store) |
| Analytics | HAVE-OFFLINE (local counts over time; dashboard later) |
| Essay Checker | HAVE-OFFLINE basics (structure signals); depth API-NEEDED |
| Citation Generator | HAVE-OFFLINE (APA/MLA/Chicago book/journal/web) |
| Plagiarism Checker | NOT ADVISABLE now (needs huge web index; API service exists but costly, privacy) |
| AI Detector | NOT ADVISABLE (unreliable, false accusations; do not ship) |

Platforms: Windows HAVE (Store next). MS Office/Google Docs —
covered by in-place overlay in any typing field (no add-in yet).
Browser extension (Chrome/Edge/Firefox/Safari): later, only if
users demand; overlay already covers browser text fields on
Windows. Mac/iPhone/iPad/Android: later phases, each a real port
(dictation + overlay differ per OS); Android keyboard is the most
natural next platform after Windows.
