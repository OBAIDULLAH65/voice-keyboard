@echo off
REM ========================================================================
REM Voice Keyboard -- one-command Windows build
REM ------------------------------------------------------------------------
REM Usage (from any folder; the script finds its own location):
REM   build-windows.bat                (default engine: both)
REM   build-windows.bat both
REM   build-windows.bat faster-whisper
REM   build-windows.bat transformers
REM
REM Engines:
REM   both           DEFAULT -- Qwen Bengali + Distil-Whisper English +
REM                  phone-as-mic (aiortc). The only build that runs the
REM                  app as configured. Needs ~10 GB free disk.
REM   faster-whisper Small build: Distil-Whisper / V5 only (no torch,
REM                  no Qwen, no phone mic).
REM   transformers   Big build: Qwen Bengali only (no faster-whisper,
REM                  no Distil English, no phone mic).
REM
REM No admin rights needed: the venv lives in the app folder, Python was
REM installed for the current user, and nothing here writes outside the
REM user's own folders. If Windows asks for admin, something is wrong --
REM stop and check the step that asked.
REM
REM What it does:
REM   1. Checks Python 3.12 is on PATH
REM   2. Creates app\.venv-build (reused on later runs) and installs the
REM      pinned requirements for the chosen engine
REM   3. Runs PyInstaller with app.spec -> app\packaging\dist\VoiceKeyboard\
REM
REM First run downloads ~500-800 MB of wheels; allow 20-30 minutes.
REM Rebuilds after that take a few minutes.
REM ========================================================================
setlocal EnableDelayedExpansion

REM --- Engine argument (default: both) -------------------------------------
set "ENGINE=%~1"
if "%ENGINE%"=="" set "ENGINE=both"
if /I not "%ENGINE%"=="both" if /I not "%ENGINE%"=="faster-whisper" if /I not "%ENGINE%"=="transformers" (
    echo ERROR: engine must be "both", "faster-whisper" or "transformers", got "%ENGINE%".
    exit /b 1
)

REM --- Resolve paths relative to this script -------------------------------
set "PACKAGING_DIR=%~dp0"
REM Strip trailing backslash for clean joins
if "%PACKAGING_DIR:~-1%"=="\" set "PACKAGING_DIR=%PACKAGING_DIR:~0,-1%"
set "APP_ROOT=%PACKAGING_DIR%\.."
set "VENV_DIR=%APP_ROOT%\.venv-build"
REM Build-22 hardening: force UTF-8 for every Python child (pip,
REM PyInstaller, spec prints) so no step depends on the runner's
REM legacy cp1252 console encoding (the build-21 failure class).
set "PYTHONUTF8=1"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"

echo [1/4] Checking Python 3.12 ...
python --version 2>nul | findstr /R /C:"^Python 3\.12\." >nul
if errorlevel 1 (
    echo ERROR: Python 3.12.x not found on PATH.
    echo Install it from https://www.python.org/downloads/ ^(tick "Add python.exe to PATH" during setup^)
    echo and re-run this script. Python 3.13+ is NOT supported yet.
    exit /b 1
)
python --version

echo [2/4] Creating virtual environment at %VENV_DIR% ...
if not exist "%VENV_DIR%\Scripts\python.exe" (
    python -m venv "%VENV_DIR%"
    if errorlevel 1 (
        echo ERROR: could not create the virtual environment.
        exit /b 1
    )
)
call "%VENV_DIR%\Scripts\activate.bat"
REM Non-fatal: the venv pip is new enough; a failed self-upgrade
REM (network blip) must not kill the build.
python -m pip install --upgrade pip --retries 5 --timeout 60
if errorlevel 1 echo WARNING: pip self-upgrade failed; continuing with bundled pip.

echo [3/4] Installing pinned dependencies for engine "%ENGINE%" ...
REM Build-22: every pip install retries up to 3 times. Run #22 died
REM in this step with code identical to the passing run #21 (only
REM installer.py differed, which this job never reads), i.e. a
REM transient download/resolver failure -- one attempt is not enough
REM for ~1 GB of pinned wheels from PyPI + the PyTorch CPU index.
set "PIP_OK="
for /L %%A in (1,1,3) do (
    if not defined PIP_OK (
        pip install --retries 5 --timeout 60 -r "%PACKAGING_DIR%\requirements.txt"
        if not errorlevel 1 set "PIP_OK=1"
    )
)
if not defined PIP_OK (
    echo ERROR: core requirements failed to install after 3 attempts.
    exit /b 1
)
REM The combined set installs as ONE file so pip resolves all pins
REM together (one av, one tokenizers -- see requirements-both.txt).
if /I "%ENGINE%"=="both" (
    set "ENGINE_REQ=requirements-both.txt"
) else if /I "%ENGINE%"=="faster-whisper" (
    set "ENGINE_REQ=requirements-faster-whisper.txt"
) else (
    set "ENGINE_REQ=requirements-transformers.txt"
)
set "PIP_OK="
for /L %%A in (1,1,3) do (
    if not defined PIP_OK (
        pip install --retries 5 --timeout 60 -r "%PACKAGING_DIR%\%ENGINE_REQ%"
        if not errorlevel 1 set "PIP_OK=1"
    )
)
if not defined PIP_OK (
    echo ERROR: engine requirements failed to install after 3 attempts.
    exit /b 1
)
REM Milestone 1 (live mic + Silero VAD): onnxruntime for the VAD, on
REM every build -- including transformers-only (which has no
REM onnxruntime in its engine file). sounddevice is already in the
REM core requirements.txt.
set "PIP_OK="
for /L %%A in (1,1,3) do (
    if not defined PIP_OK (
        pip install --retries 5 --timeout 60 -r "%PACKAGING_DIR%\requirements-mic.txt"
        if not errorlevel 1 set "PIP_OK=1"
    )
)
if not defined PIP_OK (
    echo ERROR: mic requirements failed to install after 3 attempts.
    exit /b 1
)

