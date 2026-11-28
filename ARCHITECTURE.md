# Voice-typing keyboard — architecture + stack decisions

Date: 2026-11-27 (merge day). Status: **skeleton runs end-to-end on this VM**
(audio file → text → font conversion → simulated typing). **Milestone 1
(live mic capture + Silero VAD) is BUILT 2026-11-28** — see §2/§6; the
Windows smoke test on Mim's PC is still owed (no mic on this VM).
Windows-only paths are NOT verified on a real PC (flagged UNKNOWN wherever that matters).

**2026-11-28 update — ready-made engines wired in:** Qwen3-ASR-0.6B-Bengali
is now the Bengali engine (verified end-to-end, see §3); Distil-Whisper
distil-small.en is now the English engine (verified end-to-end
2026-11-28: two English samples, WER 18.18% / 15.00%, Latin script).
OmiKhan Whisper-medium was wired as the English engine first but does
NOT verify as English (it transliterates English into Bengali script —
see §3) and was replaced by Distil. Test: `test_e2e_new_engines.py`
**26/26**. The V5 placeholder stays the fallback for both languages.

## 1. What the app is

Windows PC app, v1 Bengali + English only, zero budget. The user speaks;
the app types at the cursor in any Windows app. Default Bengali output is
SutonnyMJ; browsers always get Unicode; one-tap toggle overrides. Text is
reviewed/edited before it types. Phone works as the microphone over the
internet (no same-WiFi). Online primary with automatic offline fallback; the offline engines are
the default in this skeleton because they are what runs here with no
services. Engine selection is per language, config-only (see §3):
Bengali → Qwen3-ASR, English → Distil-Whisper distil-small.en
(verified — see §3), and the V5 placeholder stays the fallback
for both until the selected engine verifies.

## 2. Pipeline

```
mic / audio file / phone stream
        │  (mic + VAD: MILESTONE 1 — built 2026-11-28, see §6)
        ▼
  audio capture (sounddevice, Silero VAD auto-stop)      [M1]
        │  PCM16 16 kHz chunks
        ▼
  factory.build_engine(config, language) — per-language pick:
    Bengali → QwenEngine (transformers, Qwen3-ASR-0.6B-Bengali)
    English → Engine (faster-whisper, Distil-Whisper distil-small.en CT2)
    either fails → V5 placeholder Engine (fallback, logged)
        │  raw Unicode transcript
        ▼
  cleanup (rule-based now: filler strip, spacing; tiny-LLM later — F7)
        │
        ▼
  ReviewDialog (user edits, Type / Discard)              [built]
        │
        ▼
  convert_for_target (desktop → SutonnyMJ, browser → Unicode) [built]
        │
        ▼
  type_text / paste_text at the cursor                    [built]
```

Module map (`~/workspace/goals/goal/app/`):

| Path | What it is | State |
|---|---|---|
| `main.py` | Entry point: tray → engine → review → typer; lazy imports, graceful fallback | Runs offscreen (verified); M1: start/stop wired to live mic + VAD (2026-11-28) |
| `capture/` | `mic.py` (MicAudioSource, GainAudioSource, PushToTalkRecorder), `session.py`, `notes.py`, `quiet_mode.py`, `models/silero_vad.onnx` (VAD model, MIT), `test_m1.py` **22/22** | M1 built 2026-11-28; Windows smoke test still owed |
| `ui/` | `config.py` (JSON config), `tray.py`, `settings.py`, `review.py`, `self_test.py` | Done, 46/46 checks |
| `engine/` | `engine.py` (`Engine`), `qwen_engine.py` (`QwenEngine`), `factory.py` (`build_engine`), `ct2-model/` (V5 placeholder), `ct2-omikhan-medium/` (OmiKhan CT2 int8), `ct2-distil-small-en/` (Distil-Whisper CT2), `ENGINE.md`, `requirements-*.txt`, `new-engines-e2e-20261128.json` | Done, e2e verified (see §3) |
| `vk_typing/` | `typer.py`, `fonts.py`, `target.py`, `test_typing.py` | Done, 19/20 (see §6) |
| `phone/` | `relay_server.py`, `test_client.py`, `PHONE-MIC.md` | Prototype verified |
| `packaging/` | `app.spec`, `build-windows.bat/.ps1`, `requirements*.txt`, `PACKAGING.md` | Written, not built |
| `test_e2e.py` | Merge test: file → text → convert → type (V5 placeholder) | **11/11 PASS** |
| `test_e2e_new_engines.py` | New-engines test: Qwen bn + Distil en (2 samples) + OmiKhan bn + factory/fallback | **26/26 PASS** |

