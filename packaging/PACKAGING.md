# Voice Keyboard — Windows packaging

> **Read this first:** the Windows `.exe` can only be built **on Windows**.
> PyInstaller is not a cross-compiler — running it on Linux produces a Linux
> binary, never a Windows one. This was confirmed in the official PyInstaller
> docs ("to make a Windows app you run PyInstaller on Windows"). Nothing in
> this folder was ever built or tested on Windows: this Linux VM cannot do
> that. The first real Windows build is still untested — see "What is NOT
> verified" at the bottom.

## What this folder contains

| File | What it is |
|---|---|
| `app.spec` | PyInstaller spec. `BUILD_ENGINE` env var picks the engine: `both` (default — Qwen Bengali + Distil-Whisper English + phone mic), `faster-whisper` (small, English/V5 only) or `transformers` (big, Qwen Bengali only). Only `both` runs the app as configured. |
| `build-windows.bat` | One-command build (double-click friendly). `build-windows.bat [both\|faster-whisper\|transformers]` (default: `both`). |
| `build-windows.ps1` | Same build in PowerShell. `.\build-windows.ps1 [-Engine both\|faster-whisper\|transformers]` (default: `both`). |
| `requirements.txt` | Core deps, all pinned: PySide6-Essentials, pynput, legacy-font-converter, numpy, sounddevice, keyboard, pywin32 (Windows-only), PyInstaller. |
| `requirements-both.txt` | **DEFAULT engine set.** Combined pins (torch + transformers + faster-whisper + aiortc), resolved as one file: one av (16.1.0), one tokenizers (0.23.3). |
| `requirements-faster-whisper.txt` | Engine deps for the small single-engine build. |
| `requirements-transformers.txt` | Engine deps for the big single-engine build (Qwen Bengali only). |
| `requirements-phone-mic.txt` | Phone-as-mic deps (aiortc + websockets). Included in the `both` build; install separately only to add the phone path to a single-engine build. |
| `requirements-mic.txt` | Milestone 1 (live mic + Silero VAD): onnxruntime 1.32.0, installed on every build by the build scripts. The VAD model is loaded directly through onnxruntime — the `silero-vad` package is deliberately NOT installed (it pulls torch). |

## What must exist on his PC before building

1. **Windows 10 (build 1809 or newer) or Windows 11, 64-bit (x64).** Qt 6 /
   Python 3.12 do not support older Windows. 32-bit Windows is NOT supported,
   and Windows on ARM (ARM64) is NOT supported — see "ARM64" below.
