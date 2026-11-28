# Voice-typing keyboard — build order (15 approved features)

Date: 2026-11-27. All 15 features were approved by Mim on 2026-11-24.
Order below is the build order: core dictation first, then quality,
then breadth. Features marked (training) depend on model work and run
in parallel with the model track; the rest are app-side and can proceed
while the model improves. Nothing here needs his approval per step —
he ordered autonomous progress; report results at each milestone.

## Milestone 0 — DONE (2026-11-27): skeleton runs end-to-end
Tray UI + settings + review-before-type, faster-whisper engine with the
V5 placeholder, typing + SutonnyMJ/Unicode, packaging plan, phone relay
prototype. Verified: `test_e2e.py` 11/11, UI self-test 29/29, typing
19/20 (1 known library limitation), phone relay byte-identical.

## Milestone 1 — DONE (code, 2026-11-28); Windows smoke test still owed
**Definition:** press the hotkey (or tray Start), speak into the PC mic
(or the phone mic, if the relay is ready), release/stop, and the text
lands at the cursor in Notepad/Word on his Windows PC.
**Built 2026-11-28:**
- `capture/mic.py` — `MicAudioSource` (sounddevice InputStream, 16 kHz
  mono, callback queue + exact-frame assembly, close() unblocks reads,
  queue-overflow drops oldest + counts), `GainAudioSource` (quiet-mode
  gain per frame, Wave 4 #3), `PushToTalkRecorder` (worker thread,
  VAD auto-stop, 120 s max-duration guard, 0.3 s pre-speech pad).
- `capture/__init__.py` — real `SileroVAD` (raw onnxruntime over the
  cached model `capture/models/silero_vad.onnx`, 512-sample windows
  buffered from the seam's 480-sample frames, state reset per
  recording). Model: onnx-community/silero-vad, SHA-256
  `a4a068cd…5808`, MIT. Verified on real audio: 29 s Bengali
  dictation 65% frames > 0.5, pure silence max 0.044. NOT the
  `silero-vad` package (that pulls torch — see requirements-mic.txt).
- `main.py` — start/stop wired: push-to-talk record → transcribe
  (worker thread, never the GUI thread) → review → type; continuous
  session on the real source + VAD; meeting notes records the mic
  with a tray Stop action. Two Wave 4 bugs fixed en route:
  `_start_continuous_session` never ran `session.run()` (the read
  loop), and stop called `session.transcript_text()` — it is a
  @property, not a method. Both fixed.
- Config: `vad_model_path`, `vad_threshold` (0..1), 
  `vad_auto_stop_silence_s` (0.5..5), `mic_device` ("" / index /
  name); Settings controls for mic device + VAD threshold.
- Packaging: `requirements-mic.txt` is now onnxruntime 1.32.0 only
  (sounddevice already in core); build scripts install it on every
  build; app.spec no longer excludes onnxruntime from the
  transformers-only build.
- Tests: `capture/test_m1.py` **22/22** (real model on real audio;
  stub-sounddevice for the queue/frame logic; no mic faked).
  Regression suites re-run 2026-11-28: test_e2e **11/11**,
  test_e2e_new_engines **26/26**, vk_typing **68 pass + 1 known
  fail** (sentence-3 round-trip, library limitation), test_wave4
  **11/11**, capture (all) **42/42**, UI self-test **46/46**.
**Acceptance (still owed — needs his PC):** dictate the 5 test
sentences into Notepad on his PC; text appears at the cursor; review
dialog shows the transcript first. No mic / PortAudio on this Linux
VM, so `get_audio_source()` returns None here (plainly, not a crash)
and the live-mic smoke test cannot be faked from here.
**Depends on:** nothing model-side. **Blocked by:** access to his PC
for the smoke test.