## 3. Stack decisions (with measured evidence)

### Engines: tiered, per language — DECIDED 2026-11-28
Both ready-made models passed Mim's acceptance harness first (evals in
`../hidden_files/data/cv-bn/ready-models/`), then were wired in and
verified end-to-end through the app (`test_e2e_new_engines.py`, results
in `engine/new-engines-e2e-20261128.json`). Selection is config-only
(`engine/factory.py` + `ui/config.py`): Bengali → Qwen, English →
Distil-Whisper; either failing to load falls back to the V5 placeholder with
a log warning, never a crash.

| Engine | Role | Acceptance (eval) | App e2e (2026-11-28) | Verdict |
|---|---|---|---|---|
| **Qwen3-ASR-0.6B-Bengali** (transformers ≥5.13, bf16, 1.5 GB) | Bengali | sentences **18.42%**, val40 **10.99%**, no early stop | transcript **byte-identical to the eval**, WER 18.42%; file + bytes paths identical; font → type works | **VERIFIED — the Bengali engine** |
| **Distil-Whisper distil-small.en** (faster-whisper CT2, 332 MB) | English | — (stock model, no Bengali eval) | 2 English samples, WER **18.18%** / **15.00%**, Latin script, RTF 0.58–0.70 | **VERIFIED — the English engine** |
| OmiKhan Whisper-medium (faster-whisper CT2 int8, 743 MB) | English (first attempt) | sentences 23.68%, val40 11.55% (Bengali audio) | English sample → Bengali-script transliteration, WER **100%** vs Latin reference | **FAILS as English — replaced by Distil 2026-11-28** |
| OmiKhan Whisper-medium (same CT2) | Bengali (bonus check) | — | 5 sentences **10.53%** (beats its own fp32 greedy eval 23.68% — beam search vs greedy; 38-word sample, see note) | Strong Bengali backup; see note below |
| V5 merged LoRA (faster-whisper CT2 int8) | Fallback | 76.32% / 13.24%, stops early | — | Fallback only |

**Qwen speed (this VM, 1.5-core CPU):** load 23–42 s (bf16); 29 s audio
took 104 s (eval), 104 s (e2e run 1, bytes path) and 160 s (e2e run 2,
file path) — RTF 3.6–5.5, varies run to run on this shared VM. Slower
than faster-whisper, but the accuracy gap (18% vs 76% WER) is what
matters for a typing app — a wrong transcript typed fast is still
wrong. **PC speed is UNKNOWN until measured on Mim's PC.** The Qwen
path needs torch + transformers ≥5.13 (`engine/requirements-qwen.txt`);
the faster-whisper path stays torch-free.

**Qwen usage (copied from the eval, `eval_qwen.py`):** chat template
with the assistant prefix `language Bengali<asr_text>`, greedy generate,
budget ~30 tokens/second of audio (min 128 + 64 margin — a small fixed
budget silently truncates). `QwenEngine.transcribe_bytes` writes raw
PCM unchanged when the input is already 16 kHz mono — a float32
round-trip loses 1 LSB and flips greedy tokens (proven: "49 টা" became
"45 টা", "করো না" became "কোরো না"); non-16 kHz input is resampled.

