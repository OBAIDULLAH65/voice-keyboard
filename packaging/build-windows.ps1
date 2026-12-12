# ============================================================================
# Voice Keyboard -- one-command Windows build (PowerShell)
# ----------------------------------------------------------------------------
# Usage (from any folder; the script finds its own location):
#   .\build-windows.ps1                        (default: both)
#   .\build-windows.ps1 -Engine both
#   .\build-windows.ps1 -Engine faster-whisper
#   .\build-windows.ps1 -Engine transformers
#
# Engines:
#   both           DEFAULT -- Qwen Bengali + Distil-Whisper English +
#                  phone-as-mic (aiortc). The only build that runs the
#                  app as configured. Needs ~10 GB free disk.
#   faster-whisper Small build: Distil-Whisper / V5 only.
#   transformers   Big build: Qwen Bengali only.
#
# If PowerShell blocks the script, run once (current user only -- no
# admin needed):
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
#
# No admin rights needed anywhere in this build: the venv lives in the
# app folder and nothing here writes outside the user's own folders.
#
# What it does:
#   1. Checks Python 3.12 is on PATH
#   2. Creates app\.venv-build (reused on later runs) and installs the
#      pinned requirements for the chosen engine
#   3. Runs PyInstaller with app.spec -> app\packaging\dist\VoiceKeyboard\
#
# First run downloads ~500-800 MB of wheels; allow 20-30 minutes.
# Rebuilds after that take a few minutes.
# ============================================================================
param(
    [ValidateSet("both", "faster-whisper", "transformers")]
    [string]$Engine = "both"
)

$ErrorActionPreference = "Stop"

# --- Resolve paths relative to this script ----------------------------------
$PackagingDir = $PSScriptRoot
$AppRoot      = Split-Path $PackagingDir -Parent
$VenvDir      = Join-Path $AppRoot ".venv-build"
$VenvPython   = Join-Path $VenvDir "Scripts\python.exe"

# --- [1/4] Python 3.12 -------------------------------------------------------
Write-Host "[1/4] Checking Python 3.12 ..."
$pyVersion = (& python --version 2>$null)
if (-not $pyVersion -or $pyVersion -notmatch "^Python 3\.12\.") {
    Write-Error @"
Python 3.12.x was not found on PATH (got: '$pyVersion').
Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH"
during setup) and re-run this script. Python 3.13+ is NOT supported yet.
"@
    exit 1
}
Write-Host "  $pyVersion"

# --- [2/4] Virtual environment ----------------------------------------------
Write-Host "[2/4] Creating virtual environment at $VenvDir ..."
if (-not (Test-Path $VenvPython)) {
    & python -m venv $VenvDir
}
& $VenvPython -m pip install --upgrade pip | Out-Null

# --- [3/4] Pinned dependencies ----------------------------------------------
# The combined set installs as ONE file so pip resolves all pins together
# (one av, one tokenizers -- see requirements-both.txt).
Write-Host "[3/4] Installing pinned dependencies for engine '$Engine' ..."
& $VenvPython -m pip install -r (Join-Path $PackagingDir "requirements.txt")
& $VenvPython -m pip install -r (Join-Path $PackagingDir "requirements-$Engine.txt")
# Milestone 1 (live mic + Silero VAD): onnxruntime for the VAD, on every
# build -- including transformers-only (no onnxruntime in its engine file).
& $VenvPython -m pip install -r (Join-Path $PackagingDir "requirements-mic.txt")

# --- Model warning (don't fail the build) ------------------------------------
if (-not (Test-Path (Join-Path $AppRoot "models"))) {
    Write-Warning ("{0}\models not found. The build will continue but the app " -f $AppRoot +
        "will NOT work until the model folders are copied next to the .exe. " +
        "See PACKAGING.md 'The model' section.")
}

# --- [4/4] PyInstaller -------------------------------------------------------
Write-Host "[4/4] Building VoiceKeyboard.exe (engine: $Engine) ..."
$env:BUILD_ENGINE = $Engine
Push-Location $PackagingDir
try {
    & $VenvPython -m PyInstaller --noconfirm app.spec
}
finally {
    Pop-Location
}

Write-Host ""
Write-Host "BUILD OK."
Write-Host "  App folder: $PackagingDir\dist\VoiceKeyboard\"
Write-Host "  Run:        $PackagingDir\dist\VoiceKeyboard\VoiceKeyboard.exe"
Write-Host "  Next: follow the first-run smoke test in PACKAGING.md."
