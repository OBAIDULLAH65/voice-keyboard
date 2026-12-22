"""Build the Lingvox installers on the Windows CI runner.

Owner order (2026-12-12): ONE professional installer file - the user
downloads Lingvox-Setup.exe, clicks it, everything installs inside.
No visible zip downloads, no parts.

This script builds, in order:
  1. dist/VoiceKeyboard-Setup.exe - the SLIM updater (12 MB). It is
     embedded inside the full installer and placed in the install
     dir for Update/Repair + silent --auto-update.
  2. dist/Lingvox-Setup.exe - the FULL installer with the whole
     payload embedded (app + Bengali model + English model + the
     slim updater). Measured build-23 payload: 1,922,959,739 bytes
     total release assets, so the full installer is ~1.93 GB -
     under GitHub's 2 GiB per-asset limit with ~215 MB headroom.
     The build FAILS here if the result would cross that limit,
     instead of producing an asset GitHub refuses.

Inputs (repo root, downloaded by the workflow from the release the
build-windows job just created):
  VoiceKeyboard-app.zip, VoiceKeyboard-models-qwen.zip,
  VoiceKeyboard-models-distil.zip, sha256.txt

Pure ASCII only (CI reads packaging files under cp1252 - build-21).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAYLOAD = ROOT / "payload"
DIST = ROOT / "dist"
PARTS = (
    "VoiceKeyboard-app.zip",
    "VoiceKeyboard-models-qwen.zip",
    "VoiceKeyboard-models-distil.zip",
    "sha256.txt",
)
GITHUB_ASSET_LIMIT = 2 * 1024 ** 3  # 2 GiB per release asset


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def pyinstaller(name: str, extra: list[str]) -> Path:
    icon = ROOT / "packaging" / "bolun.ico"
    cmd = [sys.executable, "-m", "PyInstaller", "--onefile",
           "--windowed", "--noconfirm", "--name", name]
    if icon.is_file():
        cmd += ["--icon", str(icon)]
    cmd += extra + ["packaging/installer.py"]
    run(cmd)
    exe = DIST / (name + ".exe")
    if not exe.is_file():
        raise SystemExit(f"missing build output: {exe}")
    print(f"{exe.name}: {exe.stat().st_size:,} bytes")
    return exe


def main() -> int:
    missing = [n for n in PARTS if not (ROOT / n).is_file()]
    if missing:
        raise SystemExit(
            "payload parts missing in repo root: " + ", ".join(missing)
            + " (workflow must download them from the release first)")

    # 1. Slim updater first - it goes inside the full installer.
    slim = pyinstaller("VoiceKeyboard-Setup", [])

    # 2. Stage the payload exactly as installer.embedded_payload_dir
    #    expects it: payload/<parts> + payload/VoiceKeyboard-Setup.exe
    if PAYLOAD.exists():
        shutil.rmtree(PAYLOAD)
    PAYLOAD.mkdir()
    total = 0
    for name in PARTS:
        shutil.copy2(ROOT / name, PAYLOAD / name)
        total += (PAYLOAD / name).stat().st_size
    shutil.copy2(slim, PAYLOAD / "VoiceKeyboard-Setup.exe")
    total += slim.stat().st_size
    print(f"payload total: {total:,} bytes "
          f"({total / 1024 ** 3:.3f} GiB)")

    # 3. Full one-file installer with the payload embedded.
    #    --add-data separator is ';' on Windows.
    full = pyinstaller(
        "Lingvox-Setup",
        ["--add-data", f"payload{os.pathsep}payload"])

    size = full.stat().st_size
    print(f"Lingvox-Setup.exe: {size:,} bytes "
          f"({size / 1024 ** 3:.3f} GiB), "
          f"headroom to 2 GiB: "
          f"{(GITHUB_ASSET_LIMIT - size) / 1e6:.0f} MB")
    if size >= GITHUB_ASSET_LIMIT:
        raise SystemExit(
            "Lingvox-Setup.exe crosses GitHub's 2 GiB asset limit - "
            "payload must shrink before this can ship")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