**OmiKhan English — the measured failure (do not assume otherwise):**
English audio ("The meeting is at nine tomorrow morning...") comes out
as near-perfect phonetic Bengali script: "মিটিং ইজ নাইন টোমারো মর্নিং
প্লিজ ডু না বি লেট...". Confirmed on BOTH paths — faster-whisper int8
(here) AND transformers fp32 with `language="english"` (script
`engine/check_omikhan_english_transformers.py`). The fine-tuned model
hears English words but writes Bengali script; it cannot be the English
typing engine. **Fixed 2026-11-28: Distil-Whisper distil-small.en**
(`Systran/faster-distil-whisper-small.en`, official faster-whisper CT2
distribution of the stock Distil model, 332 MB) wired as the English
engine via the same config-only factory path (`english_engine:
"distil"`, `english_model_path` → `engine/ct2-distil-small-en/`) and
verified on two independent English samples: WER 18.18% / 15.00%,
Latin script, RTF 0.58–0.70. The residual WER is number formatting
("9" vs "nine", "49" vs "forty nine", "$45" vs "forty five dollars") —
every word is correct. An initial-prompt bias toward Latin script was
NOT tried (no longer needed).

**OmiKhan-Bengali note (10.53% vs Qwen 18.42% on the 5 sentences):**
on this one 38-word file, OmiKhan via int8 beam search beat Qwen.
Do NOT read this as "OmiKhan is the better Bengali engine": the
acceptance evals used identical greedy fp32 methodology (Qwen 18.42% /
val40 10.99% vs OmiKhan 23.68% / 11.55%), the val40 gap is small, and
38 words is a tiny sample. The val40 re-check via the int8 path is
now done (2026-11-28, `engine/omikhan-val40-20261128.json`):
**12.68%** — worse than base (10.14%) by 2.54 pts and worse than Qwen
(10.99%), but better than the V5 fallback (13.24%) and Phase 2
(14.65%). 20/40 clips perfect, 0 empty; the worst clips are short
refs where one missed word costs 0.75–1.00 WER. So OmiKhan is NOT a
Qwen replacement, but it IS the best available fallback behind Qwen.
The wired decision stands: Bengali → Qwen.

**Dependency lesson (2026-11-28):** a fresh `pip install
faster-whisper` pulled **av 19.0.2**, which breaks faster-whisper
1.2.1 (`av.open()` dropped the `metadata_errors` kwarg). The app pins
**av==16.1.0** (verified in whisper-venv); venv-qwen was downgraded to
match. This confirms the pin-discrepancy warning already in §5.

### Engine (Whisper path): faster-whisper (CTranslate2 int8, CPU) — DECIDED
Measured on this VM (4 vCPU, ~8 GB RAM, 29.07 s test audio, 2026-11-27):

| | faster-whisper int8 | transformers float32 |
|---|---|---|
| Load | 1.15–2.76 s | 2.37 s |
| Transcribe | **14.4–18.4 s (RTF ~0.5–0.6)** | 78–167 s (RTF 2.7–5.7) |
| Model size | 238 MB (int8) | 967 MB |
| Runtime needs torch? | No | Yes |

Quality is a tie — both transcribe the same broken placeholder model
(WER 76–79%, stops early mid-sentence-3). The decision is on speed +
size + no-torch runtime. Transformers stays as the fallback build flag
in `packaging/app.spec` (`BUILD_ENGINE=transformers`).

### Placeholder model — V5 merged LoRA (NOT a passing model, now the fallback)
`engine/ct2-model/` is the Phase-3 Kaggle V5 model converted to
CTranslate2 int8 (`ct2-transformers-converter`, run from the chatterbox
venv — the whisper venv has no torch so the converter fails there).
Source dir `phase3-kaggle-v5/phase3/final/` was only read, never written
(sizes/mtimes re-verified on merge day). The model is known-poor:
76.32% WER on the 5 sentences, val40 13.24%, stops early. **Swap =
re-convert the new model + point config `model_path` at the new dir.
No code change.** `Engine.__init__` takes `model_path` from config
only; no path is hardcoded anywhere in the app. Since 2026-11-28 the
V5 model is the FALLBACK behind Qwen (Bengali) and Distil-Whisper (English):
`factory.build_engine` uses it only when the selected engine cannot
load, and logs the fallback.

### UI: PySide6 (Qt) tray app
Free, verified headless on this VM (offscreen `QApplication`, 46/46
checks: config round-trip incl. corrupt-file fallback, all 4 tray
statuses, Start/Stop + font-toggle signals, settings save/reload,
review Type/Discard with edited text). Tray icon is a drawn coloured
dot — no custom icon file yet. Global hotkey uses the free `keyboard`
package when present; tray menu always works without it.

