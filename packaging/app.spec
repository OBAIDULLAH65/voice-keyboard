# -*- mode: python ; coding: utf-8 -*-
"""
Voice Keyboard -- PyInstaller spec.

Build on WINDOWS ONLY (PyInstaller is not a cross-compiler: a Windows .exe
must be built on Windows). Run from app/packaging/ via build-windows.bat /
build-windows.ps1, or directly:

    set BUILD_ENGINE=both   (or: faster-whisper | transformers)
    pyinstaller app.spec

BUILD_ENGINE selects the inference engine(s) bundled:
  both           DEFAULT -- the tiered setup the app actually runs:
                 Bengali -> Qwen3-ASR (transformers + torch) AND
                 English -> Distil-Whisper (faster-whisper + CTranslate2),
                 plus the phone-as-mic path (aiortc + websockets).
                 This is the only build that runs the app as configured;
                 the single-engine builds below are for testing / fallback.
  faster-whisper Small build: Distil-Whisper / V5 only (no torch, no
                 Qwen, no phone mic). Bengali falls back to the V5
                 placeholder, which is known-poor (76% WER).
  transformers   Big build: Qwen Bengali only (no faster-whisper, no
                 Distil English, no phone mic). English falls back to
                 the Bengali V5 placeholder.

Why "both" is the default (2026-11-28 universality audit): before this
fix the spec bundled exactly ONE engine and EXCLUDED the other, so the
tiered factory (Qwen for Bengali, Distil for English) could never be
built as one .exe -- whichever engine was excluded, one language had no
working engine. The "both" build drops the mutual excludes and bundles
both engines' hidden imports. The single-engine options are kept
working for small / diagnostic builds.

Layout assumptions (per the app plan):
    app/
      main.py                  <- entry point
      ui/ engine/ vk_typing/ phone/   <- app packages
      models/                  <- model files (optional at build time;
                                  REQUIRED at runtime -- see below)
      packaging/
        app.spec               <- this file

Models bundled by the "both" build (see PACKAGING.md "The model"):
  Qwen3-ASR Bengali (~1.5 GB) + Distil-Whisper CT2 (~332 MB) +
  V5 placeholder CT2 (~238 MB int8). Point VOICE_KEYBOARD_MODELS_DIR
  at a folder holding those three model dirs, or copy them next to
  the .exe afterwards.

Milestone 1 (2026-11-28): live mic capture + Silero VAD are in the
app now. The VAD model (capture/models/silero_vad.onnx, 2.2 MB) IS
bundled by this spec (build-15, 2026-12-05 -- it used to be copied
into dist only by a post-build step in the CI workflow, so a local
build via build-windows.bat shipped without it). At runtime it is
also found next to the app (capture/models/silero_vad.onnx), in
~/.cache/voice-keyboard/, or at config vad_model_path. onnxruntime
is a hidden import on EVERY build (the transformers-only build used
to exclude it -- that would have broken the VAD there). sounddevice
is in the shared hidden imports below; its PortAudio DLL comes
inside its wheel.
"""
import os
import sys

# ---------------------------------------------------------------- engine --
BUILD_ENGINE = os.environ.get("BUILD_ENGINE", "both").strip().lower()
if BUILD_ENGINE not in ("faster-whisper", "transformers", "both"):
    raise SystemExit(
        "BUILD_ENGINE must be 'faster-whisper', 'transformers' or 'both', "
        "got %r." % BUILD_ENGINE
    )

# ------------------------------------------------------------ paths ------
# This spec lives in app/packaging/; the app root is its parent.
SPEC_DIR = os.path.dirname(os.path.abspath(SPEC))
APP_ROOT = os.path.dirname(SPEC_DIR)
MAIN_PY = os.path.join(APP_ROOT, "main.py")
if not os.path.isfile(MAIN_PY):
    raise SystemExit("Entry point not found: %s (is main.py written yet?)" % MAIN_PY)

# phone/ holds webrtc_pc.py, imported as a top-level module
# ("from webrtc_pc import ..." in phone/phone_mic_source.py), so the
# phone dir must be on the module search path for the "both" build.
PHONE_DIR = os.path.join(APP_ROOT, "phone")
PATHEX = [APP_ROOT]
if BUILD_ENGINE == "both":
    PATHEX.append(PHONE_DIR)

