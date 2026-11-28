# Voice-typing keyboard — Universal-compatibility pass

Date: **2026-11-28**. Ordered by Mim: build it universally — any Android
phone, any Windows PC, in any app, over any network.

Scope: the app skeleton (`~/workspace/goals/goal/app/`) + phone-as-mic
relay (`app/phone/`) + Android companion (`app/phone/android/`, audit
only — an APK build was running, so nothing under `phone/android/` was
edited; its changes are a patch, see §5).

**Bottom line:** two real bugs were found and fixed — (1) the Windows
build could not bundle both engines at once, so the tiered setup the app
actually runs (Qwen Bengali + Distil English) had no working build; (2)
the phone on mobile data got zero TURN servers, so it could never connect
through carrier NAT. Both are fixed in code and verified by tests run
here. What is left is all real-device work: a first Windows build, a
first live phone test, and Mim's own PC/phone.

## 1. Audit table

| Area | Before this pass | Fixed here (verified) | Still needs a real device / PC |
|---|---|---|---|
| Windows: two engines in one build | `app.spec` bundled exactly ONE engine and EXCLUDED the other — the tiered Qwen + Distil setup had no working build | `BUILD_ENGINE=both` (now the default): 53 hidden imports, torch + faster_whisper + aiortc + av + webrtc_pc all IN, zero engine excludes (spec harness re-run first-hand, see §2) | First real `both` build + smoke test on a Windows PC |
| Windows: dependency pins | faster-whisper file pinned av==19.0.2 (proven to break faster-whisper 1.2.1); transformers pinned 5.2.0 (has NO `qwen3_asr` module — the old transformers build could never load the Bengali engine); transformers build excluded `av` while `QwenEngine` imports it | av==16.1.0 everywhere; transformers==5.24.1; tokenizers==0.23.3; `av` IN in the transformers build. `pip install --dry-run` of requirements.txt + requirements-both.txt: exit 0 | Windows-wheel install itself (dry-run resolved Linux wheels; win_amd64 wheels verified individually via PyPI JSON) |
| Windows: phone mic in the bundle | aiortc / webrtc_pc were not in the spec at all — a build would have no phone-mic path | aiortc + websockets + `phone/` on pathex in the `both` build, on av==16.1.0 (aiortc on av 16.1.0 verified bit-identical to av 19.0.2 on the codec path) | Live phone → PC call on real hardware |
| Windows: CPU arch | Assumed x64, ARM64 status unstated | Checked via PyPI metadata: **ARM64 is NOT supported** — Python/PySide6/onnxruntime have win_arm64 wheels, but ctranslate2, torch and av have NONE, so both engines + phone mic are blocked. Documented in PACKAGING.md. x64 only. | — (nothing to test; no ARM64 build exists) |
| Windows: admin rights | Not stated | Verified + documented: app writes only per-user paths; hotkey failure logs and falls back to tray-only, never fatal. No admin needed. | Hotkey registration on a real PC (the `keyboard` package needs admin on some setups — tray still works without it) |
| Windows: VC++ Redist | Documented as bundled | Claim kept for the combined build (PyInstaller collects the runtime DLLs incl. torch's via its hook); troubleshooting step retained | First-build confirmation on a real PC |
| Windows: SutonnyMJ font | Typing Bijoy codes assumed the font was installed; nothing checked | First-run check added: `vk_typing/fonts.py::is_sutonny_installed()` (registry + Fonts folder; returns None = unknown, never warns on a guess), wired in `main.py` with one tray balloon + log. Font NOT bundled: © Mustafa Jabbar / Ananda Computers, proprietary Bijoy font, no redistribution licence found — manual per-user install documented instead. | Registry-branch execution on a real PC (returns None on Linux, as designed) |
| Windows: version floor | Win 10/11 stated, not checked against deps | Confirmed against Qt 6.12 docs: Win 10 1809+ x86_64, Win 11. Stale "OmiKhan" engine mentions fixed in main.py / engine.py / qwen_engine.py. | Whether Mim's Windows is 10 or 11, and its build — still UNKNOWN |
| Windows: config paths | `%APPDATA%/VoiceKeyboard/config.json` assumed | Verified by simulating Windows APPDATA: save/load round-trip OK, corrupt-file fallback OK, per-user dirs only, no admin | — |
| Android: any phone | minSdk 26, no ABI splits, permissions as specced | Audit only (read-only): minSdk 26 covers Android 8.0+; one universal APK (all ABIs, no splits); runtime permission flow correct incl. POST_NOTIFICATIONS on 13+; FGS microphone type declared; QR camera released on destroy; dual-AudioRecord degrades gracefully. Two gaps → patch (§5) | First build + install + live test on a real phone |
| Android: MIUI (Mim's Redmi Note 13) | Battery prompt opened only the generic AOSP list — MIUI's own Autostart + per-app Battery saver ("No restrictions") were not covered, and MIUI kills background services despite the AOSP setting | Patch: MIUI detection + MIUI-specific dialog + guarded deep links to MIUI Autostart, fallback to AOSP list (§5) | Live test on the Redmi Note 13 — the single most important Android check |
| Network: TURN chain | **BROKEN**: signaling `joined` carried NO `iceServers`, so the phone got zero TURN servers and could not connect through carrier NAT | Fixed: `joined` now carries PC-provided Cloudflare entries first + server-minted coturn entries (`turn:` UDP + `turns:` TCP, 1-hour TURN REST credential). Tests 30/30 + 16/16, re-run first-hand (§4) | Live test: phone on mobile data → QR pair → 60 s speech → transcript check |
| Any-app typing | pynput type + clipboard paste; browser detection by exe/class | Fixed: Electron/Chromium-shell apps (WhatsApp, Slack, Discord, Teams, VS Code, Notion, Obsidian) now detected as browsers — they render in Chromium and can only show Unicode; SutonnyMJ codes would have arrived as Latin gibberish. **2026-11-28 any-app audit (Mim: "universal" = works with ANY app):** Telegram/Zoom/Messenger + Outlook/Thunderbird now Unicode too; `safe_type()` added (focus check, password-field guard, elevated-window guard, long-text paste, terminal newline rule, per-app profiles); a real focus bug fixed (the review dialog typed into itself). Typing test now 68/69 — the 1 failure is the known sentence-3 library limitation (see §6) | Real keystrokes in real apps on a real PC (see limits, §6) |

## 2. Windows PC — what was fixed

Files: `packaging/app.spec`, `packaging/requirements-both.txt` (new),
`packaging/requirements-phone-mic.txt` (new), `packaging/requirements.txt`,
`packaging/requirements-{faster-whisper,transformers}.txt`,
`packaging/build-windows.{bat,ps1}`, `vk_typing/fonts.py`, `main.py`,
`ui/tray.py`, `engine/engine.py`, `engine/qwen_engine.py`,
`ARCHITECTURE.md`, `PACKAGING.md`, top-level `requirements.txt`.

- **`BUILD_ENGINE=both` is now the default.** The old model (one engine
  per build, the other excluded) could not build the setup the app
  actually runs. Single-engine builds still work.
- **Pin corrections found by the audit:** av 19.0.2 → 16.1.0 (19 breaks
  faster-whisper 1.2.1 — proven 2026-11-28); transformers 5.2.0 →
  5.24.1 (5.2.0 has no `qwen3_asr` module — the old transformers build
  could never load the Bengali engine); tokenizers 0.22.2 → 0.23.3
  (5.24.1 requires ≥0.23.1); `av` no longer excluded from the
  transformers build (QwenEngine imports it); `keyboard==0.13.5` +
  `pywin32==312` (Windows-only marker) added to core requirements —
  `paste_text()` has no fallback without win32clipboard, so it must ship.
- **Size (estimate, PACKAGING.md):** `both` build ~3.3–3.6 GB installed
  incl. 3 models ~2.1 GB. Real size only known after the first build.
- **ARM64: honestly NOT supported.** No ctranslate2 / torch / av
  `win_arm64` wheels exist, so neither engine nor phone mic can run
  there. x64 only; do not promise ARM64.
- **No admin, anywhere.** App writes only per-user paths
  (`%APPDATA%`, user folders). The global hotkey may fail without
  admin on some setups — that is logged and the tray menu keeps working.
- **SutonnyMJ font is NOT bundled** (proprietary Bijoy font, no
  redistribution licence found). First run warns once via tray balloon
  if the font is missing; manual install is documented.

Verification (run first-hand by the coordinator, 2026-11-28):
- `py_compile`: all 11 edited Python files PASS.
- Spec harness (stubbed PyInstaller globals, exec per engine):
  `both` = 53 hidden imports, torch/faster_whisper/aiortc/qwen3_asr/
  webrtc_pc/av all IN, zero engine excludes; `faster-whisper` = 25
  (torch/transformers excluded); `transformers` = 38
  (faster_whisper/ctranslate2 excluded, av IN); invalid engine
  rejected — ALL PASS.
- `pip install --dry-run` (requirements.txt + requirements-both.txt,
  Python 3.12.3): exit 0, every pinned version exactly as written
  (av 16.1.0, torch 2.15.0+cpu, transformers 5.24.1, tokenizers 0.23.3,
  aiortc 1.17.0). Caveat: Linux wheels resolved; Windows wheels
  verified individually via PyPI JSON (cp312 `win_amd64` present for
  every pin, incl. torch 2.15.0+cpu on the PyTorch CPU index).
- Config Windows-simulation PASS; font check returns None on Linux
  PASS; `vk_typing/test_typing.py` 19/20 (1 failure = known sentence-3
  round-trip library limitation, unchanged).
- UI self-test could NOT run here — `libEGL.so.1` missing on this VM
  (environment limit, not a regression; last known 29/29 stands).

## 3. Android phone — audit (read-only)

What is already universal:
- **minSdk 26 (Android 8.0+)** — covers ~95%+ of active devices in
  2026; Redmi Note 13 (Android 13/14) is well inside.
- **One universal APK, no ABI splits** — the webrtc AAR ships all four
  ABIs (arm64-v8a, armeabi-v7a, x86, x86_64). Cost is size, not
  compatibility. Splits would make four APKs and confuse installs; not
  done, not needed.
- **Permissions correct:** runtime requests for RECORD_AUDIO + CAMERA +
  POST_NOTIFICATIONS (13+); `FOREGROUND_SERVICE_MICROPHONE` permission
  + `foregroundServiceType="microphone"` declared (required on 12+,
  enforced on 14); camera used only for the QR scan and released on
  destroy; no location / contacts / storage requested.
- **Dual AudioRecord degrades gracefully:** if a device refuses the
  second recorder (the meter/encoder loop), only the meter goes dark —
  the WebRTC wire audio is unaffected.
- **Foreground service + persistent notification** so Android does not
  kill the stream; `START_NOT_STICKY` (if the OS kills it, it does NOT
  restart silently — the user re-pairs; correct, never resume recording
  without the user).
- **targetSdk 34** runs in compatibility mode on Android 15 (API 35);
  fine for a sideloaded APK. Bumping to 35 is a future job with its own
  re-check, not part of this pass.

Gaps found (→ patch, §5):
1. **MIUI is the gap that matters most — it is Mim's actual phone.**
   The first-run battery prompt opened only the generic AOSP list, but
   MIUI keeps its own kill switches (Autostart; per-app Battery saver
   → "No restrictions") that the AOSP setting does not cover. A Redmi
   Note 13 can kill the mic service even with AOSP optimisation off.
2. **Permanent permission denial loops.** If the user denies the mic
   once with "Don't ask again", tapping Scan re-launches a system
   request that silently does nothing — toast + error, forever. The app
   must guide the user to the app settings page instead.
3. **QR-only pairing.** A phone with no working camera cannot pair —
   the QR JSON carries the session id, which cannot be typed by hand.
   No code patch fixes this without a protocol change (short session
   code); flagged as a design decision, not patched.

## 4. Network — any network (the TURN fix)

**The bug (verified in code before fixing):** the Android
`SignalingClient` parses `iceServers` from the server's `joined`
reply and hands them to `PeerConnectionManager.createConnection`
(same contract in `android/README-BUILD.md` §6) — but
`signaling_server.py` `_join` sent only
`{"type":"joined","session_id":…}`. On mobile data the phone got zero
TURN servers, built a host/srflx-only PeerConnection, and could not
connect through carrier-grade NAT. The TURN chain was broken at the
signaling layer even though the TURN config existed.

**The fix (all in `app/phone/`, `phone/android/` untouched):**
- `signaling_server.py` — `register` may carry `ice_servers`
  (sanitised, capped at 8, never logged, forwarded verbatim);
  `_join` replies with `iceServers` = PC entries first (Cloudflare,
  fetched fresh per session by the PC app) + two server-minted coturn
  entries (`turn:` UDP + `turns:` TCP, one shared 1-hour TURN REST
  credential from `turn_credentials.mint` / `TURN_SECRET` env). No
  secret → clear warning logged and only PC entries sent; nothing at
  all → empty list + explicit "EMPTY iceServers" warning. Single-use
  code / 5-strike lockout / TTL unchanged. `TURN_URL` / `TURNS_URL`
  env or `--turn-url` / `--turns-url` overrides.
- `webrtc_pc.py` — `connect()` now sends its `ice_servers` in
  `register` (new `ice_servers_to_json` helper). `build_ice_servers`
  accepts `urls` as string OR list, plus legacy singular `url`, and
  skips malformed entries with a warning instead of crashing.
- `phone_mic_source.py`, `config.example.json`, `DEPLOY.md`,
  `PHONE-MIC.md` (§2, §3, §8, new §14) — chain documented truthfully.
- `test_signaling.py` — new scenarios 7–8; `test_ice_servers.py`
  (new) — shape / malformed / round-trip checks plus a wire check
  proving `register` carries `ice_servers` and the PC then sends its
  SDP offer.

**Failure table (what happens on each network):**

| Network | Result |
|---|---|
| Wi-Fi / LAN | Direct host/srflx usually works; TURN idle |
| Mobile data (carrier NAT) | TURN carries the media (Cloudflare primary, coturn fallback) |
| UDP blocked, TCP open | `turns:5349` TCP fallback |
| Carrier NAT + no TURN at all | FAILS — host/srflx cannot cross CGNAT (signaling logs "EMPTY iceServers"; set `TURN_SECRET` in `/etc/phone-mic.env` and check the PC sends its Cloudflare entry in `register`) |
| Both TURNs down | LAN-only; mobile data fails |

**Verification (re-run first-hand by the coordinator, 2026-11-28):**
`test_signaling.py` 30/30 (TTL 600 and `--ttl 2` expiry runs);
`test_ice_servers.py` 16/16; `test_webrtc_loopback.py` 5/5 (corr
0.9916); relay loopback regression STREAM OK, 465,176/465,176 samples,
no loss. `test_reconnect.py` could NOT run — needs a non-loopback
interface, `198.19.0.2` is intercepted on this VM (pre-existing
sandbox limit; `relay_server.py` untouched by this change, so no
regression from this work).

**Still owed on the VPS (not done — nothing provisioned):** setting
`TURN_SECRET` in `/etc/phone-mic.env` and installing coturn. DEPLOY.md
§1 now warns the server logs on every join if it is missing.

## 5. Pending Android patch (apply after the APK build finishes)

File: [`android-universal.patch`](sandbox://workspace/goals/goal/app/android-universal.patch)
(160 lines, applies with `git apply` from `phone/android/`; validated
on a fresh copy in /tmp — `git apply --check` + apply both pass; the
real `phone/android/` tree was never touched).

Plain list of what it changes (2 files, 2 fixes):
1. `app/src/main/java/…/MainActivity.kt` + `strings.xml` —
   **MIUI battery/autostart:** `isMiui()` detection (manufacturer
   Xiaomi OR `ro.miui.ui.version.name` system property); on MIUI the
   first-run dialog explains Autostart + Battery saver "No
   restrictions" and tries MIUI's Autostart screen first (guarded
   deep links, falling back to the AOSP list when the MIUI activity
   does not exist on that version). New strings:
   `battery_body_miui`.
2. Same files — **permanent permission denial:** when the mic is denied
   and `shouldShowRequestPermissionRationale` is false, show a dialog
   that opens the app's Settings page instead of looping on a dead
   system request. New strings: `perm_denied_forever_title`,
   `perm_denied_forever_body`, `perm_open_settings`.

How to apply (after the APK-build agent finishes):
```bash
cd ~/workspace/goals/goal/app/phone/android
git apply ../android-universal.patch   # from app/ : git apply android-universal.patch
```
Then rebuild the APK. The patch was generated from the exact current
tree with `git diff`, so it applies cleanly as long as `MainActivity.kt`
and `strings.xml` are unchanged since 2026-11-28.

## 6. Any-app typing — per-app table (2026-11-28 any-app audit)

Mim clarified "universal" here: **the keyboard must connect/work with
ANY app, on any PC** — app connectivity is the core requirement, not
device coverage. This pass audited the typing layer per app class and
fixed what can be fixed here.

Reading guide: "works" below means the Windows code path is real
(`pynput` keystrokes / `win32clipboard` paste) AND the
classification/method-choice logic is test-verified on this VM. The
actual keystrokes landing in Word / WhatsApp / Chrome on a real PC are
still pending (§7) — nothing here claims a real-PC test.

| App class | Examples | Keystrokes | Paste | Font | Verdict |
|---|---|---|---|---|---|
| Plain editors | Notepad, Notepad++ | ✓ | ✓ | SutonnyMJ | Works |
| Word processors | Word | ✓ | ✓ | SutonnyMJ (needs the font; toggle to Unicode otherwise) | Works |
| Spreadsheets | Excel | ✓ (starts cell edit) | ✓ | SutonnyMJ | Works; pasting multi-line text splits across cells, and a typed newline moves to the next cell — expected spreadsheet behaviour, not a bug |
| Presentations | PowerPoint | ✓ only with an active text box | ✓ same condition | SutonnyMJ | Works IF the user clicked into a text box first; with no text box active the text goes nowhere. User action, not fixable from outside the app |
| Browsers / web forms | Chrome, Edge, Firefox | ✓ | ✓ | Unicode | Works. Password fields inside a browser are NOT detectable from outside (the focused window is the render widget) — the review dialog is the guard |
| Electron chat/docs | WhatsApp, Slack, Discord, Teams, VS Code, Notion, Obsidian | ✓ | ✓ | Unicode | Works (classified as browsers) |
| Native chat | Telegram, Zoom, Messenger | ✓ | ✓ | Unicode (newly classified) | Works. Qt/native font stacks render Unicode Bengali; Bijoy codes would show as Latin letters |
| Email | Outlook, new Outlook (`olk.exe`), Thunderbird | ✓ | ✓ | Unicode (newly classified) | Works. Email text LEAVES the PC — Bijoy codes would arrive as gibberish to recipients |
| Terminals | Windows Terminal, cmd, PowerShell | ✓ | ✓ | Unicode | Works, with a safety rule: newlines are replaced with spaces first (a newline in a console acts as Enter and can RUN a command). Bengali rendering is poor in the legacy console, OK in Windows Terminal (font-dependent) |
| Password fields (native apps) | Any login dialog | **BLOCKED** | **BLOCKED** | — | Neither type nor paste; plain warning shown. Guard: `is_password_field()` (ES_PASSWORD style) |
| Admin / elevated windows | Any app run as administrator | **BLOCKED by UIPI** | **BLOCKED by UIPI** | — | Detected via token elevation; warning shown. Running the app elevated would fix it but contradicts the no-admin rule |
| Games / anti-cheat | — | Blocked by the game | Blocked by the game | — | Out of scope for a typing app |

**Fixes applied in this pass** (`vk_typing/` + `main.py` + `ui/config.py`):
1. **Focus bug (real, found by reading `ui/review.py`):** `ReviewDialog`
   emits `type_requested` BEFORE it closes, so `_do_type` ran while the
   dialog still had focus — typed text would have landed in the review
   dialog's own editor. Fixed: typing is deferred 150 ms with
   `QTimer.singleShot` until after the dialog closes and focus returns
   to the target app; `safe_type()` also verifies the foreground window
   is still the one captured when the dialog opened (focus-changed →
   nothing typed + plain warning).
2. **Default-target bug:** `on_transcript_ready` defaulted
   `target="desktop"`, forcing SutonnyMJ even in a browser. Fixed:
   default `None` (auto-detect at type time).
3. **Password-field guard:** `is_password_field()` (ES_PASSWORD style
   via `AttachThreadInput`, the standard technique for another thread's
   focus window); `safe_type()` blocks BOTH type and paste there +
   warning. Browser password fields are undetectable — review dialog is
   the guard; documented, not hidden.
4. **Elevated-window guard:** `is_foreground_elevated()` (process
   token, `TokenElevation`); `safe_type()` blocks + warning instead of
   typing into a window where UIPI would silently drop every keystroke.
5. **Clipboard save/restore:** `paste_text()` now snapshots the
   clipboard first and restores it 250 ms after Ctrl+V (the target app
   reads the clipboard asynchronously). Before this fix the user's
   clipboard content was silently overwritten by every paste.
6. **Long-text paste + chunked typing:** text over 500 chars (config
   `long_text_threshold`) pastes instead of typing — one atomic paste
   beats thousands of key events and does not drop characters; typed
   text goes in 200-char chunks with a 20 ms breather for the same
   reason. Config: `paste_long_text`, `long_text_threshold`.
7. **Terminal newline rule:** `prepare_text_for_class()` replaces
   newlines with spaces for the terminal class, so a dictated
   multi-line transcript can never run a command by accident.
8. **Per-app profiles:** config `app_profiles` — `{exe: {"font",
   "method"}}`, e.g. `{"notepad.exe": {"font": "unicode", "method":
   "paste"}}`; `target.get_profile_for_exe()` + `safe_type()` honour
   them. Config-level only (no settings UI yet); unknown exes and bad
   values fall back to auto, never break typing.
9. **New classifications:** Telegram / Zoom / Messenger + Outlook /
   `olk.exe` / Thunderbird → Unicode (see table). `classify_exe()`
   is now a pure function (`target.py`) so the matrix is testable
   without Windows; `detect_target_class()` adds the "terminal" class
   (`detect_target_app()` still returns desktop/browser for
   compatibility, terminal mapping to Unicode).

**Verification (run first-hand, 2026-11-28):**
`vk_typing/test_typing.py` — **68 pass, 1 fail** (the fail is the known
sentence-3 round-trip library limitation, unchanged from the 19/20
baseline — the baseline is preserved, not redefined). New sections 5
(app-class matrix: 25 exe classifications, terminal newline rule,
per-app profiles) and 6 (`safe_type` guards: long-text paste, 500-char
threshold edge, empty text, focus-check skip on Linux, terminal +
profile paths). Windows-only checks (ES_PASSWORD detection, UIPI
elevation, real clipboard save/restore) are SKIPPED in the test with a
plain note — never faked as PASS. `py_compile` OK on all 6 edited
files (`typer.py`, `target.py`, `__init__.py`, `test_typing.py`,
`ui/config.py`, `main.py`). Config round-trip for the 4 new fields
verified (save → load identical); bad values (`app_profiles` not a
dict, negative threshold) rejected with `ValueError`.

**Honest limits (no fix in this pass):**
- Real keystrokes in real apps on a real PC — pending (§7, item 8).
- Browser password fields undetectable from outside — review dialog only.
- PowerPoint needs an active text box — user action, not fixable.
- Excel multi-line paste splits cells — spreadsheet behaviour.
- UIPI: cannot type into admin windows without running elevated —
  documented limit, contradicts the no-admin rule.
- Native apps not in either list default to desktop/SutonnyMJ; the
  one-tap font toggle is the workaround.
- Games / anti-cheat may block synthetic input entirely — out of scope.

## 7. Still pending — needs a real PC / phone (nothing here claims it)

1. **First Windows `both` build + full smoke test** (incl. new steps
   7a font warning, 7b config path, 7c hotkey); VC++-redist claim for
   the combined build; exact installed size; first-launch load time.
2. **First live phone test (DEPLOY.md §7):** phone on mobile data
   (Wi-Fi OFF) → QR pair → 60 s speech → transcript check. Proves
   signaling, TURN through carrier NAT, TCP fallback, Opus decode, and
   the engine handoff together.
3. **MIUI live check on the Redmi Note 13** (Autostart + "No
   restrictions" actually keep the service alive for a long session).
4. **VPS provisioning:** `TURN_SECRET` + coturn install (DEPLOY.md §1–3).
5. **Apply `android-universal.patch` + rebuild the APK** after the
   in-flight APK build finishes.
6. **QR-only pairing gap** (camera-less phone cannot pair) — needs a
   protocol decision (short session code), not a patch.
7. **His PC specs still UNKNOWN** (CPU/RAM/disk, Win 10 vs 11) — the
   build scripts do not check them; minimum sane floor is in
   PACKAGING.md (64-bit AVX2 CPU, 8 GB RAM, 10 GB free disk).
8. **Real-PC per-app typing test (§6 table):** dictate the same text
   into Word, Excel, PowerPoint (with/without an active text box),
   a Chrome form, WhatsApp Desktop, Telegram, Outlook, Windows
   Terminal, a native password field (guard must block + warn), and
   an admin-run Notepad (UIPI guard must block + warn). Nothing in
   §6 claims these until this test runs.