### Typing: pynput + clipboard fallback
Windows path is real code (`Controller().type()`, `win32clipboard` +
Ctrl+V). Linux branch simulates (no GUI target here). Foreground-app
detection via pywin32 on Windows; stub on Linux.

### Fonts: legacy-font-converter 0.1.3
Verified on the 5 test sentences: forward leg (Unicode → SutonnyMJ)
correct for all 5; round-trip 4/5 (see §6). Rule: desktop apps →
SutonnyMJ, any browser → Unicode always; one-tap toggle overrides.
Browser field-level detection is NOT possible from a desktop app
(needs a browser extension, later) — so the rule is app-level only,
exactly as the requirement states.

### Phone mic: WebSocket relay prototype now, WebRTC+TURN for production
Prototype verified on this VM: test wav streamed in 20 ms chunks,
server received all 465,176 samples (29.073 s), PCM byte-identical
(SHA-256 match), wrong pairing code rejected (4001), real-time pacing
29.08 s wall for 29.073 s audio, no loss/drift. Production path
(design in `phone/PHONE-MIC.md`): WebRTC + TURN always (one code path
for LAN + mobile data), Cloudflare TURN free tier primary + coturn on
his VPS as fallback, QR pairing with single-use 6-digit code. The
Android companion app is spec-only (no Android SDK on this VM).

### Packaging: PyInstaller, `both` (combined) default — FIXED 2026-11-28
`packaging/app.spec` (`BUILD_ENGINE` flag), one-command
`build-windows.bat` / `.ps1`, pinned requirements. The spec used to
bundle exactly ONE engine and EXCLUDE the other, so the tiered setup
(Qwen Bengali + Distil English) could never be built as one .exe. The
2026-11-28 universality audit fixed it: `BUILD_ENGINE=both` is now the
default — both engines' hidden imports, no mutual excludes, plus the
phone-as-mic path (aiortc 1.17.0 + websockets, on the shared av==16.1.0
pin — bit-identical to av 19.0.2 on the WebRTC codec path,
`phone/VERIFICATION-2026-11-28.md` §4). Single-engine builds are kept
for small/diagnostic builds. Two more latent breaks found by the same
audit and fixed: the old `transformers==5.2.0` pin has NO `qwen3_asr`
module (404 on tag v5.2.0), so the old transformers build could never
load the Bengali engine — now 5.24.1, the eval version; and the old
spec EXCLUDED `av` from the transformers build while `QwenEngine`
imports it for non-wav decode. Size estimates (unmeasured until first
Windows build): `both` ~3.3–3.6 GB, faster-whisper ~0.9–1.1 GB,
transformers ~2.7–3.0 GB (all incl. models). VC++ Redist
normally NOT needed (PyInstaller bundles `vcruntime140.dll`).
Unsigned build → SmartScreen warning is expected. **No Windows .exe
was built or tested here** — PyInstaller cannot cross-compile.
Windows on ARM (ARM64) is NOT supported: ctranslate2, torch and av
publish no `win_arm64` wheels (checked 2026-11-28, PyPI metadata);
x64 only. The app runs as a normal user (no admin): config in
`%APPDATA%/VoiceKeyboard/config.json`, hotkey failure is tray-only
mode, logged never fatal. SutonnyMJ font is checked on first run and
warns if missing; it is NOT bundled (proprietary Bijoy font, no
redistribution licence) — the user installs it once, per-user.

## 4. Contracts (the seams the tracks built to)

- `Engine(model_path, device="cpu", compute_type="int8", language="bn")`,
  `transcribe_file(wav_path) -> str`,
  `transcribe_bytes(pcm16_bytes, sample_rate=16000) -> str`
- `QwenEngine(model_path, language="Bengali")` — same two methods
- `factory.build_engine(config, language=None)` — per-language pick
  (Bengali → Qwen, English → Distil-Whisper CT2, fallback → V5); see §3
- `type_text(text) -> None`, `paste_text(text) -> None`,
  `convert_for_target(text, target) -> str` (target `"desktop"|"browser"`)