# Model directory: VOICE_KEYBOARD_MODELS_DIR wins, else app/models/.
MODELS_DIR = os.environ.get(
    "VOICE_KEYBOARD_MODELS_DIR", os.path.join(APP_ROOT, "models")
)
datas = []
if os.path.isdir(MODELS_DIR):
    # Bundle the models INSIDE dist/ next to the exe. They are ~2 GB in
    # total, so they are data files, not code -- onedir (not onefile)
    # keeps them as real files instead of re-unpacking ~2 GB to %TEMP%
    # on every launch.
    datas.append((MODELS_DIR, "models"))
else:
    print(
        "WARNING: model directory not found at %s -- building WITHOUT the "
        "models. Copy the model folders next to VoiceKeyboard.exe "
        "afterwards (Qwen3-ASR + Distil-Whisper CT2 + V5 fallback) or "
        "the app will fail its first-run smoke test." % MODELS_DIR
    )

# ------------------------------------------------- package data dirs ----
# (build-15, 2026-12-05 -- FIX: the frozen app needs these data
# directories as REAL folders on disk under _internal/. PyInstaller
# collects each package's .py files into the PYZ archive but NOT its
# data directories, so code that opens them by filesystem path fails
# on the PC with [WinError 3] "The system cannot find the path
# specified". Verified on Mim's PC (build-13, 2026-11-30): the Qwen
# engine failed to load because _internal/transformers/models did
# not exist, and the V5 fallback could not start either.
#   transformers/models             -- transformers 5 resolves its
#     model registry from this directory at import time.
#   features/data/fonts -- bundled Hind Siliguri (OFL) so Bengali
#     renders correctly even with no Bengali font installed.
#     Bijoy conversion is built in (features/bijoy.py); SutonnyMJ
#     itself is proprietary and is NOT bundled.
#   capture/models/silero_vad.onnx  -- Silero VAD model. The spec's
#     docstring used to say it is "NOT bundled by this spec" -- it
#     was only copied into dist by a post-build step in the CI
#     workflow, so a local build via build-windows.bat shipped
#     without it.
# Each entry is added only when present at build time; a missing one
# prints a WARNING and the build continues (the faster-whisper build
# has no transformers at all, and a dev box may not have the VAD
# model downloaded yet).
# NOTE (build-20 failure, 2026-12-12): the Bolun name/icon commit was
# made from a stale local copy of this spec and silently dropped this
# whole block; the CI bundle gate then failed on the missing files.
# Do not remove it.
def _pkg_dir(pkg_name):
    """Site-packages directory of an installed package, or None."""
    try:
        import importlib.util as _ilu
        _spec = _ilu.find_spec(pkg_name)
        if _spec is None:
            return None
        if _spec.submodule_search_locations:
            return _spec.submodule_search_locations[0]
        if _spec.origin:
            return os.path.dirname(_spec.origin)
    except Exception as _e:  # Never fail the build on the lookup.
        print("WARNING: could not locate package %s: %s" % (pkg_name, _e))
    return None


def _bundle_data_dir(src_dir, dest):
    """Append (src_dir, dest) to datas when the dir exists, else warn."""
    if src_dir and os.path.isdir(src_dir):
        datas.append((src_dir, dest))
        print("Bundling data dir: %s -> %s" % (src_dir, dest))
    else:
        print("WARNING: data dir not found, not bundled: %s" % src_dir)


_transformers_dir = _pkg_dir("transformers")
if _transformers_dir is not None:
    _bundle_data_dir(
        os.path.join(_transformers_dir, "models"), "transformers/models")

_fonts_dir = os.path.join(APP_ROOT, "features", "data", "fonts")
_bundle_data_dir(_fonts_dir, "features/data/fonts")

