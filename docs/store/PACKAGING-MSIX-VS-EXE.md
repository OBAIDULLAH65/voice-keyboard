# Packaging Decision — MSIX vs EXE Installer (Store route)

Verified against the repo 2026-12-22 (packaging round). Nothing has
been submitted, signed, or uploaded; this is preparation only. Owner
plan stands: finish the app first, decide Store vs free distribution
later. Microsoft developer account is free via
storedeveloper.microsoft.com "Get started for free".

## What exists today (verified in repo)

- **App build:** PyInstaller onedir (`packaging/app.spec`,
  `console=False` tray app, exe name `VoiceKeyboard.exe`, version
  metadata ProductName "Lingvox", FileVersion 1.0.0). Built on GitHub
  Actions windows-latest (`.github/workflows/build-windows.yml`,
  manual trigger only — code pushes do not rebuild the exe).
- **Installer:** one-file `Lingvox-Setup.exe`
  (`packaging/installer.py`, stdlib-only, windowed, no console).
  Embeds the payload, installs per-user to
  `%LOCALAPPDATA%\VoiceKeyboard` (no admin), preserves
  settings/models on upgrade, desktop shortcut points at the exe.
  Supports `--headless` (silent install, proven in Spellcheck CI)
  plus `--install-dir`/`--source-dir`/`--auto-update`.
- **Data:** settings/personal dictionary/logs in
  `%APPDATA%\VoiceKeyboard` (legacy folder name kept on purpose).
  Speech models live beside the exe in `models\` (Qwen Bengali
  ~1.5 GB + Distil-Whisper English ~332 MB, shipped as separate
  zips); the app zip itself is ~370 MB.
- **Self-update:** `update_check.py` polls GitHub Releases at
  startup (non-blocking, report-only) and the app's Update/Repair
  button launches the copied installer. Correct for direct
  distribution; a conflict for the Store (see below).
- **OS integration:** system tray, global hotkey (`keyboard`
  library), keystroke insertion (pynput), UI Automation overlay
  (`features/uia_focus.py`, clipboard-free), Windows focus wake
  hooks (`features/win_wake.py`). Clipboard is used only by the
  dictation-box Transfer button and panel copy — never for checking.
  **No autostart code exists yet** (no Run key, no settings toggle).
- **No MSIX anything existed** before this round: no manifest, no
  packaging script, no tile assets. This round adds a template:
  `packaging/msix/AppxManifest.xml` (placeholders only).

## Route A — MSIX (full-trust desktop bridge)

The PyInstaller onedir folder is already MSIX-shaped: an unpacked
layout you wrap with a manifest and pack with makeappx/MSIX
Packaging Tool. The template declares `runFullTrust`,
`microphone`, a disabled-by-default startup task, x64, and
MinVersion 10.0.17763 (Windows 10 1809, our real floor).

Fits: Store signs the package (no code-signing certificate to buy —
keeps the $0 rule), Store owns install/update/uninstall cleanly,
startup task is the supported "start with Windows" mechanism, and
full trust means tray/hotkey/UIA/typing use the same Win32 APIs as
today, so behaviour should carry over.

Costs and risks:

1. **Model size.** ~1.9 GB of speech models cannot sensibly ride
   inside the Store package (verify current Partner Center package
   size limits before assuming). Options: first-run download of the
   model zips from our own hosting (GitHub Releases today) with a
   clear progress UI, or Store optional/related packages. First-run
   download must handle offline/failure gracefully — checking must
   work before models arrive. This is the biggest packaging work
   item, not the manifest.
2. **Update conflict.** In the Store flavour the GitHub update
   check and installer self-update must be disabled (build flag);
   the Store delivers updates. Two updaters fighting is a
   certification and support problem.
3. **Restricted capability.** `runFullTrust` needs justification in
   submission notes, and reviewers will look hard at a global
   hotkey + reading focused-field text via UIA + typing into other
   apps. Mitigation is already prepared: HOW-IT-WORKS.md
   certification notes (no injection, no password fields, accept-
   only, overlay toggle, offline core, mic only while dictating).
   Expect questions; do not hide the behaviour.
4. **Data location.** Packaged full-trust apps get AppData
   virtualisation/redirects. `%APPDATA%\VoiceKeyboard` writes must
   be tested in the packaged build, including upgrade from the
   unpackaged install (settings/personal dictionary migration) —
   existing direct-install users must not lose their dictionary.
5. **Identity placeholders.** Identity Name/Publisher come from
   Partner Center after reserving "Lingvox"; tile/logo assets wait
   on the owner's design choice. Neither can be invented here.
6. **Versioning.** Manifest Version must rise each submission and
   stay in step with the exe FileVersion (currently hard-coded
   1.0.0 in `app.spec` — wire both to one source before release).

## Route B — EXE/MSI installer via Store (unpackaged Win32)

The Store also accepts unpackaged Win32 installers hosted at a
stable URL (verify current Partner Center rules at submission
time). Our installer is unusually ready for this: one file, no
admin, `--headless` silent mode, preserves user data, no bundled
offers. Remaining gaps: the installer URL must stay live and
versioned; silent install/uninstall switches must match what
Partner Center expects (test the exact switches); and an unsigned
installer triggers SmartScreen — a code-signing certificate costs
money, which breaks the $0 rule until revenue exists. Self-update
via GitHub would also need disabling or reconciling with Store
updates, same as Route A.

## Recommendation

**MSIX full-trust for the Store; keep the EXE installer for direct/
free distribution.** Reasons: free Store signing (no certificate
purchase), clean update/uninstall, supported startup task, and the
onedir layout is already suitable. The price is real work, in this
order: (1) first-run model download design + offline-graceful UX,
(2) Store-flavour build flag disabling GitHub update check/installer
update, (3) packaged-build test of AppData behaviour + settings
migration, (4) tile assets after design choice, (5) Partner Center
identity values into the manifest template.

If the owner instead chooses free direct distribution first, Route B
is already built and CI-proven; only signing/SmartScreen remains.

## Must be tested on the owner's laptop (cannot be proven here)

- Packaged (MSIX) build: install → tray/hotkey/dictation → in-place
  underline in Word/Excel/browser → accept-replace with Bengali
  conjuncts → uninstall leaves no junk; settings survive upgrade.
- Startup task on/off from Windows Settings; app wakes/sleeps as
  designed; no double instance after reboot.
- First-run model download on a clean machine (and with Wi-Fi off:
  checking still works, dictation explains itself).
- Microphone permission prompt wording; password fields never
  checked; overlay hides on app switch/scroll.
- EXE route only: silent install/uninstall switches, SmartScreen
  behaviour of the unsigned installer.
