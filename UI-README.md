# VoiceKeyboard — Tray UI + Settings (Track 1)

System-tray app for the Windows voice-typing keyboard (v1: Bengali + English).
User speaks → AI transcribes → transcript is **reviewed and edited first** →
text is typed at the cursor.

## Files

| File | What it is |
|---|---|
| `app/main.py` | Entry point. Creates the tray, wires signals, lazy-loads Engine/Typer, registers the hotkey. Run: `venv/bin/python main.py` (on Windows: `python main.py`). |
| `app/ui/config.py` | JSON config, pure Python (no Qt). Defaults, validation, safe load (corrupt file → defaults). |
| `app/ui/tray.py` | `TrayApp`: system-tray icon + menu (Start/Stop dictation, font toggle, Settings, Quit) and the status indicator (idle / listening / typing / error). |
| `app/ui/settings.py` | `SettingsWindow`: model path (file picker), language, font, engine, hotkey, VAD auto-stop, phone mic. Save writes config to disk. |
| `app/ui/review.py` | `ReviewDialog`: editable transcript box shown **before** typing, with Type and Discard buttons. Manual edit is a hard requirement and works. |
| `app/ui/self_test.py` | Headless self-test: config round-trip + offscreen window creation + main.py wiring. |
| `app/venv/` | Python venv with PySide6 6.12.0 (free, LGPL). Created on this VM because system pip is PEP 668-blocked. On Windows, install with `pip install PySide6`. |

## Config

JSON, fields: `model_path`, `language` (`bn`/`en`/`auto`), `font_mode`
(`auto`/`sutonnymj`/`unicode`), `engine` (`offline`/`online`),
`hotkey` (default `Ctrl+Alt+V`), `vad_auto_stop`, `phone_mic_enabled`.

- Windows: `%APPDATA%/VoiceKeyboard/config.json`
- Linux: `~/.config/voice-keyboard/config.json`
- Tests: override with env var `VOICE_KEYBOARD_CONFIG_PATH`.

## Status indicator

The tray icon is a coloured dot + tooltip:

| Status | Colour | Tooltip |
|---|---|---|
| idle | grey | VoiceKeyboard — Idle |
| listening | green | VoiceKeyboard — Listening… |
| typing | blue | VoiceKeyboard — Typing… |
| error | red | VoiceKeyboard — Error: … |

## Flow

1. Tray menu → Start dictation (or hotkey `Ctrl+Alt+V`, or tray-icon click).
   Status → listening.
2. Audio track records, Engine transcribes (parallel tracks).
3. `on_transcript_ready(text, tray)` opens the review dialog.
4. User edits if needed → **Type** (converts for target, types at cursor)
   or **Discard** (text dropped, nothing typed).
5. Status → idle. Settings… opens the settings window; Quit exits.

## Contracts wired against (parallel tracks)

- **Engine** — `__init__(model_path, device="cpu", compute_type="int8")`,
  `transcribe_file(wav_path) -> str`,
  `transcribe_bytes(pcm16_bytes, sample_rate=16000) -> str`.
  Status 2026-11-27: **landed** — `app/engine/engine.py` exists and matches
  the contract exactly (verified by signature inspection in the self-test).
  `main.py` imports it normally; on this VM `get_engine()` still returns
  `None` gracefully because no `model_path` is configured and
  `faster-whisper` is not installed in this venv — that is the intended
  fallback, not a failure. On the Windows PC, set `model_path` in Settings
  to the `ct2-model` directory and install the engine track's requirements.
- **Typer** — landed as module functions in `app/vk_typing/`:
  `type_text(text)`, `paste_text(text)`, `convert_for_target(text, target)`.
  `main.py` wraps them in a small adapter exposing the same three methods.
  On Linux the Typer track simulates typing (no GUI target here);
  on Windows it types for real via pynput. Its font conversion needs
  `legacy-font-converter`, which is **not installed in this venv** —
  conversion currently falls back to identity (Unicode passthrough).

## Known gotcha — the `typing` name collision (FIXED on merge 2026-11-27)

The Typer track's package was originally named `typing/` (`app/typing/`).
That shadowed the **stdlib** `typing` module whenever `app/` was on
`sys.path`, and PySide6/shiboken imports stdlib `typing` at load time —
a plain `import PySide6` after `app/` was on the path crashed with
`ImportError: cannot import name 'TypeVar' from 'typing'`.

**Fix (merge, 2026-11-27): the package was renamed `typing/` →
`vk_typing/`.** `main.py` and `ui/self_test.py` now import it normally;
the sys.path-strip + file-path loading workaround is gone. Do not name
any future package `typing`, `email`, `json`, or any other stdlib module.

## Verification (this VM, 2026-11-27)

```bash
cd ~/workspace/goals/goal/app
QT_QPA_PLATFORM=offscreen ./venv/bin/python -m ui.self_test
```

Result 2026-11-27: **29 passed, 0 failed** — config save/load round-trip
(incl. corrupt-file fallback and bad-value rejection), offscreen
`QApplication` creation, `TrayApp` with all four statuses, Start/Stop +
font-toggle signals, `SettingsWindow` edit → save → reload,
`ReviewDialog` Type (edited text) and Discard signals, and `main.py`
lazy wiring (`get_engine()` → graceful `None` with no model path,
`engine.py` loads and matches the contract signature,
`get_typer()` → working adapter, `convert_for_target` returns str).

Also verified: `QT_QPA_PLATFORM=offscreen timeout 6 ./venv/bin/python
main.py` starts the real tray app — logs `VoiceKeyboard tray running.
Status: idle.` and stays running until killed by the timeout
(exit 124 = was alive; the `keyboard`-not-installed hotkey warning and a
harmless offscreen `systemTrayWindowChanged` Qt notice are expected).

System note: PySide6 needed `libEGL.so.1` (plus `libGL`, `libdbus`),
installed via `sudo apt-get install libegl1 libgl1 libdbus-1-3`
after an `apt-get update`. On the Windows target PC this is not needed —
Qt ships its own DLLs.

## What is placeholder / stub

- `main.py` dictation start/stop: tray state + logging only. **Audio
  capture is the audio track's job** — on stop it must call
  `on_transcript_ready(text, tray)`.
- `get_engine()`: real loader, verified against the landed `engine.py`.
  Returns `None` until a `model_path` is configured **and**
  `faster-whisper` is installed (engine track's dependency, not installed
  in this UI venv — only `numpy`, needed to import `engine.py`, was added).
- Hotkey: needs the free `keyboard` package (`pip install keyboard`).
  Without it, the tray menu is the only start/stop path (logged, not fatal).
  On some Windows setups `keyboard` needs admin rights to register a
  global hotkey.
- Tray icon is a drawn coloured dot (no custom icon file yet).
- Not verified here: real Windows tray behaviour, real global hotkey,
  real typing into a Windows app — this VM is headless Linux, so those
  need verification on Mim's PC.
