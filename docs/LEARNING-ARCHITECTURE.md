# Bolun learning architecture (owner design, 2026-12-22)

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
Registry in `features/languages.py`: bn/en bundled; Hindi
(Devanagari) and Urdu (Arabic/Nastaliq, RTL) plug in as data
packs with script routing. Findings in
`features/data/LANGUAGES.md`. A language without data installed
never flags text it cannot judge.

## Store / money path
Free: full offline check. Free online: daily-limited AI second
opinion through the gateway. Premium later: higher/unlimited AI,
tone, rewrite, translation — revenue funds the paid API/VPS.

## Grammarly feature list — honest parity status (owner photo, 2026-12-22)
| Feature | Status |
|---|---|
| Grammar Checker | HAVE (bn+en offline, benchmark 95%+, in-place) |
| Generative AI (draft/reply/summarise) | API-NEEDED (gateway, later phase) |
| Tone Detector | API-NEEDED (offline rules can do a rough version) |
| Brand Tones / tone adjustment | API-NEEDED |
| Style Guide | OFFLINE-DOABLE (rule toggles + word lists; team sync via gateway later) |
| Snippets | OFFLINE-DOABLE (text expansion, local store) |
| Analytics | OFFLINE-DOABLE (local stats exist; dashboard + opt-in aggregate later) |
| Essay Checker | PARTLY HAVE (grammar/style/stats); depth API-NEEDED |
| Citation Generator | OFFLINE-DOABLE (format templates APA/MLA/Chicago; lookup API later) |
| Plagiarism Checker | NOT ADVISABLE now (needs huge web index; API service exists but costly, privacy) |
| AI Detector | NOT ADVISABLE (unreliable, false accusations; do not ship) |

Platforms: Windows HAVE (Store next). MS Office/Google Docs —
covered by in-place overlay in any typing field (no add-in yet).
Browser extension (Chrome/Edge/Firefox/Safari): later, only if
users demand; overlay already covers browser text fields on
Windows. Mac/iPhone/iPad/Android: later phases, each a real port
(dictation + overlay differ per OS); Android keyboard is the most
natural next platform after Windows.