## Wave 1 — core dictation quality (after M1)
| # | Feature | What it needs | Size |
|---|---|---|---|
| 9 | Silero VAD auto-stop + optional noise suppression | Part of M1 (VAD); suppression opt-in toggle (RNNoise — can hurt WER, keep off by default) | S (VAD) |
| 6 | Bengali + English spoken punctuation / editing commands | Keyword matching on transcript ("dari", "comma", "notun line", "eta muche dao", "thik koro" → show alternatives) | S |
| 3 | Smart formatting (numbers, dates, emails, Bengali digits) | Deterministic post-processing rules; Bengali ↔ Western digits per setting | S–M |
| 4 | Dictionary Auto-Learn + hotwords | Every manual correction offered as "remember this"; hotword list fed to decoder/post-processing | S |
| 10 | Dictation history + clipboard history | Local store (text + optional audio), searchable, one-click re-insert; copy on every paste | S |

## Wave 2 — live feel + modes
| # | Feature | What it needs | Size |
|---|---|---|---|
| 2 | Real-time streaming / live preview | Silero VAD chunking + faster-whisper on partial audio; provisional text underlined, corrected in place, commit on pause | M |
| 5 | Per-app profiles / Modes | Profile per app (formal email, casual chat, code-mode): switch language/font/formatting by foreground app | S–M |
| 11 | Snippets / voice text-expansion | Trigger phrase → saved block (address, signature, common reply) | S |
| 7 | Offline tiny-LLM cleanup tier | Qwen2.5-0.5B / SmolLM2 via llama.cpp offline; VPS model when online; rule-based Bengali fallback. **Validate Bengali cleanup quality first — unproven.** | M |
| 1 | Banglish mode (code-switch auto-detection) | **(training)** code-mixed utterances + loanword injection in fine-tuning data; do not expect a Bengali-only model to handle it | M |

## Wave 3 — engines, long-form, control (last)
| # | Feature | What it needs | Size |
|---|---|---|---|
| 8 | Model switcher (tiered engines) | Offline Whisper-small → VPS Whisper-medium / Qwen3-ASR-0.6B-Bengali → English fast path (Distil-Whisper / Parakeet). Needs the VPS engine (online mode). Never ehzawad turbo-bn-BD (research-only licence). | M |
| 13 | Transcribe-audio-file / long-form mode (word timestamps) | File drop → transcript + word timings (WhisperX-style alignment); reuses the same engine | M |
| 12 | Dialect + noise-robust training upgrade | **(training)** Lipi-Ghor long-form + IndicVoices dialectal data + noise/reverb augmentation; evaluate on Lipi-Ghor gold, not only Common Voice | L |
| 14 | Speaker diarization for recordings (VPS-only, opt-in) | pyannote community-1 on VPS; Bengali DER ~0.20–0.27 — ship last, if at all | M |
| 15 | Windows voice-control commands | Small Talon/Voice Access-style command set ("open Chrome", "scroll down"). Only after dictation is excellent. | M–L |

## Wave 4 — 10 extra features (Mim: "all", 2026-11-28) — DONE 2026-11-28
Research: online (Dragon, Windows Voice Access, Superwhisper, Talon,
Wispr Flow, Willow Voice, Google Docs Voice Typing, Handy),
`FEATURE-RESEARCH-2026-11-28.md`. Built in 4 parallel tracks +
coordinator integration (config fields, main.py pipeline, Settings
controls, faster-whisper hotwords). All free/offline, Bengali+English,
any app / any PC. Verified: see counts below (coordinator re-ran each
suite first-hand).