- Config JSON: `model_path` (V5 fallback), `qwen_model_path`,
  `english_model_path` (CT2 dir), `bengali_engine` (`qwen`|`whisper`),
  `english_engine` (`distil`|`omikhan` legacy|`whisper`), `language` (bn/en/auto),
  `font_mode` (auto/sutonnymj/unicode), `engine` (offline/online),
  `hotkey` (default Ctrl+Alt+V), `vad_auto_stop`, `phone_mic_enabled`;
  Windows `%APPDATA%/VoiceKeyboard/config.json`,
  Linux `~/.config/voice-keyboard/config.json`
- Audio contract for Milestone 1: mic/VAD delivers PCM16 16 kHz mono
  chunks to `Engine.transcribe_bytes`; on stop, the recorded audio goes
  through `main.on_transcript_ready(text, tray)`.

## 5. Dev venvs on this VM (messy, documented honestly)

Three per-track venvs plus the two pre-existing ones:

| Venv | Holds | Used by |
|---|---|---|
| `~/whisper-venv` | faster-whisper 1.2.1, ctranslate2 4.8.3, av 16.1.0, numpy 2.5.4, legacy-font-converter 0.1.3 (added on merge) | engine + `test_e2e.py` |
| `app/venv` | PySide6 6.12.0, numpy 2.5.5 | UI self-test, `main.py` smoke |
| `app/.venv` | legacy-font-converter 0.1.3, pynput 1.8.2 | vk_typing self-test |
| `app/phone/.venv` | websockets 17.4 | phone relay test |
| chatterbox venv | torch 2.6.0, transformers 5.2.0 | CT2 conversion only |
| `ready-models/venv-qwen` | torch 2.15.0+cpu, transformers 5.24.1, soundfile, jiwer; faster-whisper 1.2.1 + legacy-font-converter 0.1.3 (added 2026-11-28), **av 16.1.0** (downgraded from 19.0.2 — see §3) | Qwen engine + `test_e2e_new_engines.py` |

`app/requirements.txt` pins the versions verified running here.
Pin discrepancies RECONCILED 2026-11-28 (universality audit):
**av is 16.1.0 everywhere now** — the old packaging pin (19.0.2)
broke faster-whisper 1.2.1 (proven 2026-11-28, see §3) and is fixed
in `packaging/requirements-faster-whisper.txt`; aiortc 1.17.0 runs on
16.1.0, so one venv serves both engines. **transformers is 5.24.1**
in packaging now (was 5.2.0, which lacks `qwen3_asr` entirely) and
**torch is 2.15.0+cpu** (was 2.9.1+cpu) — the exact pair the Qwen
eval and the 26/26 e2e test ran on. **tokenizers is 0.23.3**
everywhere (was 0.22.2 in packaging): transformers 5.24.1 requires
>=0.23.1,<0.24.0, and faster-whisper accepts >=0.13,<1. numpy 2.5.5
in packaging vs 2.5.4 in `engine/requirements-engine.txt` remains a
minor unreconciled difference (both satisfy every consumer); the
packaging value (2.5.5) is the one the combined build uses.

## 6. Known limitations (do not hide these)

1. **No home-trained model has passed acceptance.** The placeholder
   fails the bar (76.32% sentences, 13.24% val40, stops early). The
   skeleton proves the pipeline, not the accuracy. V6 (long-audio) is
   queued on Kaggle. The READY-MADE Qwen engine passes the bar
   (18.42% / 10.99%) and is the wired Bengali engine — the app no
   longer waits on V6 to be usable in Bengali.
2. **English engine is fixed (2026-11-28).** OmiKhan Whisper-medium
   hears English words but writes them in Bengali script on both
   inference paths; it was replaced by stock Distil-Whisper
   distil-small.en, verified on two English samples (WER 18.18% /
   15.00%, Latin script). The V5 fallback is Bengali only.
3. **Qwen on this VM is slow and the timing varies:** 29 s of audio
   took 104–160 s across runs (RTF 3.6–5.5) on this shared 1.5-core
   VM. PC speed is UNKNOWN until measured on Mim's PC — do not quote
   VM timings as the product experience.