# বানান পরীক্ষা dictionaries (bn_BD + en_US Hunspell, GPL) -- data
# files opened by path at runtime, bundle like the VAD model.
for _dic in ("bn_BD.dic", "bn_BD.aff", "en_US.dic", "en_US.aff",
             "hi_IN.dic", "hi_IN.aff", "hi_freq.txt", "hi_extra.txt",
             "bn_freq.txt", "en_freq.txt", "bn_extra.txt", "en_extra.txt",
             # Tier-1 ur/ar authored vocab + bn/en bigram context
             # (2026-12-23: these were missing, so the frozen app
             # silently lost ur/ar extra words and bigram ranking;
             # loaders fall back to empty, never crash, which hid it).
             "ur_extra.txt", "ar_extra.txt",
             "bn_bigrams.txt", "en_bigrams.txt",
             "LICENSE-GPL-2.0.txt", "LICENSE-CC-BY-SA-4.0.txt",
             "README.md"):
    _dic_path = os.path.join(APP_ROOT, "features", "data", _dic)
    if os.path.isfile(_dic_path):
        datas.append((_dic_path, "features/data"))
        print("Bundling spell dictionary: %s" % _dic_path)
    else:
        print("WARNING: spell dictionary not found, not bundled: %s"
              % _dic_path)

_silero_onnx = os.path.join(APP_ROOT, "capture", "models", "silero_vad.onnx")
if os.path.isfile(_silero_onnx):
    datas.append((_silero_onnx, "capture/models"))
    print("Bundling Silero VAD model: %s" % _silero_onnx)
else:
    print(
        "WARNING: Silero VAD model not found, not bundled: %s "
        "(the frozen app will look for it next to the exe or in "
        "~/.cache/voice-keyboard/)" % _silero_onnx)

# Talkvia app icon (artwork from the former Bolun branding). The ICO is
# embedded as base64 text in bolun_icon_data.py (repo sync is UTF-8
# only); decode it to app.ico here so the exe carries the icon.
ICON = os.path.join(SPEC_DIR, "app.ico")
try:
    sys.path.insert(0, SPEC_DIR)
    from bolun_icon_data import write_icon as _write_bolun_icon
    _write_bolun_icon(ICON)
except Exception as _icon_exc:  # never fail the build over the icon
    print("WARNING: Talkvia icon decode failed: %s" % _icon_exc)
if not os.path.isfile(ICON):
    ICON = None

# Windows version metadata: the exe identifies as Talkvia in Explorer /
# Task Manager even though the file name stays VoiceKeyboard.exe
# (internal name kept stable for the installer/updater paths).
try:
    from PyInstaller.utils.win32.versioninfo import (
        FixedFileInfo, StringFileInfo, StringStruct, StringTable,
        VarFileInfo, VarStruct, VSVersionInfo)
    VERSION_INFO = VSVersionInfo(
        ffi=FixedFileInfo(filevers=(1, 0, 0, 0), prodvers=(1, 0, 0, 0)),
        kids=[
            StringFileInfo([StringTable("040904B0", [
                StringStruct("CompanyName", "ShopMartify"),
                StringStruct("FileDescription",
                             "Talkvia - Voice typing & grammar checker"),
                StringStruct("FileVersion", "1.0.0"),
                StringStruct("InternalName", "VoiceKeyboard"),
                StringStruct("OriginalFilename", "VoiceKeyboard.exe"),
                StringStruct("ProductName", "Talkvia"),
                StringStruct("ProductVersion", "1.0.0"),
            ])]),
            VarFileInfo([VarStruct("Translation", [1033, 1200])]),
        ])
except Exception as _ver_exc:
    print("WARNING: version info unavailable: %s" % _ver_exc)
    VERSION_INFO = None

# ------------------------------------------------- engine-specific lists --
# faster-whisper (English Distil-Whisper + V5 fallback) imports.
_FASTER_WHISPER_IMPORTS = [
    "faster_whisper",
    "ctranslate2",
    "av",
    "av.audio",
    "av.container",
    "onnxruntime",
    "tokenizers",
    "huggingface_hub",
]