| # | Feature | Status 2026-11-28 | Size |
|---|---|---|---|
| W4-1 | Vocabulary import from his files (prices.json/CSV/text/JSON → dictionary, one click) | DONE — `features/vocab_import.py` + `dictionary.py`; real import: 49 products → 551 words, 0 re-import dupes; tests 20/20 (with spelling) | S |
| W4-2 | Translate mode (speak Bengali, type English + reverse) | DONE — `features/translate.py`, NLLB-200-distilled-600M, 5/5 bn-en + 2/2 en-bn, numbers fixed by a Bengali number-word normalizer. **Licence: CC-BY-NC, personal use only — NOT for distribution.** IndicTrans2 (MIT) checked first but gated (HTTP 401, needs HF account) — swap the model dir if it ever ungates; Translator API unchanged. ~3.6 GB RAM while loaded, lazy (0 RAM when off). | M |
| W4-3 | Whisper / quiet mode (gain + VAD tuning for soft speech) | CODE-COMPLETE — `capture/quiet_mode.py`; −30 dBFS restored within ±3 dB, silence stays silence; wired into `transcribe_audio_file` for the file path. Live frames need M1 capture. | S |
| W4-4 | On-screen context (read active window, fix names; local-only, opt-in, default OFF) | DONE — `features/context.py`; "সব মার্টিফাই"→"ShopMartify" verified; Windows UIA capture untestable on this VM (raises, never fakes). | M |
| W4-5 | Spreadsheet mode (Excel commands, numbers as digits) | DONE — `features/spreadsheet.py` + `numbers.py` (BN+EN words→digits, 28 cases); 30 command cases; formulas ("sum above") explicitly not implemented — needs sheet state. | S–M |
| W4-6 | Hands-free continuous dictation (tap once, talk until stop) | CODE-COMPLETE — `capture/session.py`; segments on 0.8 s pauses, stop() flushes; needs M1 live source + real Silero VAD (EnergyVAD is test-only). | S |
| W4-7 | Custom prompt modes (user-written cleanup instructions per mode) | DONE — `features/modes.py`; "ShopMartify" default mode; deterministic rules only (prices $X.XX, sentence cap, formal); TinyLLMCleanup is a documented slot raising NotImplementedError until the offline tiny-LLM tier (orig. #7) lands. | S–M |
| W4-8 | Spelling alphabet (letter words, Bengali table too) | DONE — `features/spelling.py`; NATO + Bengali tables; "spell ShopMartify" + "বানান করে …" verified; learned words feed the dictionary. | S |
| W4-9 | Local meeting / call notes (loopback + mic, on-device, no bot/cloud) | CODE-COMPLETE except Windows loopback — `capture/notes.py`; record/transcribe/extractive summary/.md verified via file doubles; WASAPI loopback capture is Windows-only, import-guarded, untestable here. Tray action wired; without a live source it says so plainly (M1). | M |
| W4-10 | Dictation Box for stubborn fields (floating editor + Transfer/paste) | DONE — `ui/dictation_box.py`; opens when safe_type() reports blocked-elevated; Transfer → paste_text; tests 6/6 offscreen. | S |

Wave 4 wiring (coordinator): `ui/config.py` (19 new fields, validated),
`main.py::process_transcript` pipeline (spreadsheet → spelling →
hotwords → screen-context → mode rules → translate), faster-whisper
`hotwords` from the dictionary (factory), quiet-mode gain on file
transcription, DictationBox fallback, Settings controls for translate /
dictation / quiet / screen-context, tray "Record meeting notes…" action.
Still needs his PC: live-mic smoke test (M1), real Word/WhatsApp/Excel
checks, MIUI live check, first Windows `both` build.

## Deliberately NOT included
Any paid cloud ASR/LLM; ehzawad whisper-large-v3-turbo-bn-BD
(research-only licence — do not ship); Parakeet as a Bengali engine
(no Bengali); SenseVoice/FunASR as a Bengali engine until verified.

## Parallel with model work
The model track (V6 long-audio, then acceptance) and this app track
run in parallel. When a model passes acceptance, the swap is per
language, config-only, no code change: Bengali → re-convert the new
model to CTranslate2 and point config `qwen_model_path` at the new dir
(leave `bengali_engine: "qwen"`); English → point config
`english_model_path` at the new dir (leave `english_engine:
"distil"`). `model_path` (the V5 placeholder) is only the fallback
when a selected engine cannot load — it is never the swap target.
Then re-run `test_e2e.py` + `test_e2e_new_engines.py` + the
acceptance eval.
