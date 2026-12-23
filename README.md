# Talkvia — Voice Typing & Grammar Checker (Windows)

Talkvia is the product name (owner, 2026-12-23; formerly Lingvox, before that Bolun). Internal file names (VoiceKeyboard.exe, release zip assets, install/config folders) keep the old name so existing users' settings, models, installer and updater paths stay stable — no migration needed.

Speak Bengali (or English); the app types at the cursor in any Windows
app. Default Bengali output is SutonnyMJ; browsers always get Unicode.
Free-only, zero budget. Status 2026-11-28: **skeleton runs end-to-end
on this Linux VM** (audio file → text → conversion → simulated typing).
Live mic capture is Milestone 1. **Engines wired 2026-11-28: Bengali →
Qwen3-ASR-0.6B-Bengali (verified: 18.42% WER on the 5 sentences,
byte-identical to its acceptance eval); English → OmiKhan
Whisper-medium (wired but NOT verified — it transliterates English
into Bengali script, so English has no working engine yet).**
The V5 placeholder stays the fallback for both.

## Layout

| Path | What |
|---|---|
| `main.py` | Entry point (tray app) |
| `ui/` | Tray, settings, review-before-type, config |
| `engine/` | Qwen Bengali engine (`qwen_engine.py`), faster-whisper engine (`engine.py`), per-language factory (`factory.py`), V5 placeholder (`ct2-model/`), OmiKhan CT2 int8 (`ct2-omikhan-medium/`) |
| `vk_typing/` | Typing at cursor + SutonnyMJ/Unicode fonts + target detection |
| `phone/` | Phone-as-mic relay prototype + design doc |
| `packaging/` | PyInstaller spec, Windows build scripts, pinned requirements |
| `ARCHITECTURE.md` | Stack decisions with measured evidence |
| `BUILD-ORDER.md` | The 15 approved features in build order + Milestone 1 |
| `test_e2e.py` | Merge test (audio file → text → convert → type, V5 placeholder) |
| `test_e2e_new_engines.py` | New-engines test (Qwen bn + OmiKhan en/bn + factory/fallback) |
| `requirements.txt` | Unified dev requirements (versions verified on this VM) |

## Run the checks on this VM

```bash
cd ~/workspace/goals/goal/app
~/whisper-venv/bin/python test_e2e.py            # 11/11 — full pipeline (V5)
~/workspace/goals/goal/hidden_files/data/cv-bn/ready-models/venv-qwen/bin/python test_e2e_new_engines.py  # 19/21 — new engines (2 fails = English-script finding)
QT_QPA_PLATFORM=offscreen ./venv/bin/python -m ui.self_test   # 29/29
.venv/bin/python -m vk_typing.test_typing        # 19/20 (1 known lib limit)
QT_QPA_PLATFORM=offscreen timeout 6 ./venv/bin/python main.py  # tray starts
```

## Model swap (config only — no code change)

Engine selection is per language in Settings / config JSON:
- Bengali → `bengali_engine` (`qwen` | `whisper`) + `qwen_model_path`
  (a Qwen3-ASR directory). Default: Qwen.
- English → `english_engine` (`omikhan` | `whisper`) +
  `english_model_path` (a CTranslate2 directory, e.g. OmiKhan).
  Default: OmiKhan (wired, but see the English limitation below).
- `model_path` is the V5 placeholder, used only when the selected
  engine cannot load (fallback, logged — never a crash).
- A new Whisper model: convert it to CTranslate2
  (`ct2-transformers-converter`, see `engine/ENGINE.md`), point the
  matching `*_model_path` at the new directory, re-run the tests.
  A new Qwen model: point `qwen_model_path` at its directory.
  **av must be ==16.1.0** — 19.0.2 breaks faster-whisper 1.2.1.

## Build on Windows

See `packaging/PACKAGING.md` — one-command `build-windows.bat`.
No Windows build has been run yet (PyInstaller cannot cross-compile).
His PC CPU/RAM is UNKNOWN — do not assume it; the first Windows build
and smoke test are Milestone 1 work.

## Known limitations

- **English has no working engine yet (measured 2026-11-28):**
  OmiKhan Whisper-medium hears English words but writes them in
  Bengali script ("মিটিং ইজ নাইন..."), confirmed on both inference
  paths. English typing needs a stock Whisper model (follow-up).
  Bengali works: Qwen 18.42% WER on the 5 sentences.
- **Qwen is slow on this VM** (29 s audio took 104–160 s, RTF 3.6–5.5);
  PC speed is UNKNOWN until measured on Mim's PC.
- Home-trained placeholder model is known-poor (76–79% WER, stops
  early) — the pipeline is proven, the accuracy is not. V6 long-audio
  run is queued.
- Mic capture + VAD not built yet (Milestone 1).
- Sentence 3 reverse conversion fails (library limitation, see
  `vk_typing/TYPING.md`) — typing path unaffected.
- Windows-only paths (real keystrokes, tray, hotkey) unverified on a PC.
- Phone-over-internet unverified live (prototype proves the relay).