# transformers (Bengali Qwen3-ASR) imports. NOTE the qwen3_asr modules:
# transformers 5.2.0 (the old pin) does NOT contain them at all, so the
# old transformers build could never load the Bengali engine. The
# combined build pins transformers 5.24.1 (see requirements-both.txt).
# NOTE av is NOT excluded here: QwenEngine decodes non-wav audio via
# av (engine/qwen_engine.py) and soundfile, so both must be bundled.
_TRANSFORMERS_IMPORTS = [
    "transformers",
    "transformers.models.whisper",
    "transformers.models.whisper.modeling_whisper",
    "transformers.models.whisper.tokenization_whisper",
    "transformers.models.whisper.feature_extraction_whisper",
    "transformers.models.whisper.processing_whisper",
    "transformers.models.qwen3_asr",
    "transformers.models.qwen3_asr.configuration_qwen3_asr",
    "transformers.models.qwen3_asr.feature_extraction_qwen3_asr",
    "transformers.models.qwen3_asr.modeling_qwen3_asr",
    "transformers.models.qwen3_asr.processing_qwen3_asr",
    "torch",
    "accelerate",
    "safetensors",
    "safetensors.torch",
    "tokenizers",
    "huggingface_hub",
    "soundfile",
    "soxr",
    "av",
    "av.audio",
    "av.container",
]

# Phone-as-mic (aiortc WebRTC PC peer, phone/webrtc_pc.py). aiortc
# 1.17.0 requires av>=14,<20 -- the shared av==16.1.0 pin satisfies
# it (verified bit-identical to av 19.0.2 on the WebRTC codec path,
# phone/VERIFICATION-2026-11-28.md section 4). Do NOT pull av 19: it breaks
# faster-whisper 1.2.1 (ARCHITECTURE.md section 3).
_PHONE_MIC_IMPORTS = [
    "aiortc",
    "aiortc.codecs",
    "aiortc.codecs.opus",
    "aioice",
    "websockets",
    "webrtc_pc",
    "phone_mic_source",
]

# Milestone 1 -- live mic capture + Silero VAD (raw onnxruntime, NOT
# the silero-vad package: that package pulls torch and would kill the
# faster-whisper build's no-torch size advantage). onnxruntime is
# needed on EVERY build, including transformers-only.
_MIC_IMPORTS = [
    "onnxruntime",
]

if BUILD_ENGINE == "faster-whisper":
    hiddenimports = _FASTER_WHISPER_IMPORTS
    # Keep torch / transformers OUT of the small build entirely.
    excludes = ["torch", "transformers", "accelerate", "torchaudio", "torchvision",
                "aiortc", "aioice"]
elif BUILD_ENGINE == "transformers":
    hiddenimports = _TRANSFORMERS_IMPORTS
    # Keep the other engine OUT of the big build (av stays: Qwen needs it).
    # onnxruntime is NOT excluded here anymore: the VAD needs it (M1).
    excludes = ["faster_whisper", "ctranslate2",
                "aiortc", "aioice"]
else:  # both -- the default: BOTH engines + phone mic, NO mutual excludes.
    hiddenimports = (
        _FASTER_WHISPER_IMPORTS
        + _TRANSFORMERS_IMPORTS
        + _PHONE_MIC_IMPORTS
    )
    excludes = []

hiddenimports += _MIC_IMPORTS

# Hidden imports needed whichever engine is chosen.
hiddenimports += [
    "PySide6",
    "PySide6.QtWidgets",
    "PySide6.QtGui",
    "PySide6.QtCore",
    # torch 2.15 (2026-11-29, build-10 run 46275887958): torch's
    # torch/utils/_config_module.py does `import unittest` at import
    # time, so `import torch` in the frozen exe fails with
    # ModuleNotFoundError when unittest is excluded. It MUST ship.
    "unittest",
    "pynput",
    "pynput.keyboard",
    "sounddevice",
    "numpy",
    # Global hotkey (main.py imports it lazily; tray works without it,
    # but the shipped build must include it for the hotkey to exist).
    "keyboard",
    # Foreground-app detection + clipboard paste on Windows
    # (vk_typing/target.py, vk_typing/typer.py). paste_text() has NO
    # fallback when win32clipboard is missing, so these must ship.
    "win32gui",
    "win32process",
    "win32api",
    "win32con",
    "win32clipboard",
    "pythoncom",
    "pywintypes",
    # UI Automation for in-place বানান পরীক্ষা marks
    # (features/uia_focus.py, lazy import; panel fallback if absent).
    "comtypes",
    "comtypes.client",
]