2. **Python 3.12.x from python.org** (https://www.python.org/downloads/).
   During setup, tick **"Add python.exe to PATH"** — the build scripts fail
   without it. Python 3.13+ is NOT supported yet (torch 2.15.0+cpu and
   ctranslate2 4.9.1 wheels are validated here for cp312 only). Python is
   needed only to *build*; the finished app runs without Python installed.
3. **~10 GB free disk** for the build (venv + downloaded wheels + build
   artefacts + the models). The finished app needs ~3.5 GB (`both`) —
   see size estimates below.
4. **Internet** for the first build (pip downloads ~500–800 MB of wheels).
5. **The app source folder** (`app/` with `main.py` and `voice_keyboard/`)
   copied onto the PC, and the **model folders** (`app\models\`: Qwen3-ASR
   ~1.5 GB + Distil-Whisper CT2 ~332 MB + V5 fallback CT2 ~238 MB) in
   place before building — or copied next to the `.exe` afterwards.
   The build warns but does not fail if the models are missing; the app
   simply cannot transcribe until they are there.
6. **A microphone, or the phone-as-mic setup** — needed to *use* the app,
   not to build it.
7. **No admin rights.** The build and the app both run as a normal user —
   see "Runs as a normal user — no admin" below. If any step asks for
   admin, stop: that is not expected.
8. **SutonnyMJ font** (for Bengali desktop typing) — installed once,
   per-user, no admin; see "SutonnyMJ font" below. The app warns on
   first run if it is missing and keeps working in Unicode mode.

### Visual C++ Redistributable — checked, normally NOT needed

PyInstaller bundles `vcruntime140.dll` (the Visual C++ runtime) from the
build machine's own Python installation into the app folder, so a normal
build runs on a fresh Windows PC with nothing extra installed. **Do not
pre-install the redistributable.** The combined (`both`) build adds
torch's DLLs, which PyInstaller's torch hook collects together with the
same runtime DLLs (`vcruntime140.dll`, `msvcp140.dll`) as binary
dependencies of the bundled extensions — the mechanism is the same as
for the single-engine builds, so the claim holds for the combined build
too. If — and only if — the `.exe` fails to start with an error naming
`VCRUNTIME140.dll`, `VCRUNTIME140_1.dll` or `MSVCP140.dll` as missing,
install the free **Microsoft Visual C++ 2015–2022 Redistributable (x64)**
from microsoft.com and try again. That is the first troubleshooting step,
not a prerequisite. (First real Windows build still has to confirm this
in practice — see "What is NOT verified".)

### Runs as a normal user — no admin

The app is built and run as a normal Windows user, with no elevation:

- **Build:** `python -m venv` in the app folder, `pip install` into it,
  PyInstaller output in `packaging\dist\`. Nothing writes outside the
  user's own folders. The PowerShell script's execution-policy step is
  `-Scope CurrentUser` — it never needs Administrator.
- **Run:** the app writes only to per-user locations — config in
  `%APPDATA%\VoiceKeyboard\config.json`, temp audio in `%TEMP%`. No
  Program Files writes, no registry writes, no services, no drivers.
  Config save is an atomic write (temp file + replace) and a corrupt
  config file falls back to defaults instead of crashing (ui/config.py).
- **Global hotkey:** the `keyboard` package registers a low-level hook
  for the current user's session; it does not need admin. If the hook
  cannot be registered (package missing, hook refused), `main.py`
  logs a warning and the app runs tray-only — dictation starts/stops
  from the tray menu. The failure is logged, never fatal, never a crash.
- **SutonnyMJ font install** (below) is a per-user font install
  (right-click → Install), not "Install for all users" — no admin.
- **SmartScreen / Defender** may still ask once (unsigned build, see
  below) — that is a warning to click through, not an admin elevation.

### Windows on ARM (ARM64) — NOT supported, honestly

Checked 2026-11-28 against PyPI file metadata (no downloads): Python
3.12 itself ships a Windows ARM64 installer, and PySide6-Essentials
6.12.0, onnxruntime 1.32.0, sounddevice 0.5.6, websockets 17.4 and
numpy 2.5.5 all publish `win_arm64` wheels — so the UI shell *could*
run on ARM64. But the engines cannot:

| Package | `win_arm64` wheel? | Effect |
|---|---|---|
| ctranslate2 4.9.1 | **No** (win_amd64 only) | faster-whisper path (English Distil + V5 fallback) cannot install |
| torch 2.9.1 / 2.15.0 | **No** (win_amd64 only) | Qwen Bengali engine cannot install |
| av 16.1.0 | **No** (win_amd64 only) | audio decode + aiortc phone mic cannot install |
| aiortc 1.17.0 | py3-none-any wheel, but needs av | blocked by av above |

There is no ARM64 build of this app: **x64 (64-bit Intel/AMD) Windows
is the only supported architecture.** Do not attempt an ARM64 build —
pip would fail resolving ctranslate2/torch/av. (Qt 6.12 itself lists
Windows on ARM as supported — the block is our engine dependencies,
not Qt.)

### SutonnyMJ font — installed once by the user, never bundled

Bengali text typed in SutonnyMJ mode only *looks* like Bengali if the
SutonnyMJ font is installed on the PC — without it, the typed Bijoy
codes show as English-looking letters and the app looks broken. Two
things are true at once:

- **The app checks on first run.** `main.py` calls
  `vk_typing.fonts.is_sutonny_installed()` at startup (Windows
  registry + Fonts-folder check). If the font is positively missing,
  it logs the install steps and shows one tray balloon; the app keeps
  running and Unicode mode works without the font. If the check cannot
  tell (non-Windows, registry unreadable), it stays silent — it never
  warns on a guess.
- **The font is NOT bundled with the app.** SutonnyMJ is (c) Mustafa
  Jabbar / Ananda Computers (Bijoy) — a proprietary font. No open
  redistribution licence was found (only "free download" copies
  circulating), so shipping its `.ttf` inside the app would
  redistribute someone else's font without permission. Do not add it
  to the bundle.

**Manual install (once, per user, no admin):** download `sutonnymj.ttf`
(search "SutonnyMJ font download"), right-click it → **Install**
(per-user install — do NOT choose "Install for all users", which needs
admin), then restart VoiceKeyboard. The first-run check goes quiet
once the font is present. Until then, use Unicode font mode — browsers
and Unicode apps need no font at all.

### Antivirus / SmartScreen — expected warning, not an error

The build is **unsigned** (a code-signing certificate costs money; this
project is zero-budget). Windows SmartScreen / Defender will warn on first
launch ("Windows protected your PC") and some antivirus tools flag
PyInstaller executables heuristically. Clicking "More info → Run anyway"
is the normal path for an unsigned internal build. If Defender quarantines
the file, add the app folder as an exclusion. Code signing is a future
decision, not part of v1.

## GitHub Actions build — the first .exe (2026-11-28)

PyInstaller cannot cross-compile, and there is no Windows machine here,
so the `.exe` is built on GitHub's free Windows runner and published as
a GitHub Release: repo `OBAIDULLAH65/voice-keyboard` (private),
workflow `.github/workflows/build-windows.yml`.

- Trigger: pushing a change to the workflow file, or "Run workflow" by
  hand in the Actions tab. Code pushes alone do NOT rebuild (a build is
  ~25-45 min; Windows minutes bill 2x against the free 2,000/month).
- The workflow downloads the models from Hugging Face (Qwen + Distil +
  Silero VAD), runs `build-windows.bat both`, runs the UI self-test
  offscreen, and publishes 3 zips as a release (each under GitHub's
  2 GB/file limit): `VoiceKeyboard-app.zip` (exe + libs, no models),
  `VoiceKeyboard-models-qwen.zip`, `VoiceKeyboard-models-distil.zip`,
  plus `sha256.txt`. Install = unzip the app, unzip both model zips
  into `VoiceKeyboard\models\`.
- The release does NOT include the V5 fallback (local-only, no public
  host) or NLLB (CC-BY-NC — translate.py says do not bundle it).
- Why the app finds the bundled models: `main.py resolve_bundled_models`
  (2026-11-28) fills empty/stale config paths from `models/` next to
  the exe at first launch and saves them; a hand-set valid path is
  never overwritten. Before that fix, the spec bundled `models/` but
  nothing ever looked there — a shipped .exe would have found no engine.

## Exact build steps (on his Windows PC)

```
1. Copy the app\ folder onto the PC (e.g. C:\VoiceKeyboard\app\).
   Make sure app\models\ holds the three model folders (Qwen3-ASR,
   Distil-Whisper CT2, V5 fallback CT2) — or note that they must be
   copied later.

2. Install Python 3.12.x from python.org. Tick "Add python.exe to PATH".
   Verify in a NEW Command Prompt:   python --version   ->  Python 3.12.x

3. Open Command Prompt, go to the packaging folder:
       cd C:\VoiceKeyboard\app\packaging

4. Build (default engine — both, the only build that runs the app as
   configured):
       build-windows.bat
   ...or, for a single-engine diagnostic build:
       build-windows.bat faster-whisper
       build-windows.bat transformers

   PowerShell alternative (same result):
       .\build-windows.ps1
       .\build-windows.ps1 -Engine faster-whisper
       .\build-windows.ps1 -Engine transformers
   (If PowerShell refuses to run it: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned)

5. Wait. First build: 20-30 minutes (downloads + compile). Later rebuilds: minutes.

6. Result:  packaging\dist\VoiceKeyboard\VoiceKeyboard.exe
   plus its supporting files in the same folder. Ship the WHOLE
   VoiceKeyboard\ folder, not the .exe alone — it is a one-folder build
   (onedir), not one-file. The models live in VoiceKeyboard\models\.
```

### Rebuilding after a code change

Just run the same command again. The script reuses `app\.venv-build`
(it only re-installs if requirements changed) and PyInstaller rebuilds
incrementally. To force a fully clean build, delete
`packaging\build\`, `packaging\dist\` and `app\.venv-build\` first.

### Switching engines

Delete `app\.venv-build\` first (never install two engine files into one
venv — the `both` venv holds every pin at once, and a single-engine
venv must not contain the other engine's packages), then run the build
with the other engine name. The spec excludes the other engine's
packages from single-engine bundles, but a venv containing both
wastes ~1 GB and risks the wrong engine being imported.

## Expected output size (estimates — reasoning, not measurements)

No Windows build has been produced yet, so these are reasoned estimates
from measured wheel sizes, to be confirmed on the first real build.

| Part | `both` build (default) | faster-whisper build | transformers build |
|---|---|---|---|
| Models (`models\`) | ~2.1 GB (Qwen 1.5 GB + Distil CT2 332 MB + V5 CT2 ~238 MB) | ~570 MB (Distil CT2 332 MB + V5 CT2 ~238 MB) | ~1.7 GB (Qwen 1.5 GB + V5 CT2 ~238 MB) |
| Python runtime + Qt (PySide6-Essentials) + app code | ~150–250 MB | ~150–250 MB | ~150–250 MB |
| Engine libraries | ~1–1.2 GB (torch 0.7–1 GB + transformers/accelerate ~100 MB + CTranslate2/onnxruntime/av ~200 MB + aiortc small) | ~200 MB (CTranslate2 ~30 MB wheel, onnxruntime 28 MB wheel, av 35 MB wheel, numpy, tokenizers) | ~800 MB–1 GB installed torch (see note) + ~100 MB transformers/accelerate |
| **Total installed app folder** | **~3.3–3.6 GB** | **~0.9–1.1 GB** | **~2.7–3.0 GB** |

Notes on the reasoning:

- **Models are now three, not one:** the old ~967 MB figure was the
  plan's number for the V5 model alone. The tiered setup ships Qwen
  1.5 GB (ARCHITECTURE.md §3) + Distil-Whisper CT2 332 MB + V5 CT2
  int8 ~238 MB (ENGINE.md benchmark size). The `both` column counts
  all three; single-engine columns count only the models that engine
  can use.
- **"~200 MB if faster-whisper"**: the engine wheels are small
  (ctranslate2, onnxruntime, av) and there is no torch at all. Installed
  size runs ~1.5–2.5x the compressed wheel size.
- **"torch ~800 MB–2 GB if transformers"**: the plan's figure assumed a
  CUDA torch install. What was actually measured 2026-11-27: the PyPI
  `torch 2.9.1` wheel for Windows (cp312) is **111 MB** — PyTorch ships
  CPU-only wheels on PyPI for Windows, and this build deliberately uses
  the CPU-only `torch==2.15.0+cpu` wheel from the PyTorch CPU index (same
  size class, verified on the index listing 2026-11-28:
  `torch-2.15.0+cpu-cp312-cp312-win_amd64.whl`). Installed, torch unpacks to roughly
  **0.7–1 GB** of DLLs.
  A CUDA torch build would be ~2 GB+ and is never used here — there is no
  GPU requirement. The table above uses the CPU-only figure.
- **Why onedir, not onefile:** a one-file `.exe` would re-unpack the whole
  bundle (including the ~967 MB model) to `%TEMP%` on every launch —
  slow start and ~1 GB of temp churn each run. One-folder keeps the model
  as real files next to the `.exe` and starts fast.
- **UPX compression is OFF** in the spec: it breaks some signed Qt/torch
  DLLs and saves little on a bundle this size.

## The models

- Expected location at build time: `app\models\` (or set the
  `VOICE_KEYBOARD_MODELS_DIR` environment variable to another folder).
  It holds three model dirs for the `both` build: the Qwen3-ASR Bengali
  model (~1.5 GB), the Distil-Whisper CT2 English model (~332 MB) and
  the V5 placeholder CT2 fallback (~238 MB). Single-engine builds need
  only the models their engine can use (see the size table).
- If they are missing, the build prints a WARNING and continues — the app
  folder is still produced, but the app cannot transcribe.
- If the models were not bundled, copy the model folders to
  `dist\VoiceKeyboard\models\` (next to `VoiceKeyboard.exe`) afterwards.
- The model files are data, not code: never commit ~2 GB of models to git.

## First-run smoke test (on his PC)

Run these in order. Stop at the first failure and report exactly which
step failed and what appeared on screen.

- [ ] 1. Double-click `dist\VoiceKeyboard\VoiceKeyboard.exe`. No console
      window appears; a tray icon appears in the taskbar tray within ~30 s.
      (First launch is slow — the model loads. Later launches are faster.)
- [ ] 2. No error popup about a missing DLL (`VCRUNTIME140.dll` /
      `MSVCP140.dll`). If one appears: install the VC++ Redistributable
      (x64) per the section above and retry.
- [ ] 3. If SmartScreen warns, click "More info → Run anyway" (expected
      for an unsigned build). The app opens.
- [ ] 4. Right-click the tray icon → the settings window opens; the model
      status shows loaded/ready (note how long the first load took).
- [ ] 5. Open Notepad, click into it, press the dictation hotkey, speak
      one short **Bengali** sentence. The text appears at the cursor.
- [ ] 6. Repeat with one short **English** sentence.
- [ ] 7. Legacy-font check: switch to SutonnyMJ mode (if the UI exposes
      it), dictate a Bengali sentence, confirm the typed text is in the
      legacy font, not Unicode gibberish.
- [ ] 7a. Font warning check: if SutonnyMJ is NOT installed, the first
      launch must show one tray balloon ("SutonnyMJ font not installed")
      and log the install steps — and the app must keep running. Install
      the font (right-click the .ttf → Install, per-user, no admin),
      restart the app, and confirm the warning is gone.
- [ ] 7b. Config check: open Settings, change one setting, close. Confirm
      `%APPDATA%\VoiceKeyboard\config.json` exists and holds the change
      (proves the per-user config path works with no admin).
- [ ] 7c. Hotkey check: press Ctrl+Alt+V — dictation starts. If it does
      not, the log must say the hotkey failed and the tray menu must
      still start/stop dictation (tray-only mode, never a crash).
- [ ] 8. Right-click tray → Quit. Confirm `VoiceKeyboard.exe` is gone
      from Task Manager.
- [ ] 9. Launch the app again from a different folder (copy the whole
      `VoiceKeyboard\` folder elsewhere first). It must start the same way
      — this proves nothing depends on the build location.
- [ ] 10. Check the folder size of `dist\VoiceKeyboard\` and compare with
      the estimate table above; report the real number so the estimates
      can be corrected.

## UNKNOWN — do not guess

- **His PC's CPU model, core count, RAM, and free disk space: UNKNOWN.**
  The build scripts do not check them. Minimum sane floor for the app to
  run acceptably (not verified — confirm against the real PC): 64-bit
  x64 CPU with AVX2 (CTranslate2 requires it; nearly every 64-bit CPU since
  ~2013 has it), 8 GB RAM, 10 GB free disk for build / ~3.5 GB for the
  installed `both` app. If his PC is below that, transcription will be slow
  but should still work — report the real specs when known.
- **Exact installed size of the `both` build: UNKNOWN** until the first
  Windows build. The table above is an estimate.
- **First-launch model load time on his PC: UNKNOWN** (depends on his
  disk/CPU). The `both` build loads two engines, so first launch loads
  Qwen (~1.5 GB) on first Bengali use and Distil on first English use.
- **Whether his Windows is 10 or 11, and which build: UNKNOWN.**
- **Whether his microphone is a built-in/USB mic or the phone-as-mic
  setup: UNKNOWN.** Either works for the app; the phone path is a
  separate track's work.
- **Whether SutonnyMJ is installed on his PC: UNKNOWN** until first
  launch — the app itself reports it (tray balloon + log) on first run.

## What is NOT verified (honest list)

- **No Windows `.exe` was built or tested.** This VM is Linux; PyInstaller
  cannot cross-compile to Windows. The spec, scripts and requirements were
  verified as far as Linux allows (see below); the first Windows run may
  still surface missing hidden imports or DLL issues — that is normal for
  a first PyInstaller build and is fixed by adding the missing module to
  `hiddenimports` in `app.spec`.
- **Spec parse check only** — the spec was compiled with
  `python -m py_compile` on this VM. Its Windows-only behaviour (paths,
  icon, one-folder output) is untested.
- **`main.py` and the `voice_keyboard/` package were not validated by this
  track.** The spec only checks that `app/main.py` exists when the build
  runs; whether the app actually starts is proven by the smoke test above.
- **No tray icon exists yet** (`app.ico` is a placeholder reference — the
  spec builds without an icon until the UI track supplies one).
- **Requirements were resolved, not installed, on this VM** (Linux wheels
  were used for the dry-run). Windows wheels for every pinned version
  were checked to exist on PyPI / the PyTorch CPU index, but the Windows
  install itself is untested.
- **Model size ~967 MB** is the plan's figure, not a measurement by this
  track. (Superseded: the tiered setup ships three models, ~2.1 GB total
  — see the size table.)
- **VC++ Redist claim for the combined build** — the mechanism (PyInstaller
  collects the runtime DLLs as binary dependencies, torch hook included)
  is the same as for the single-engine builds, but no combined Windows
  build has run yet, so the "no redist needed" claim for the `both`
  build is reasoned, not measured. Smoke-test step 2 is the check.
- **ARM64 is KNOWN-unsupported** (not unknown): ctranslate2, torch and
  av publish no `win_arm64` wheels — see the ARM64 section above.
- **The SutonnyMJ first-run check** (`is_sutonny_installed`) reads the
  Windows registry — it cannot run on this Linux VM, so its Windows
  branch is code-reviewed + `py_compile`-checked only, not executed.
  Smoke-test step 7a is the check.

## Verification done on this VM (2026-11-28 universality audit)

- `python -m py_compile` on every edited file (`packaging/app.spec`,
  `main.py`, `engine/engine.py`, `engine/qwen_engine.py`,
  `vk_typing/fonts.py`, `ui/tray.py`, `ui/config.py`) → all pass.
- Spec logic check: `BUILD_ENGINE` accepts `both` (new default),
  `faster-whisper`, `transformers` and rejects anything else; the
  `both` branch has NO engine excludes and its hidden-import lists are
  the union of the two engine lists + aiortc/websockets + pywin32 +
  `keyboard`. Every hidden-import name was checked to exist as a real
  module (qwen3_asr submodules confirmed in transformers 5.24.1;
  `aiortc.codecs.opus` confirmed in aiortc 1.17.0).
- Combined-set resolution: the pins in `requirements-both.txt` were
  checked against each package's PyPI metadata (`requires_dist`):
  av 16.1.0 satisfies faster-whisper (av>=11) and aiortc (av>=14,<20);
  tokenizers 0.23.3 satisfies transformers 5.24.1 (>=0.23.1,<0.24.0) and
  faster-whisper (>=0.13,<1); huggingface-hub 2.5.0 satisfies transformers
  5.24.1 (>=1.31.0,<3.0) and faster-whisper (>=0.21); torch 2.15.0+cpu
  satisfies transformers/accelerate (>=2.6); soundfile 0.14.0 satisfies
  transformers audio extra (>=0.13.0). `pip install --dry-run` of the
  full combined set (`requirements.txt` + `requirements-both.txt`,
  Python 3.12.3, Linux) completed with **exit 0** and "Would install"
  listing every pinned version exactly as written (av 16.1.0,
  torch 2.15.0+cpu, transformers 5.24.1, tokenizers 0.23.3,
  faster-whisper 1.2.1, ctranslate2 4.9.1, aiortc 1.17.0, websockets
  17.4, huggingface-hub 2.5.0, onnxruntime 1.32.0, soundfile 0.14.0,
  keyboard 0.13.5, numpy 2.5.5, PySide6-Essentials 6.12.0, ...).
  That dry-run resolved Linux wheels; Windows wheels were verified
  separately per package (see next line). pywin32 correctly did not
  appear in the Linux resolve (its `sys_platform == "win32"` marker);
  its cp312 win_amd64 wheel was verified via PyPI JSON.
- `win_amd64` wheel existence checked per pinned package via PyPI JSON:
  all `both`-build pins have cp312 win_amd64 wheels (tokenizers 0.23.3
  via cp310-abi3; aiortc via py3-none-any; torch 2.15.0+cpu via the
  PyTorch CPU index listing). `win_arm64`: no wheels for ctranslate2,
  torch or av → ARM64 unsupported (see section above).
- transformers 5.2.0 (old pin) verified to lack Qwen3-ASR: the file
  `modeling_qwen3_asr.py` is a 404 on GitHub tag v5.2.0 and a 200 on
  v5.24.1 — the old transformers build could never load the Bengali
  engine. Fixed by pinning 5.24.1 (the version the eval ran on).
- Config path check: `ui/config.py` `default_config_path()` simulated
  for Windows (APPDATA pointed at a temp dir) → resolves to
  `<APPDATA>\VoiceKeyboard\config.json`; save/load round-trip works
  with per-user directories only, no admin. Corrupt-file fallback
  already covered by the UI self-test (29/29).
- Font check: `is_sutonny_installed()` returns None on Linux (cannot
  determine — correct, never warns on a guess); its Windows branch is
  registry + Fonts-folder lookup, reviewed but not executed here.

## Verification done on this VM (2026-11-27, Python 3.12.3)

- `python -m py_compile app/packaging/app.spec` → passes (no syntax errors).
  The spec's use of the `SPEC` global was also confirmed against the
  PyInstaller 6.22.3 source (`build_main.py`: the spec namespace defines
  `'SPEC': CONF['spec']`), so the path logic in the spec is valid.
- `pip index versions` for every pinned package → all versions exist.
- `pip install --dry-run -r requirements.txt` + faster-whisper file →
  resolves cleanly; pip printed "Would install" with every pinned version
  exactly as listed (numpy 2.5.5, tokenizers 0.22.2, ctranslate2 4.9.1,
  onnxruntime 1.32.0, av 19.0.2, PySide6-Essentials 6.12.0, ...).
- `pip install --dry-run` for the transformers set (plain `torch==2.9.1`
  from PyPI, same dependency graph as the `+cpu` build): pip's resolver
  accepted the whole set — zero errors in the log and install-phase
  downloads had started for every pinned package (torch, transformers,
  accelerate, tokenizers, PySide6-Essentials, ...). The run then timed out
  at 500 s downloading the 899.7 MB Linux CUDA torch wheel — Linux-only,
  irrelevant on Windows, where the torch wheel is the 111 MB CPU-only
  build. A second attempt targeting Windows wheels
  (`--platform win_amd64`) was blocked by a pip quirk, not a conflict:
  pip tried to resolve pynput's Linux-only `evdev` dependency even for a
  Windows target; on real Windows that marker is false and evdev is
  skipped. So: the transformers set is resolution-verified, but no
  complete end-to-end dry-run of it finished on this VM — say so if asked.
- `torch==2.9.1+cpu` wheel existence was confirmed separately in the
  PyTorch CPU index listing (`torch-2.9.1+cpu-cp312-cp312-win_amd64.whl`).
  The `+cpu` specifier was not itself dry-run-installed here.
- PyPI JSON metadata read for transformers 5.2.0 / faster-whisper 1.2.1 /
  silero-vad 6.3 → cross-dependency ranges checked by hand. Two findings
  baked into the pins: (a) **tokenizers must be 0.22.2** — 0.23.0 was never
  released stable, so pinning it fails resolution; (b) **silero-vad pulls
  torch** even into the faster-whisper build — DECIDED at Milestone 1
  (2026-11-28): the VAD model is loaded directly through onnxruntime
  and the silero-vad package is never installed (see
  requirements-mic.txt + capture/models/README.md).
- PyPI file listing: `torch-2.9.1-cp312-cp312-win_amd64.whl` = 111 MB
  (CPU-only on PyPI for Windows); PyTorch CPU index listing confirms
  `torch-2.9.1+cpu-cp312-cp312-win_amd64.whl` exists.
- Official PyInstaller docs confirm: not a cross-compiler — Windows
  builds must run on Windows. VC++ runtime: PyInstaller bundles
  `vcruntime140.dll` from the build machine, so no separate redistributable
  install is needed in the normal case.
