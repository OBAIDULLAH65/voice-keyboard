"""VoiceKeyboard - one-file Windows installer / updater (build-8).

Double-click VoiceKeyboard-Setup.exe and it does everything itself:
  1. Installs into %LOCALAPPDATA%\\VoiceKeyboard (no admin needed).
  2. Downloads the app zip + both model zips from the GitHub release,
     verifies them against sha256.txt, and extracts them so the layout is
         <install>\\VoiceKeyboard.exe
         <install>\\models\\qwen3-asr-bn\\...    (Bengali engine)
         <install>\\models\\distil-small-en\\... (English engine)
     No manual copying, no manual folder creation, ever.
  3. Kills a running VoiceKeyboard.exe before replacing files.
  4. Writes version.txt (the release tag) so the next launch can skip
     work that is already done.
  5. Copies itself into the install dir (the app's Update / Repair
     button launches it from there) and puts a Desktop shortcut on
     VoiceKeyboard.exe itself — click opens the app directly, no
     network check, no download, ever (build-9, Chrome-style launch).
  6. Launches VoiceKeyboard.exe and exits.

Update check: the installer targets the newest release tag. It finds it
from --tag, else from the github.com/.../releases/latest redirect, else
from DEFAULT_TAG below (stamped per-release by the workflow). If the
installed version already matches the target tag AND the exe + both
model folders are present, downloads are skipped entirely.

Stdlib only (urllib, zipfile, hashlib, ...). Console build: progress
prints are visible. No token or secret is embedded anywhere in this
file - the repo is public, so plain release URLs are all it needs.

HOSTING (decided 2026-11-29, owner): the repo WILL be public, so the
release URLs below work without authentication. If a download still
returns 404, the release is not published yet (or not public yet) -
the installer says so plainly and installs nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

REPO = "OBAIDULLAH65/voice-keyboard"
# Stamped per-release by the workflow (build-windows.yml, installer job).
# Change this line when cutting a release by hand; --tag overrides it.
DEFAULT_TAG = "build-7"

APP_ZIP = "VoiceKeyboard-app.zip"
QWEN_ZIP = "VoiceKeyboard-models-qwen.zip"
DISTIL_ZIP = "VoiceKeyboard-models-distil.zip"
SHA256_FILE = "sha256.txt"
ASSET_NAMES = (APP_ZIP, QWEN_ZIP, DISTIL_ZIP)

APP_EXE = "VoiceKeyboard.exe"
SETUP_EXE = "VoiceKeyboard-Setup.exe"
VERSION_FILE = "version.txt"

# Files the workflow itself checks after the build - if these are
# present, the models are really there (a folder name alone is not proof).
# Build-9: the FULL Qwen snapshot, not just model.safetensors — a dir
# missing tokenizer/processor files fails at AutoProcessor.from_pretrained
# (2026-11-29), so is_complete() must require all seven files.
QWEN_FILES = tuple(
    Path("models") / "qwen3-asr-bn" / name
    for name in (
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
        "processor_config.json",
        "generation_config.json",
        "chat_template.jinja",
    )
)
DISTIL_MARKER = Path("models") / "distil-small-en" / "model.bin"

USER_AGENT = "VoiceKeyboard-Setup/1.0"


def asset_url(tag: str, name: str) -> str:
    """Download URL for one release asset (no auth - see module note)."""
    return f"https://github.com/{REPO}/releases/download/{tag}/{name}"


def latest_tag() -> str | None:
    """Newest release tag via the /releases/latest redirect.

    Returns None on ANY failure (no internet, private repo 404, ...);
    the caller falls back to DEFAULT_TAG. Never raises.
    """
    url = f"https://github.com/{REPO}/releases/latest"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30) as resp:
            final = resp.geturl()
    except Exception as exc:  # noqa: BLE001 - any network failure is "no tag"
        print(f"Could not check for the newest release ({exc}); "
              f"using built-in tag {DEFAULT_TAG}.")
        return None
    tag = final.rstrip("/").rsplit("/", 1)[-1]
    if "/releases/tag/" not in final or not tag or tag == "latest":
        # A private repo (or a signed-out redirect to a login page)
        # does not land on a /releases/tag/<tag> URL.
        return None
    return tag


def fetch_text(url: str) -> str:
    """GET a small text file (sha256.txt). Raises on HTTP/network error."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read().decode("utf-8", "replace")