REM --- Warn (don't fail) if the model folder is missing --------------------
if not exist "%APP_ROOT%\models" (
    echo WARNING: %APP_ROOT%\models not found. The build will continue but the
    echo app will NOT work until the model folders are copied next to the .exe.
    echo See PACKAGING.md "The model" section.
)

echo [4/4] Building VoiceKeyboard.exe (engine: %ENGINE%) ...
cd /d "%PACKAGING_DIR%"
set "BUILD_ENGINE=%ENGINE%"
REM One retry: Defender/file-lock transients on the runner can fail
REM an otherwise identical PyInstaller run (build-22 class).
pyinstaller --noconfirm app.spec
if errorlevel 1 (
    echo PyInstaller failed once; retrying ...
    pyinstaller --noconfirm app.spec
)
if errorlevel 1 (
    echo ERROR: PyInstaller build failed twice. Check the errors above.
    exit /b 1
)

REM --- Verify the bundle is complete (build-6: the owner's PC has no
REM --- Visual C++ Redistributable, so the MSVC DLLs must be inside the
REM --- bundle, and the Qt DLLs must be where PySide6 expects them).
REM --- Qt layout (PROVEN 2026-11-28 from the PySide6-Essentials 6.12.0
REM --- win_amd64 wheel + PyInstaller 6.22.3 hook source): the Qt6 DLLs
REM --- live at the package root, PySide6\Qt6Core.dll -- there is NO
REM --- PySide6\Qt6\bin\ directory in the wheel, and PyInstaller
REM --- collects them to _internal\PySide6\. The old check tested
REM --- _internal\PySide6\Qt6\bin\... (a Qt-SDK layout) and killed run
REM --- #6 even though the DLLs were in the right place. Each check
REM --- below names its own file, so a future failure says exactly
REM --- what is missing; the failure branch searches recursively so
REM --- the log shows where the DLLs actually landed.
echo [4b/4] Checking bundled DLLs ...
set "DIST_DIR=%PACKAGING_DIR%\dist\VoiceKeyboard"
set "DLL_OK=1"
if not exist "%DIST_DIR%\_internal\msvcp140.dll" (
    echo MISSING: _internal\msvcp140.dll
    set "DLL_OK=0"
)
if not exist "%DIST_DIR%\_internal\vcruntime140_1.dll" (
    echo MISSING: _internal\vcruntime140_1.dll
    set "DLL_OK=0"
)
if not exist "%DIST_DIR%\_internal\PySide6\Qt6Core.dll" (
    echo MISSING: _internal\PySide6\Qt6Core.dll
    set "DLL_OK=0"
)
if not exist "%DIST_DIR%\_internal\PySide6\Qt6Widgets.dll" (
    echo MISSING: _internal\PySide6\Qt6Widgets.dll
    set "DLL_OK=0"
)
if "%DLL_OK%"=="0" (
    echo ERROR: a required DLL is missing from the bundle. Searching for the Qt6 DLLs:
    dir /s /b "%DIST_DIR%\_internal\Qt6Core.dll"
    dir /s /b "%DIST_DIR%\_internal\Qt6Widgets.dll"
    dir /b "%DIST_DIR%\_internal\*.dll"
    dir /b "%DIST_DIR%\_internal\PySide6\*.dll"
    exit /b 1
)
echo [4c/4] Smoke-testing the frozen exe (Qt import + QApplication) ...
start /wait "" "%DIST_DIR%\VoiceKeyboard.exe" --smoke-test
if errorlevel 1 (
    echo Frozen-exe smoke test failed once; retrying ...
    start /wait "" "%DIST_DIR%\VoiceKeyboard.exe" --smoke-test
)
if errorlevel 1 (
    echo ERROR: frozen-exe smoke test failed twice - the bundle does not start.
    exit /b 1
)
echo Frozen-exe smoke test passed.

REM --- Build-9: frozen-exe ENGINE smoke test. The [4c/4] smoke test only
REM --- proves Qt starts; it never imports torch / transformers /
REM --- faster-whisper from the bundle. The 2026-11-29 "No speech engine
REM --- loaded" failure shipped because of exactly that gap: the first
REM --- frozen engine import happened on the owner's PC. This step runs
REM --- the frozen exe with --engine-smoke-test against the bundled
REM --- models when they are already in dist, else against the models
REM --- downloaded to the repo root (CI downloads them before the bat
REM --- runs). Either way it is the FROZEN exe, never the venv. If no
REM --- models exist anywhere, the build FAILS loudly - never silently
REM --- skip this check.
REM --- The smoke-test wav ships as base64 text (.wav.b64): push-files
REM --- cannot carry binary files, so the repo holds the .b64 and the
REM --- build decodes it here. The sha256 check proves the decode is
REM --- byte-identical to the recorded sample.
echo [4d/4] Engine smoke-testing the frozen exe (Qwen + Distil) ...
if not exist "%APP_ROOT%\engine\english-sample-16k.wav" (
    if not exist "%APP_ROOT%\engine\english-sample-16k.wav.b64" (
        echo ERROR: smoke-test audio missing - neither the .wav nor the .b64 is in the checkout.
        exit /b 1
    )
    echo Decoding the smoke-test wav from base64 ...
    powershell -NoProfile -Command "[IO.File]::WriteAllBytes('%APP_ROOT%\engine\english-sample-16k.wav', [Convert]::FromBase64String([IO.File]::ReadAllText('%APP_ROOT%\engine\english-sample-16k.wav.b64')))"
    if errorlevel 1 (
        echo ERROR: base64 decode of the smoke-test wav failed.
        exit /b 1
    )
)
for /f "tokens=*" %%H in ('certutil -hashfile "%APP_ROOT%\engine\english-sample-16k.wav" SHA256 ^| findstr /I /R /C:"^[0-9a-f][0-9a-f]*$"') do set "WAV_SHA=%%H"
if /I not "%WAV_SHA%"=="9f4ab2e6d180aca85fbce330e85924e0f83f40be825defeed10032fb7f77623a" (
    echo ERROR: smoke-test wav sha256 mismatch: %WAV_SHA%
    exit /b 1
)
REM Two attempts: model inference on a shared runner can flake once
REM (memory pressure); a real bundle break fails both times.
if exist "%APP_ROOT%\engine\engine-smoke-test-result.txt" del "%APP_ROOT%\engine\engine-smoke-test-result.txt"
set "SMOKE_OK="
for /L %%A in (1,1,2) do (
    if not defined SMOKE_OK (
        if exist "%DIST_DIR%\models\qwen3-asr-bn\model.safetensors" (
            start /wait "" "%DIST_DIR%\VoiceKeyboard.exe" --engine-smoke-test "%APP_ROOT%\engine\english-sample-16k.wav"
        ) else if exist "%APP_ROOT%\models\qwen3-asr-bn\model.safetensors" (
            start /wait "" "%DIST_DIR%\VoiceKeyboard.exe" --engine-smoke-test "%APP_ROOT%\engine\english-sample-16k.wav" "%APP_ROOT%\models\qwen3-asr-bn" "%APP_ROOT%\models\distil-small-en"
        ) else (
            echo ERROR: no Qwen model found for the frozen-exe engine smoke test.
            echo Expected %DIST_DIR%\models\qwen3-asr-bn or %APP_ROOT%\models\qwen3-asr-bn.
            exit /b 1
        )
        if not errorlevel 1 set "SMOKE_OK=1"
    )
)
REM The frozen exe is windowed, so its stdout vanishes under
REM start /wait -- the exe writes every line to
REM engine-smoke-test-result.txt next to the wav instead, and the
REM result file (not stdout) is the record. Type it into the log
REM on both paths so a failure names its exception here.
REM NOTE: `if errorlevel 1` reads the LIVE value; `type` would
REM reset it, so record the failure in a flag first.
set "SMOKE_FAILED="
if not defined SMOKE_OK set "SMOKE_FAILED=1"
if exist "%APP_ROOT%\engine\engine-smoke-test-result.txt" (
    echo --- frozen-exe engine smoke test output ---
    type "%APP_ROOT%\engine\engine-smoke-test-result.txt"
) else (
    echo ERROR: smoke-test result file missing - the frozen exe produced no output.
    set "SMOKE_FAILED=1"
)
if defined SMOKE_FAILED (
    echo ERROR: frozen-exe engine smoke test failed - see output above.
    exit /b 1
)
echo Frozen-exe engine smoke test passed.

echo.
echo BUILD OK.
echo   App folder: %PACKAGING_DIR%\dist\VoiceKeyboard\
echo   Run:        %PACKAGING_DIR%\dist\VoiceKeyboard\VoiceKeyboard.exe
echo   Next: follow the first-run smoke test in PACKAGING.md.
endlocal
