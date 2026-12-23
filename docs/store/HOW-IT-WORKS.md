# How Talkvia Works

Plain-English explanation for users, support and Microsoft certification
reviewers.

## What Talkvia is
A Windows voice-typing keyboard with a built-in writing checker. You dictate
or type in any app; Talkvia writes at your cursor and checks spelling,
grammar and style in place. It is offline-first: the core works with no
internet and no account.

## Dictation
Tap the Talkvia bubble (or hotkey), speak Bengali or English, and text is
inserted at the cursor as normal editable text in the app you are using.
The microphone is active only while you dictate. Speech models and
dictionaries are stored locally.

## In-place checking (the underline)
Talkvia uses Windows UI Automation to read the text and the on-screen
position of words in the focused text field — the same accessibility
technology screen readers use. It draws a lightweight overlay: a red wavy
underline under a likely error, yellow/amber for warnings (for example a
rare name it does not know). It does not steal focus, does not block typing,
and hides when you scroll or switch apps. If an app does not expose word
positions, Talkvia falls back to its panel instead of guessing.

Clicking an underline opens a small card beside the word: what looks wrong,
why (in Bengali for Bengali text), and the suggested correction as a button.
**Accept-only rule:** text changes only when you click the correction.
"This spelling is correct" teaches Talkvia the word; "Dismiss" ignores it.
Undo is available after an accepted fix. The clipboard is not used for
checking or replacing text.

## Offline engine
Checking is rule- and dictionary-based on your device:
- Bengali: Hunspell bn_BD base plus our taught data (names, verb forms,
  frequency and context ranking), grammar rules (ণত্ব/ষত্ব, সন্ধি, প্রমিত
  বানান, কি/কী, সাধু/চলিত, pronoun/tense consistency), punctuation.
- English: Hunspell en base plus frequency/context ranking, confusables,
  capitalisation, contractions, a/an, subject–verb, preposition patterns.
- Hindi: spelling plus gender/number/postposition basics.
- Urdu and Arabic: Tier-1 offline grammar (agreement, pronoun/verb and
  postposition patterns) plus spelling packs; risky rules are warnings.
- 214 language packs (217 languages total with the core): dictionary-based spelling with
  suggestions; unknown words in unique-script languages are amber warnings,
  never hard red errors, so correct names are not falsely accused.
- Design rule: correct spelling must never be flagged or spoiled; risky
  rules become warnings or are dropped. Measured on our frozen benchmark:
  Bengali error catch 99.7%, correct suggestion ranked first 95.8%; English
  99.4% / 96.5%; false positives on correct text: 0 in the benchmark set.

## Language packs and region defaults
Core Bengali + English (+ Hindi) ship with the app. Other packs are tiny
(about 0.1–0.3 MB, gzip) and download lazily only when needed. Defaults
follow your Windows region: Bangladesh → Bengali + English, France → French
+ English, India → Hindi + English (or your regional language + English),
Canada → English + French, etc. English is the default second language;
your manual selection always wins. A registry tracks 269 languages; packs
are added in licence-verified batches (82 live today — we do not claim all
262 work yet). Chinese/Japanese need a word segmenter and are not checked
yet; unknown scripts are never flagged.

## Light: sleep and wake
When you stop writing, Talkvia unloads its dictionaries after an idle
period; sleeping dictionary memory is effectively zero. Typing, focusing a
text field, the hotkey or the bubble wakes it automatically — no click
needed to "start" checking. Active memory is tens of MB; typical disk use
for language data is a few MB.

## Writing tools
Tone detector (formal/informal, polite, urgent, confident — word-signal
based, no sarcasm detection), personal style guide (prefer/avoid rules,
warnings only), snippets (insert on click), local analytics (counts stored
on device), citation generator (APA/MLA/Chicago) and essay structure
checker (paragraphs, introduction/conclusion signals, transitions).
None of these rewrite your text automatically.

## Learning system
Two layers. Personal: words and corrections you approve apply immediately
for you. Global: a correction learned from optional online help or user
signals is stored as a wrong→right pair (not your personal text) and only
rolls out to everyone after validation and benchmark testing, so quality
cannot silently drop. Learned pairs re-rank suggestions; they never create
new error flags by themselves.

## Optional online help
Off by default, consent required. If enabled, only sentences the offline
engine is unsure about are sent, via a lightweight gateway (no AI model
runs on our server) to a third-party AI provider. The provider is named
before consent; some free tiers may retain/review text, so confidential
text should stay offline. Verified corrections are learned offline so the
same case does not go online again. No account, key or payment is needed
for the offline core.

## Not included (honest list)
No plagiarism checker. No AI-text detector. No Mac/mobile/browser-extension
version yet. Chinese/Japanese checking not yet (segmenter languages;
unknown scripts are never falsely flagged as errors).

## Notes for Microsoft certification reviewers
- **No account or credentials needed** to test the core app. Install, open
  Notepad/Word/browser, type or dictate.
- **Quick test:** type `আমি স্কুলে যাইতেছি` or `teh goverment recieved it`
  — red underlines appear; click one, accept the correction, text updates
  in place. Correct text such as `আমি স্কুলে যাচ্ছি।` / `The government
  received it.` should show no red error.
- **Microphone permission** is used only for dictation you start/stop;
  there is no background recording.
- **Network:** core works fully offline (test with Wi-Fi off). Language
  pack downloads and optional online help are the only network uses, and
  online help requires explicit consent in settings.
- **Overlay:** the underline is a non-activating overlay drawn via UI
  Automation geometry; it does not inject into other processes, does not
  read passwords (password fields are not checked), and hides on focus
  change. A settings toggle ("In-place check") disables it.
- **Data:** settings/personal dictionary in `%APPDATA%\VoiceKeyboard`;
  analytics are local counts only; no advertising SDKs or trackers.
