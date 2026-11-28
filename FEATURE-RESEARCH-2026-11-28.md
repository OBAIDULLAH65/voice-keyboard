# Voice-typing keyboard — extra feature research (online)

Date: 2026-11-28. Research only — nothing built, no code changed.
Sources: Dragon NaturallySpeaking (Nuance), Wispr Flow, Willow Voice,
Superwhisper, Windows 11 Voice Access, Talon Voice, Google Docs Voice
Typing, Handy (open source), Reddit user threads (290 people), vendor
reviews (Laxis, Softorbits, Pondero, Fabric, Stork).

Already approved: the 15 features in GOAL.md / BUILD-ORDER.md. Nothing
below repeats them — each candidate is checked against the 15 first.
Constraints applied to every candidate: zero budget, free-only,
offline-capable, Bengali + English, works in any app on any PC,
phone-as-mic over the internet.

## Top 10, ranked by value-for-effort for Mim

### 1. Vocabulary import from my files — teach all product names at once
- **What it is:** one click scans files Mim already has (product list /
  prices.json, Blogger drafts, his own documents) and teaches the
  dictionary every product and brand name in them — spelling included.
  Dragon calls this "Add Words from Documents": it data-mines your
  e-mail and documents so names you actually use stop being misheard.
- **Why it helps Mim most:** his catalog has 49+ products with names
  the engine has never seen — SoundPEATS, TIMEMORE, HAYLOU, 70mai,
  ShopMartify itself. Today each name must be corrected one by one
  (feature #4, Dictionary Auto-Learn). Importing the whole list at
  once fixes the single biggest accuracy pain for his shop work in
  one step, before he dictates a single sentence.
- **Fit:** fully offline, free, local files only. **Effort: small**
  (read a CSV/JSON/text file, add words + spellings to the hotword
  list; reuse the #4 dictionary store).

### 2. Translate mode — speak Bengali, type English (and reverse)
- **What it is:** a mode switch: dictate in Bengali, the app types the
  English translation — and the other way round. Superwhisper Pro
  sells exactly this ("translate any language to English").
  Note: the original plan in GOAL.md step 2 mentions
  "Bengali/English/translate modes", but translation is NOT one of
  the approved 15 — it fell out of the list.
- **Why it helps Mim:** he thinks and speaks in Bengali but sells in
  English — SOS pitches to American journalists, emails, product
  descriptions, Facebook posts for US buyers. Today that means
  dictating in Bengali, then translating by hand. This removes the
  second step entirely.
- **Fit:** free and offline is possible — NLLB-200 distilled 600M
  runs on CPU via CTranslate2 (already in the app's stack; ~630 MB
  download, ~3 GB RAM). **Licence flag: NLLB-200 is CC-BY-NC
  (non-commercial)** — fine for Mim's own personal use, NOT for
  selling or distributing the app with it built in. Licence-safe
  alternative to verify before shipping: AI4Bharat IndicTrans2
  (Bengali↔English, built for Indic languages).
  **Effort: medium** (new engine slot in the model switcher, #8;
  sentence-by-sentence translation after transcription).

### 3. Whisper / quiet mode — speak softly, still accurate
- **What it is:** a mode for shared rooms: speak barely above a
  whisper and the app still transcribes accurately. Wispr Flow and
  Willow Voice both sell this ("Whisper Mode"); Willow claims 98%+
  accuracy at whisper level where normal dictation guesses. It is
  mic-gain staging + tighter noise suppression + a VAD threshold
  tuned for soft speech.
- **Why it helps Mim:** he works at home and in the shop with family
  around — normal-volume dictation broadcasts every message. Quiet
  mode lets him dictate a sensitive email or a late-night note
  without disturbing anyone or being overheard.
- **Fit:** free, offline (gain + RNNoise, both already in the stack
  via feature #9's suppression work). **Effort: small** (a mode
  toggle: input gain up, VAD threshold down, suppression on).

### 4. On-screen context — read the active window to spell names right
- **What it is:** before transcribing, the app reads the text already
  visible in the active window (product page, email thread, document)
  and uses those words to fix what it heard. Willow Voice does this
  ("context-aware AI reads what's on your screen, so technical terms
  land correctly the first time"); Superwhisper's "Super Mode" adapts
  to what is on screen the same way.
- **Why it helps Mim:** when the ShopMartify product page is open,
  "TIMEMORE" and "SoundPEATS" are right there on screen — the app
  should not need to guess them. This is the automatic version of
  feature #1 above: no import step, it just works from whatever he
  is looking at.
- **Fit:** free and offline — Windows UI Automation can read text
  from most apps; Tesseract OCR (Apache 2.0, free) covers the rest.
  **Must be local-only and opt-in** (it reads his screen — never
  send it anywhere). **Effort: medium** (UI Automation reader +
  bias the decoder/hotwords with the words found).

### 5. Spreadsheet mode — dictate into Excel cells by voice
- **What it is:** Dragon's Excel commands, rebuilt small: "go to cell
  B4", "move down 3", "next cell", "sum the numbers above", and
  numbers always typed as digits, never words. Saying a number and a
  direction in one breath ("24 right") enters the number and moves
  to the next cell.
- **Why it helps Mim:** his shop work lives in price lists and
  product sheets — prices, ratings, stock counts. Dictating "one
  hundred point five" into a cell today means switching to the
  keyboard to move to the next cell; spreadsheet mode keeps his
  hands off the keyboard for a whole column of prices.
- **Fit:** free, offline — it is only keystrokes (Tab/Enter/arrows)
  plus the number rules from feature #3. **Effort: small–medium**
  (a small command set active when Excel/Sheets is the foreground
  app; fits inside per-app profiles, #5).

### 6. Hands-free continuous dictation — tap once, talk until you stop
- **What it is:** a mode with no push-to-talk: tap once to start,
  talk as long as you like, tap again to stop. The mic stays open
  through thinking pauses. This is the single most-complained-about
  gap in Google Docs Voice Typing — it auto-stops after ~15 seconds
  of silence and users must keep re-clicking the mic. Reddit and
  Google's own support community both list it as a top complaint.
- **Why it helps Mim:** long drafts (a blog paragraph, a pitch, a
  product description) need thinking pauses. Re-pressing the hotkey
  every time he pauses breaks his train of thought.
- **Fit:** free, offline — Silero VAD (#9) already detects speech
  vs silence; this mode just keeps listening through the silences.
  **Effort: small** (a toggle: hold-to-talk vs tap-to-start/stop).

### 7. Custom prompt modes — write your own instructions per mode
- **What it is:** Superwhisper's best idea, per multiple 2026
  reviews ("modes are the real product"): each mode bundles a voice
  model + an AI cleanup prompt + a hotkey, and switches automatically
  by app. The user writes the prompt in plain words — e.g. "always
  format prices as $X.XX", "keep it to two sentences", "formal
  Bengali, no slang".
- **Why it helps Mim:** feature #5 (per-app profiles) fixes the
  *settings* per app; custom prompts let him fix the *behaviour* in
  his own words, without waiting for a developer. His most-used
  prompt would be a "ShopMartify" mode: product names exact, prices
  in dollars, short sentences.
- **Fit:** free, offline — the prompt feeds the tiny local LLM from
  feature #7, so no cloud API is needed. **Effort: small–medium**
  (a prompt text box per profile + pass it to the cleanup tier).
  Overlap note: extends #5 and #7, does not duplicate them.

### 8. Spelling alphabet — spell a name out loud, letter by letter
- **What it is:** Talon's spelling alphabet: one short word stands
  for each letter ("alpha" = A, "bravo" = B…), so you can spell a
  name the engine keeps mangling. Say "spell ShopMartify" and then
  the letters; the app types it exactly and learns it.
- **Why it helps Mim:** product names are the hardest words in his
  whole vocabulary — "SoundPEATS" has a capital P in the middle,
  "70mai" starts with digits. One spelled-out correction beats ten
  failed guesses, and the spelling feeds straight into the dictionary
  (#4).
- **Fit:** free, offline — it is only keyword matching on the
  transcript. **Effort: small** (a letter-word table + a "spell
  that" command; needs a Bengali letter table too, not just NATO).

### 9. Meeting / call notes, recorded locally — no bot, no cloud
- **What it is:** press a key and the app records both sides — the
  PC's own audio (a call, a video, a voice note playing) plus the
  microphone — then transcribes it with the same engine and writes a
  short summary. Wispr Flow's Notetaker and Superwhisper Meetings do
  this; their versions are cloud-based and Superwhisper's is Mac-only.
  The local version uses Windows WASAPI loopback capture
  (sounddevice / pyaudiowpatch, both free).
- **Why it helps Mim:** supplier calls, voice notes from buyers, a
  YouTube video he wants notes from — today none of that becomes
  text without replaying it into the mic. This turns any audio on
  his PC into a searchable note.
- **Fit:** free, offline (loopback capture + the existing engine +
  the tiny LLM from #7 for the summary). **Effort: medium**
  (loopback capture + a record-then-transcribe flow; reuses #13's
  file-transcription path). Privacy note: it records only when he
  presses the key, and only on his own PC.

### 10. Dictation Box for stubborn fields
- **What it is:** Dragon's Dictation Box: a small floating editor
  that opens when the field in front of you will not take typed
  text — remote desktop, Citrix, admin/elevated windows, some web
  forms. You dictate into the box, edit there, then press Transfer
  and the text is pasted in.
- **Why it helps Mim:** the universal-compatibility pass found a
  real limit — Windows UIPI blocks typing into admin-run windows,
  and keystroke injection fails in remote-desktop windows. Today
  those fields are simply dead ends for the app. The Dictation Box
  gives him a way in: type into the box, paste with one click.
- **Fit:** free, offline — it is the review dialog the app already
  has (Milestone 0), pointed at a Transfer button instead of typing
  directly. **Effort: small** (reuse the review dialog; add a
  clipboard-transfer path for fields where typing fails).

## Also worth knowing (smaller, or extensions of the 15)

- **Voice macros — one phrase runs a routine** (Dragon Voice
  Shortcuts, Windows custom shortcuts). Extends #15 + #11: e.g.
  "ShopMartify reply" opens WhatsApp and types a greeting + product
  link. Effort: medium. Needs care: a macro that *sends* a message
  must always ask first — never auto-send.
- **Mouse by voice — "show numbers" overlay** (Windows Voice
  Access). Every clickable item gets a number; say the number to
  click it. A grid overlay zooms to an exact spot. Extends #15.
  Effort: medium (UI Automation to list controls).
- **Wake word — hands-free start** ("hey keyboard"). openWakeWord
  is free and local. Effort: medium. Privacy cost: the mic is
  always listening (on-device only). Value is low while push-to-talk
  works — only for hands-busy moments.
- **"What can I say" — voice help.** Ask the app what commands
  exist and it shows the list (Windows Voice Access does this).
  Effort: small. Genuinely useful for Mim, who will not memorise a
  command list — worth adding early even though it is small.
- **Dictate straight to clipboard.** Speak, text lands on the
  clipboard, paste it yourself anywhere. Effort: small. Useful
  where typing is blocked and the Dictation Box is overkill.
- **Emoji and symbols by voice** ("smile emoji", "heart").
  Effort: small. Low value for shop work, nice in chats.
- **Read-back proofreading.** The app reads the dictated text aloud
  so Mim can catch errors without reading the screen (Dragon does
  this with text-to-speech). Effort: small–medium. Caveat:
  Windows has no built-in Bengali TTS voice; Bengali read-back
  would need eSpeak NG (free, GPL) and sounds robotic — English
  read-back works today, Bengali is poor.

## Already covered — do NOT re-propose

- Voice correction with alternatives ("correct that" / "spell
  that") — inside #6 (BUILD-ORDER: "thik koro → show alternatives").
- Custom vocabulary / hotwords — #4.
- Tone per app (formal email vs casual chat) — #5; Wispr Flow and
  Willow's tone-matching is the same idea.
- Live preview as you speak — #2. Audio-file transcription — #13.
  Diarization — #14. Voice control of Windows — #15. Noise
  suppression — #9. Model switcher — #8. Tiny-LLM cleanup — #7.
  Banglish code-switch — #1. Smart formatting — #3. Dialect /
  noise-robust training — #12. History — #10. Snippets — #11.
- Auto-punctuation from pauses — inside #7/#3.
- Learning from corrections — #4.
- Sleep/wake by voice ("go to sleep") — inside the #15 family.

## OUT — does not fit the rules

- **Cross-device cloud sync** of dictionary/snippets (needs a paid
  cloud account and sends his words to a server — breaks
  zero-budget and offline rules).
- **Eye tracking / mouth noises** (Talon): eye tracking needs a
  Tobii tracker (hardware cost); mouth noises are a gimmick for
  this user.
- **Cloud LLM cleanup** (GPT/Claude/Gemini via API): Superwhisper
  and Wispr Flow do this, but it costs per word and sends text to
  a server. Feature #7's offline tiny LLM is the free answer.
- **Paid cloud ASR** (Soniox, Sarvam, ElevenLabs): same reason —
  already excluded by the project rules.
- **Team / shared vocabulary**: no product in this space offers it
  without a server; out of scope for a personal app.