4. **Mic capture + VAD built, smoke test owed (M1, 2026-11-28).**
   `MicAudioSource` + real Silero VAD + `PushToTalkRecorder` are
   built and verified on real audio (`capture/test_m1.py` 22/22);
   `main.py` start/stop is wired end-to-end. What is NOT verified:
   a real microphone on a real PC — this VM has no mic / PortAudio,
   so the Windows smoke test (dictate the 5 sentences into Notepad)
   still needs Mim's PC. No audio >30 s tested live (the VAD +
   recorder handle long input by design: 120 s max-duration guard).
5. **Sentence 3 reverse conversion fails** (library limitation, not a
   code bug): `to_unicode()` cannot tell Latin text from SutonnyMJ
   codes — `to_unicode("Hello")` returns Bengali gibberish. Impact:
   none on the typing path (forward leg only); only affects converting
   legacy text containing English words back to Unicode. Documented
   in `vk_typing/TYPING.md`.
6. **Windows paths unverified on a real PC**: real keystrokes, real
   pywin32 foreground detection, SutonnyMJ rendering in a SutonnyMJ
   font, tray behaviour, hotkey registration, first-launch load time,
   his PC CPU/RAM (UNKNOWN — do not invent). **ARM64 is KNOWN
   unsupported** (ctranslate2/torch/av have no win_arm64 wheels);
   x64 only. The combined (`both`) build has never been built or run
   on Windows — spec + pins verified as far as Linux allows only.
7. **Phone over the internet unverified live**: relay prototype proves
   the PCM ingest contract on this VM; a real phone on mobile data
   through Cloudflare TURN is untested (needs his phone + account).
8. **Cleanup is rule-based only** (no LLM yet); Bengali cleanup quality
   of tiny LLMs is unproven — validate before shipping (F7).
9. `silero-vad` pulls torch as a hard dep — using it for VAD would
   erase the faster-whisper build's no-torch size advantage; use raw
   onnxruntime instead (noted in packaging).
10. No app icon yet (`app.ico` missing); hotkey inactive without the
   `keyboard` package (tray menu still works).

## 7. Merge fixes applied 2026-11-27

- **`typing/` → `vk_typing/` rename.** The package name shadowed
  stdlib `typing` whenever `app/` was on `sys.path` and crashed
  PySide6/shiboken (`ImportError: cannot import name 'TypeVar'`).
  `main.py` and `ui/self_test.py` now import it normally; the
  sys.path-strip + file-path loading workaround is gone. Rule: never
  name a package after a stdlib module.
- **`test_e2e.py` bug found and fixed during the merge:** the first
  version stripped a fixed 44-byte WAV header; the test file's header
  is 78 bytes, so 34 junk bytes shifted the transcript. The test now
  reads PCM frames via the `wave` module. File and bytes paths then
  return byte-identical text.
- `legacy-font-converter==0.1.3` installed into `~/whisper-venv` so
  the e2e test runs in one venv.
- V5 source model dir re-verified untouched (sizes/mtimes unchanged).

## 8. Fixes applied 2026-11-28 (ready-made engines wiring)

- **Qwen `transcribe_bytes` must not round-trip through float32.**
  The first version converted int16 → float32 (/32768) → int16
  (*32767); the lost LSB flipped greedy-decode tokens ("49 টা" →
  "45 টা", "করো না" → "কোরো না"). 16 kHz mono input is now written
  raw; only other sample rates go through the float resample path.
  File and bytes paths now return byte-identical text.
- **`av` must be 16.1.0, not 19.0.2.** A fresh pip install pulled av
  19.0.2, whose `av.open()` dropped the `metadata_errors` kwarg that
  faster-whisper 1.2.1 passes — every `transcribe()` crashed.
  venv-qwen was downgraded to av==16.1.0; the pin is now a MUST, not
  a discrepancy to reconcile.
- **OmiKhan English is transliteration, not English.** Found by
  measuring (not assuming): the model hears English words and writes
  them in Bengali script, on both inference paths. Replaced by
  Distil-Whisper as the English engine 2026-11-28. See §3.