def parse_sha256(text: str) -> dict[str, str]:
    """Parse sha256.txt lines of the form '<name>  <hex>'."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and len(parts[1]) == 64:
            out[parts[0]] = parts[1].lower()
    return out


def download(url: str, dest: Path, label: str) -> None:
    """Download a file with MB progress prints. Raises on failure."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest, "wb") as f:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r{label}: {done / 1048576:.1f} / "
                          f"{total / 1048576:.1f} MB", end="", flush=True)
                else:
                    print(f"\r{label}: {done / 1048576:.1f} MB",
                          end="", flush=True)
    print()


def verify_sha256(path: Path, expected: str) -> bool:
    """True when the file's SHA-256 matches the expected hex digest."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest() == expected.lower()


def _safe_join(dest: Path, name: str) -> Path:
    """Join a zip member onto dest, refusing absolute paths / '..'."""
    parts = [p for p in Path(name).parts if p not in ("", ".")]
    if not parts or Path(name).is_absolute() or ".." in parts:
        raise ValueError(f"unsafe zip entry: {name!r}")
    return dest.joinpath(*parts)


def _apply_mode(target: Path, info: zipfile.ZipInfo) -> None:
    """Restore the executable bit a zip entry carried (Linux/macOS).

    On Windows this is a no-op; on Unix it keeps an extracted exe
    runnable instead of a plain data file.
    """
    mode = (info.external_attr >> 16) & 0o777
    if mode & 0o111:
        try:
            os.chmod(target, 0o755)
        except OSError:
            pass


def extract_zip(zip_path: Path, dest: Path) -> None:
    """Extract a zip normally (model zips: root folder stays as-is)."""
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = _safe_join(dest, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                _apply_mode(target, info)


def extract_app_zip(zip_path: Path, dest: Path) -> None:
    """Extract the app zip, stripping its single top folder.

    The zip holds VoiceKeyboard\\... at its root; the exe must land
    directly in <install>\\, so the first path component is dropped.
    """
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            parts = [p for p in Path(info.filename).parts if p not in ("", ".")]
            if len(parts) < 2:
                continue  # the top folder entry itself
            target = _safe_join(dest, str(Path(*parts[1:])))
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
                _apply_mode(target, info)


def kill_app() -> None:
    """Stop a running VoiceKeyboard.exe so files can be replaced.

    Windows only; errors are ignored (nothing running is normal).
    """
    if os.name != "nt":
        return
    try:
        subprocess.run(["taskkill", "/F", "/IM", APP_EXE],
                       stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=30)
    except Exception:
        pass


def default_install_dir() -> Path:
    """%LOCALAPPDATA%\\VoiceKeyboard on Windows, ~/.local/share on others."""
    base = os.environ.get("LOCALAPPDATA")
    if base:
        return Path(base) / "VoiceKeyboard"
    return Path.home() / ".local" / "share" / "VoiceKeyboard"


def default_desktop_dir() -> Path:
    """Desktop folder (USERPROFILE\\Desktop on Windows, ~/Desktop)."""
    base = os.environ.get("USERPROFILE")
    if base:
        return Path(base) / "Desktop"
    return Path.home() / "Desktop"


def installed_version(install_dir: Path) -> str | None:
    """Tag from version.txt, or None when never installed."""
    try:
        text = (install_dir / VERSION_FILE).read_text(encoding="utf-8")
    except OSError:
        return None
    tag = text.strip().splitlines()[0].strip() if text.strip() else ""
    return tag or None


def is_complete(install_dir: Path) -> bool:
    """True when the exe + both models (all marker files) are present."""
    return (
        (install_dir / APP_EXE).is_file()
        and all((install_dir / marker).is_file() for marker in QWEN_FILES)
        and (install_dir / DISTIL_MARKER).is_file()
    )


def create_shortcut(target: Path, desktop_dir: Path) -> str:
    """Desktop shortcut pointing at *target* (build-9: the app exe).

    Tries, in order: pywin32 winshell (.lnk) -> PowerShell WScript.Shell
    (.lnk) -> plain .bat launcher (last resort). Returns which path was
    used, e.g. "winshell .lnk". Raises only when every path failed.
    """
    desktop_dir.mkdir(parents=True, exist_ok=True)
    target = target.resolve()
    lnk = desktop_dir / "VoiceKeyboard.lnk"
    try:
        import winshell  # pywin32; Windows only, may be absent
        with winshell.shortcut(str(lnk)) as link:
            link.path = str(target)
            link.description = "VoiceKeyboard"
            link.working_directory = str(target.parent)
        return "winshell .lnk"
    except Exception as exc:  # noqa: BLE001 - fall through to PowerShell
        print(f"winshell shortcut failed ({exc}); trying PowerShell.")

    ps = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        f"'{str(lnk).replace(chr(39), chr(39) * 2)}'); "
        f"$s.TargetPath = '{str(target).replace(chr(39), chr(39) * 2)}'; "
        f"$s.WorkingDirectory = '{str(target.parent).replace(chr(39), chr(39) * 2)}'; "
        "$s.Description = 'VoiceKeyboard'; $s.Save()"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=60, text=True)
        if proc.returncode == 0 and lnk.is_file():
            return "powershell .lnk"
        print(f"PowerShell shortcut failed ({proc.stderr.strip()}); "
              "using .bat fallback.")
    except Exception as exc:  # noqa: BLE001 - fall through to .bat
        print(f"PowerShell shortcut failed ({exc}); using .bat fallback.")

    bat = desktop_dir / "VoiceKeyboard.bat"
    bat.write_text(f'@echo off\r\nstart "" "{target}"\r\n', encoding="utf-8")
    return "plain .bat"


def launch_app(install_dir: Path) -> bool:
    """Start VoiceKeyboard.exe detached. False when it could not start."""
    exe = install_dir / APP_EXE
    try:
        kwargs: dict = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS
        subprocess.Popen([str(exe)], **kwargs)
        return True
    except Exception as exc:  # noqa: BLE001 - install still counts
        print(f"WARNING: could not launch {exe} ({exc}). "
              "Start it from the Desktop shortcut.")
        return False


def _copy_or_download(source_dir: Path | None, tag: str,
                      workdir: Path,
                      needed: set[str] | None = None
                      ) -> tuple[dict[Path, str], dict[str, str]]:
    """Get the needed zips + sha256 map into workdir.

    Build-9 (Chrome-style launch): only the assets in *needed* are
    fetched — a repair downloads just the broken piece, never all
    three zips. None means all (first install). Local mode
    (--source-dir): copy from disk, read its sha256.txt. Network
    mode: fetch sha256.txt first (the connectivity probe), then
    download each needed zip. Returns ({name: local path},
    {name: hash}). Raises SystemExit with a message on failure -
    before ANY install file is touched, so a failed download never
    leaves a half install.
    """
    wanted = set(ASSET_NAMES) if needed is None else set(needed)
    local: dict[Path, str] = {}
    hashes: dict[str, str] = {}
    if source_dir is not None:
        missing = [n for n in sorted(wanted)
                   if not (source_dir / n).is_file()]
        if missing:
            print(f"ERROR: --source-dir is missing: {', '.join(missing)}")
            raise SystemExit(1)
        sha_path = source_dir / SHA256_FILE
        if sha_path.is_file():
            hashes = parse_sha256(sha_path.read_text(encoding="utf-8"))
        else:
            print("No sha256.txt in --source-dir; skipping hash checks.")
        for name in sorted(wanted):
            dest = workdir / name
            shutil.copy2(source_dir / name, dest)
            local[Path(name)] = str(dest)
        return local, hashes

    try:
        hashes = parse_sha256(fetch_text(asset_url(tag, SHA256_FILE)))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print("ERROR: the release files were not found (HTTP 404).")
            print("The release may not be published yet, or the repo "
                  "may not be public yet. Nothing was installed.")
        else:
            print(f"ERROR: could not reach the release page ({exc}). "
                  "Check the internet connection and try again.")
        raise SystemExit(1)
    except Exception as exc:  # noqa: BLE001 - no internet, DNS, ...
        print(f"ERROR: no connection to github.com ({exc}). "
              "Nothing was installed or changed.")
        raise SystemExit(1)

    for name in sorted(wanted):
        dest = workdir / name
        print(f"Downloading {name} ...")
        try:
            download(asset_url(tag, name), dest, name)
        except urllib.error.HTTPError as exc:
            print(f"ERROR: download of {name} failed (HTTP {exc.code}). "
                  "Nothing was installed or changed.")
            raise SystemExit(1)
        except Exception as exc:  # noqa: BLE001 - connection dropped, ...
            print(f"ERROR: download of {name} failed ({exc}). "
                  "Nothing was installed or changed.")
            raise SystemExit(1)
        local[Path(name)] = str(dest)
    return local, hashes


def install(tag: str, install_dir: Path, desktop_dir: Path,
            source_dir: Path | None) -> int:
    """Run the install/update. Returns a process exit code."""
    print(f"VoiceKeyboard installer - release {tag}")
    print(f"Install folder: {install_dir}")
    current = installed_version(install_dir)
    # Build-9 (Chrome-style launch): download ONLY what is actually
    # missing. The app zip is needed when the release differs or the
    # exe is gone; a model zip is needed only when its files are
    # incomplete on disk — a new release never re-downloads the
    # models, whose content does not change between releases. A
    # repair (same tag, one file missing) fetches just that one zip.
    need_app = current != tag or not (install_dir / APP_EXE).is_file()
    need_qwen = not all((install_dir / marker).is_file()
                        for marker in QWEN_FILES)
    need_distil = not (install_dir / DISTIL_MARKER).is_file()
    needed: set[str] = set()
    if need_app:
        needed.add(APP_ZIP)
    if need_qwen:
        needed.add(QWEN_ZIP)
    if need_distil:
        needed.add(DISTIL_ZIP)
    if not needed:
        print(f"Already up to date ({tag}); skipping downloads.")
    else:
        if current and current != tag:
            print(f"Installed version is {current}; updating to {tag}.")
        elif current:
            print(f"Installed version is already {tag}; repairing the "
                  "missing files only.")
        else:
            print("First install.")
        if not need_app:
            print("App files are already there; skipping the app download.")
        if not need_qwen:
            print("Bengali model is complete; skipping its download.")
        if not need_distil:
            print("English model is complete; skipping its download.")
        workdir = Path(tempfile.mkdtemp(prefix="vk-setup-"))
        try:
            zips, hashes = _copy_or_download(source_dir, tag, workdir,
                                              needed)
            for name in ASSET_NAMES:
                if Path(name) not in zips:
                    continue
                expected = hashes.get(name)
                if expected:
                    print(f"Checking {name} ...", end=" ", flush=True)
                    if verify_sha256(Path(zips[Path(name)]), expected):
                        print("OK")
                    else:
                        print("MISMATCH")
                        print(f"ERROR: {name} failed its SHA-256 check. "
                              "The download may be corrupt; nothing was "
                              "installed or changed.")
                        return 1
                else:
                    print(f"No hash listed for {name}; skipping check.")
            kill_app()
            models_dir = install_dir / "models"
            try:
                if APP_ZIP in needed:
                    extract_app_zip(Path(zips[Path(APP_ZIP)]), install_dir)
                if QWEN_ZIP in needed:
                    extract_zip(Path(zips[Path(QWEN_ZIP)]), models_dir)
                if DISTIL_ZIP in needed:
                    extract_zip(Path(zips[Path(DISTIL_ZIP)]), models_dir)
            except OSError:
                # A running app (or a locked file) blocked the replace:
                # kill once more and retry a single time.
                print("Replace was blocked; stopping the app and "
                      "retrying once ...")
                kill_app()
                time.sleep(2)
                try:
                    if APP_ZIP in needed:
                        extract_app_zip(Path(zips[Path(APP_ZIP)]),
                                        install_dir)
                    if QWEN_ZIP in needed:
                        extract_zip(Path(zips[Path(QWEN_ZIP)]), models_dir)
                    if DISTIL_ZIP in needed:
                        extract_zip(Path(zips[Path(DISTIL_ZIP)]), models_dir)
                except OSError as exc:
                    print(f"ERROR: install failed ({exc}). The old "
                          "version may be partly replaced; run the "
                          "installer again.")
                    return 1
            if not is_complete(install_dir):
                print("ERROR: install finished but files are missing "
                      "(exe or model markers not found). Run the "
                      "installer again.")
                return 1
            (install_dir / VERSION_FILE).write_text(tag + "\n",
                                                    encoding="utf-8")
            print(f"Installed {tag}.")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    # Build-9 (Chrome-style launch): the Desktop shortcut points at
    # VoiceKeyboard.exe DIRECTLY — click opens the app, no console,
    # no network check, no download, ever. The installer copy in the
    # install dir stays (the app's Update / Repair button launches
    # it), but it is never on the everyday launch path again.
    if getattr(sys, "frozen", False):
        mine = Path(sys.executable).resolve()
        target = (install_dir / SETUP_EXE).resolve()
        try:
            if mine != target:
                shutil.copy2(mine, target)
        except OSError as exc:
            print(f"WARNING: could not copy the installer into "
                  f"{install_dir} ({exc}); updates from the app "
                  "will need a fresh Setup.exe download.")
        shortcut_target = (install_dir / APP_EXE).resolve()
    else:
        # Dev / test run from a .py file: point the shortcut at it.
        shortcut_target = Path(__file__).resolve()

    try:
        method = create_shortcut(shortcut_target, desktop_dir)
        print(f"Desktop shortcut created ({method}).")
    except Exception as exc:  # noqa: BLE001 - shortcut is not fatal
        print(f"WARNING: could not create the Desktop shortcut ({exc}). "
              f"Run {shortcut_target} directly to open the app.")

    if launch_app(install_dir):
        print("VoiceKeyboard is starting.")
    return 0


def main(argv: list[str] | None = None) -> int:
    """CLI: --tag, --source-dir (offline test), --install-dir, --desktop-dir."""
    parser = argparse.ArgumentParser(
        prog="VoiceKeyboard-Setup",
        description="Install or update VoiceKeyboard (app + models), "
                    "then launch it. One file, no manual steps.")
    parser.add_argument("--tag", default=None,
                        help="release tag to install (default: newest "
                             "release, else the built-in tag)")
    parser.add_argument("--source-dir", default=None,
                        help="install from a local folder holding the 3 "
                             "zips + sha256.txt instead of downloading "
                             "(offline testing)")
    parser.add_argument("--install-dir", default=None,
                        help="install folder (default: "
                             "%%LOCALAPPDATA%%\\VoiceKeyboard)")
    parser.add_argument("--desktop-dir", default=None,
                        help="where the Desktop shortcut goes (default: "
                             "the user's Desktop)")
    args = parser.parse_args(argv)

    if args.tag:
        tag = args.tag
    else:
        tag = latest_tag() or DEFAULT_TAG
        if tag != DEFAULT_TAG:
            print(f"Newest release is {tag}.")

    install_dir = (Path(args.install_dir) if args.install_dir
                   else default_install_dir())
    desktop_dir = (Path(args.desktop_dir) if args.desktop_dir
                   else default_desktop_dir())
    source_dir = Path(args.source_dir) if args.source_dir else None
    return install(tag, install_dir, desktop_dir, source_dir)


if __name__ == "__main__":
    raise SystemExit(main())