# Trim the bundle: test suites, Tk, and developer tooling never ship.
# NOTE: "unittest" must NOT be excluded -- torch 2.15 imports it at
# import time (torch/utils/_config_module.py:13); excluding it broke
# `import torch` in the frozen exe (build-10 run 46275887958).
excludes += [
    "tkinter",
    "pytest",
    "IPython",
    "matplotlib",
    "scipy",
    "pandas",
    "PIL",
]

block_cipher = None

# ------------------------------------------------------- MSVC runtime ----
# The frozen app must run on a PC WITHOUT the Visual C++ Redistributable
# installed. The owner's PC had none: build-5 failed there with "DLL load
# failed while importing QtWidgets", because Qt6 needs MSVCP140.dll, which
# PyInstaller does not bundle by itself. Collect the runtime DLLs from
# the build machine's System32 into the bundle (_internal/). The GitHub
# runner has the redist installed, so they are always present there; on a
# dev PC without it, warn and continue (the app then needs the redist on
# the target PC instead). (2026-11-28, build-6 fix.)
_MSVC_DLL_NAMES = (
    "msvcp140.dll",
    "msvcp140_1.dll",
    "msvcp140_2.dll",
    "vcruntime140.dll",
    "vcruntime140_1.dll",
    "concrt140.dll",
)
_MSVC_DLLS = []
if os.name == "nt":
    _system32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
    for _name in _MSVC_DLL_NAMES:
        _p = os.path.join(_system32, _name)
        if os.path.isfile(_p):
            _MSVC_DLLS.append((_p, "."))
        else:
            print("WARNING: MSVC runtime DLL not found, not bundled: %s" % _p)
    print("MSVC runtime DLLs bundled: %d of %d" % (len(_MSVC_DLLS), len(_MSVC_DLL_NAMES)))

# ------------------------------------------------------- Qt6 DLLs ------
# PySide6-Essentials wheels ship the Qt6 DLLs at the PACKAGE ROOT
# (PySide6/Qt6Core.dll, PySide6/Qt6Widgets.dll, ...). There is NO
# PySide6/Qt6/bin/ directory in the wheel, and PyInstaller collects
# them to _internal/PySide6/ (it preserves the site-packages-relative
# path; qt_rel_dir is 'PySide6' on Windows). Do NOT rely on that
# implicit bindepend step alone: run #6 (2026-11-28) proved the
# bundle gate could not even tell whether the DLLs were there, because
# it looked in the wrong directory. Collect the Qt6 DLLs explicitly,
# at dest 'PySide6', so the frozen app finds them next to the Qt*.pyd
# extensions -- which is also where PySide6/__init__.py puts the
# package dir on PATH at runtime. (2026-11-28, build-7 fix.)
_QT_DLLS = []
if os.name == "nt":
    try:
        import importlib.util as _ilu
        import glob as _glob
        _pyside6_spec = _ilu.find_spec("PySide6")
        _pyside6_dir = None
        if _pyside6_spec is not None:
            if _pyside6_spec.origin:
                _pyside6_dir = os.path.dirname(_pyside6_spec.origin)
            elif _pyside6_spec.submodule_search_locations:
                _pyside6_dir = _pyside6_spec.submodule_search_locations[0]
        if _pyside6_dir and os.path.isdir(_pyside6_dir):
            for _dll in sorted(_glob.glob(os.path.join(_pyside6_dir, "Qt6*.dll"))):
                _QT_DLLS.append((_dll, "PySide6"))
            print("Qt6 DLLs bundled: %d (from %s)" % (len(_QT_DLLS), _pyside6_dir))
        if not _QT_DLLS:
            print(
                "WARNING: no Qt6*.dll found next to PySide6 -- the frozen app "
                "will rely on PyInstaller's implicit Qt collection."
            )
    except Exception as _e:  # Never fail the build on the explicit step.
        print("WARNING: could not collect Qt6 DLLs explicitly: %s" % _e)

a = Analysis(
    [MAIN_PY],
    pathex=PATHEX,
    binaries=_MSVC_DLLS + _QT_DLLS,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="VoiceKeyboard",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # UPX is off: it breaks some signed Qt/torch DLLs and saves
    # little on an already ~1 GB bundle. Revisit only if size forces it.
    console=False,  # Tray app: no console window.
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON,
    version=VERSION_INFO,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="VoiceKeyboard",
)
