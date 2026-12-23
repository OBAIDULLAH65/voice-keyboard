"""Talkvia - one-file Windows installer / updater.

Talkvia is the product name (owner, 2026-12-23; formerly Lingvox, before that Bolun);
internal file names (VoiceKeyboard.exe, zip assets, install folder) stay stable
so updates keep working.

KEEP THIS FILE PURE ASCII: the CI stamp step reads it with
pathlib read_text() on a Windows runner (cp1252 default), so any
non-ASCII character (e.g. Bengali) fails build-installer with
UnicodeDecodeError (build-21, 2026-12-12).

Double-click Talkvia-Setup.exe and it does everything itself:
  1. Installs into %LOCALAPPDATA%\\VoiceKeyboard (no admin needed).
  2. The release installer EMBEDS the whole payload (app + both
     models, owner order 2026-12-12: one professional installer file,
     click -> installs inside, no visible zip downloads). It verifies
     the embedded parts against sha256.txt and extracts them so the
     layout is
         <install>\\VoiceKeyboard.exe
         <install>\\models\\qwen3-asr-bn\\...    (Bengali engine)
         <install>\\models\\distil-small-en\\... (English engine)
     No manual copying, no manual folder creation, ever.
  3. Kills a running VoiceKeyboard.exe before replacing files.
  4. Writes version.txt (the release tag) so the next launch can skip
     work that is already done.
  5. Copies itself into the install dir (the app's Update / Repair
     button launches it from there) and puts a Desktop shortcut on
     VoiceKeyboard.exe itself -- click opens the app directly, no
     network check, no download, ever (build-9, Chrome-style launch).
  6. Shows a Finish screen with an "Open Talkvia" button.

Build-13: a real window, not a black console. The installer is frozen
windowed (PyInstaller --windowed), so it shows a Tkinter window with a
status line, a determinate progress bar during downloads, and a log
pane. Downloads run in a worker thread; the window stays responsive.
Every status line is also written to %APPDATA%\\VoiceKeyboard\\
installer.log -- the installer never depends on stdout (a windowed exe
has no console at all; sys.stdout may be None).

Stdlib only (urllib, zipfile, hashlib, tkinter, ...). No token or
secret is embedded anywhere in this file - the repo is public, so
plain release URLs are all it needs.

HOSTING (decided 2026-11-29, owner): the repo WILL be public, so the
release URLs below work without authentication. If a download still
returns 404, the release is not published yet (or not public yet) -
the installer says so plainly and installs nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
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
# Build-9: the FULL Qwen snapshot, not just model.safetensors -- a dir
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

USER_AGENT = "Talkvia-Setup/1.0"

PAYLOAD_DIRNAME = "payload"
# The slim updater copy embedded inside the full installer, placed in
# the install dir for Update/Repair + --auto-update (the full 1.9 GB
# installer itself is never copied there).
SLIM_SETUP_NAME = "VoiceKeyboard-Setup.exe"


def embedded_payload_dir() -> Path | None:
    """Folder holding the embedded payload, or None for a slim build.

    PyInstaller onefile unpacks --add-data files under sys._MEIPASS;
    a payload/ folder next to the exe (or this file, in dev) also
    counts, which is how the offline test simulates the full
    installer. The payload is complete only when all three parts and
    sha256.txt are present.
    """
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / PAYLOAD_DIRNAME)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent
                          / PAYLOAD_DIRNAME)
    candidates.append(Path(__file__).resolve().parent / PAYLOAD_DIRNAME)
    for cand in candidates:
        if all((cand / name).is_file()
               for name in ASSET_NAMES + (SHA256_FILE,)):
            return cand
    return None


def _ensure_stdio() -> None:
    """A windowed (frozen --windowed) exe has no console: sys.stdout
    is None, and argparse --help / any print would crash on it.
    Point a missing or broken std stream at devnull so the process
    can still start, print --help and exit 0. Called at import time.
    """
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name, None)
        broken = stream is None
        if not broken:
            try:
                stream.write("")
                stream.flush()
            except Exception:
                broken = True
        if broken:
            try:
                setattr(sys, name, open(os.devnull, "w",
                                        encoding="utf-8", errors="replace"))
            except Exception:
                pass


_ensure_stdio()


def _safe_print(*args, **kwargs) -> None:
    """print() that never raises (windowed exe, closed console, ...)."""
    try:
        print(*args, **kwargs)
    except Exception:
        pass


# ----------------------------------------------------------------------
# Logging: every status line lands in installer.log, whatever the UI.
# ----------------------------------------------------------------------

def _log_file_path() -> Path:
    """%APPDATA%\\VoiceKeyboard\\installer.log on Windows, else
    ~/.local/share/VoiceKeyboard/installer.log."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "VoiceKeyboard" / "installer.log"
    return Path.home() / ".local" / "share" / "VoiceKeyboard" / "installer.log"


class _FileLog:
    """Append-only timestamped log file. Never raises."""

    def __init__(self) -> None:
        self.path = _log_file_path()
        self._fh = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(self.path, "a", encoding="utf-8",
                            errors="replace")
        except OSError:
            try:
                self.path = (Path(tempfile.gettempdir())
                             / "VoiceKeyboard-installer.log")
                self._fh = open(self.path, "a", encoding="utf-8",
                                errors="replace")
            except OSError:
                self._fh = None

    def write(self, msg: str) -> None:
        if self._fh is None:
            return
        try:
            self._fh.write(time.strftime("[%Y-%m-%d %H:%M:%S] ")
                           + msg + "\n")
            self._fh.flush()
        except OSError:
            pass


_FILELOG: _FileLog | None = None
_FILELOG_LOCK = threading.Lock()


def _filelog() -> _FileLog:
    global _FILELOG
    if _FILELOG is None:
        with _FILELOG_LOCK:
            if _FILELOG is None:
                _FILELOG = _FileLog()
    return _FILELOG


# ----------------------------------------------------------------------
# Reporter: the install logic talks to a reporter; the UI (GUI window
# or headless console) decides what happens with each line.
# ----------------------------------------------------------------------

class _HeadlessReporter:
    """Console mode: log file + stdout prints (where a console exists)."""

    def info(self, msg: str) -> None:
        _filelog().write(msg)
        _safe_print(msg)

    def phase(self, msg: str) -> None:
        _filelog().write(msg)
        _safe_print(msg)

    def progress(self, done: int, total: int, label: str) -> None:
        if total:
            _safe_print(f"\r{label}: {done / 1048576:.1f} / "
                        f"{total / 1048576:.1f} MB", end="", flush=True)
        else:
            _safe_print(f"\r{label}: {done / 1048576:.1f} MB",
                        end="", flush=True)

    def error(self, msg: str) -> None:
        _filelog().write("ERROR: " + msg)
        _safe_print("ERROR: " + msg)


class _GuiReporter:
    """Window mode: log file + events into the GUI queue (the window
    polls the queue from the UI thread; the worker never touches a
    widget). Progress lines are NOT written to the log file (one per
    MB would spam it); the phase line already names the download."""

    def __init__(self, event_queue: queue.Queue) -> None:
        self.queue = event_queue

    def info(self, msg: str) -> None:
        _filelog().write(msg)
        self.queue.put(("log", msg))

    def phase(self, msg: str) -> None:
        _filelog().write(msg)
        self.queue.put(("phase", msg))

    def progress(self, done: int, total: int, label: str) -> None:
        self.queue.put(("progress", done, total, label))

    def error(self, msg: str) -> None:
        _filelog().write("ERROR: " + msg)
        self.queue.put(("error", msg))


_REPORTER = None


def _set_reporter(reporter) -> None:
    global _REPORTER
    _REPORTER = reporter


def _reporter():
    global _REPORTER
    if _REPORTER is None:
        _REPORTER = _HeadlessReporter()
    return _REPORTER


def _info(msg: str) -> None:
    _reporter().info(msg)


def _phase(msg: str) -> None:
    _reporter().phase(msg)


def _progress(done: int, total: int, label: str) -> None:
    _reporter().progress(done, total, label)


def _error(msg: str) -> None:
    _reporter().error(msg)


# ----------------------------------------------------------------------
# Install logic (unchanged from build-12 except prints -> reporter).
# ----------------------------------------------------------------------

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
        _info(f"Could not check for the newest release ({exc}); "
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
    """Download a file, reporting MB progress. Raises on failure."""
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
                _progress(done, total, label)
    _progress(total, total, label)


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


def start_menu_dir() -> Path | None:
    """Start-menu Programs folder (Windows), else None."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return (Path(appdata) / "Microsoft" / "Windows" / "Start Menu"
                / "Programs")
    return None


def remove_old_shortcuts(dirs) -> None:
    """Drop pre-Talkvia shortcuts so only the Talkvia icon remains."""
    for folder in dirs:
        if folder is None:
            continue
        for name in ("VoiceKeyboard.lnk", "VoiceKeyboard.bat",
                     "Bolun.lnk", "Bolun.bat",
                     "Lingvox.lnk", "Lingvox.bat"):
            try:
                (folder / name).unlink(missing_ok=True)
            except OSError:
                pass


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


def create_shortcut(target: Path, desktop_dir: Path,
                    icon: Path | None = None) -> str:
    """Talkvia shortcut pointing at *target* (the app exe).

    Tries, in order: pywin32 winshell (.lnk) -> PowerShell WScript.Shell
    (.lnk) -> plain .bat launcher (last resort). Returns which path was
    used, e.g. "winshell .lnk". Raises only when every path failed.
    """
    desktop_dir.mkdir(parents=True, exist_ok=True)
    target = target.resolve()
    lnk = desktop_dir / "Talkvia.lnk"
    try:
        import winshell  # pywin32; Windows only, may be absent
        with winshell.shortcut(str(lnk)) as link:
            link.path = str(target)
            link.description = "Talkvia - Voice typing & grammar checker"
            link.working_directory = str(target.parent)
            if icon is not None:
                try:
                    link.icon_location = (str(icon), 0)
                except Exception:
                    pass
        return "winshell .lnk"
    except Exception as exc:  # noqa: BLE001 - fall through to PowerShell
        _info(f"winshell shortcut failed ({exc}); trying PowerShell.")

    ps = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut("
        f"'{str(lnk).replace(chr(39), chr(39) * 2)}'); "
        f"$s.TargetPath = '{str(target).replace(chr(39), chr(39) * 2)}'; "
        f"$s.WorkingDirectory = '{str(target.parent).replace(chr(39), chr(39) * 2)}'; "
        "$s.Description = 'Talkvia - Voice typing & grammar checker'; "
        + (f"$s.IconLocation = '{str(icon).replace(chr(39), chr(39) * 2)},0'; "
           if icon is not None else "")
        + "$s.Save()"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=60, text=True)
        if proc.returncode == 0 and lnk.is_file():
            return "powershell .lnk"
        _info(f"PowerShell shortcut failed ({proc.stderr.strip()}); "
              "using .bat fallback.")
    except Exception as exc:  # noqa: BLE001 - fall through to .bat
        _info(f"PowerShell shortcut failed ({exc}); using .bat fallback.")

    bat = desktop_dir / "Talkvia.bat"
    bat.write_text(f'@echo off\r\nstart "" "{target}"\r\n', encoding="utf-8")
    return "plain .bat"


# Talkvia app icon, embedded (same payload as bolun_icon_data.py; the
# installer is frozen standalone, so it cannot import the sibling
# module). Written into the install folder as bolun.ico and used as
# the Desktop / Start-menu shortcut icon.
import base64 as _base64

_ICON_ICO_B64 = (
    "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"
    "3gh+d/x/HeNuKB7E4m8AAAAASUVORK5CYII="

)


def write_app_icon(install_dir: Path) -> Path | None:
    """Write bolun.ico into the install folder. None on failure
    (shortcuts then fall back to the exe's own icon)."""
    try:
        dest = install_dir / "bolun.ico"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(_base64.b64decode(_ICON_ICO_B64))
        return dest
    except Exception as exc:  # noqa: BLE001 - icon is not fatal
        _info(f"WARNING: could not write the Talkvia icon ({exc}).")
        return None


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
        _info(f"WARNING: could not launch {exe} ({exc}). "
              "Start it from the Desktop shortcut.")
        return False


def _copy_or_download(source_dir: Path | None, tag: str,
                      workdir: Path,
                      needed: set[str] | None = None
                      ) -> tuple[dict[Path, str], dict[str, str]]:
    """Get the needed zips + sha256 map into workdir.

    Build-9 (Chrome-style launch): only the assets in *needed* are
    fetched -- a repair downloads just the broken piece, never all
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
            _error(f"--source-dir is missing: {', '.join(missing)}")
            raise SystemExit(1)
        sha_path = source_dir / SHA256_FILE
        if sha_path.is_file():
            hashes = parse_sha256(sha_path.read_text(encoding="utf-8"))
        else:
            _info("No sha256.txt in --source-dir; skipping hash checks.")
        for name in sorted(wanted):
            dest = workdir / name
            shutil.copy2(source_dir / name, dest)
            local[Path(name)] = str(dest)
        return local, hashes

    try:
        hashes = parse_sha256(fetch_text(asset_url(tag, SHA256_FILE)))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            _error("The release files were not found (HTTP 404). "
                   "The release may not be published yet, or the repo "
                   "may not be public yet. Nothing was installed.")
        else:
            _error(f"Could not reach the release page ({exc}). "
                   "Check the internet connection and try again.")
        raise SystemExit(1)
    except Exception as exc:  # noqa: BLE001 - no internet, DNS, ...
        _error(f"No connection to github.com ({exc}). "
               "Nothing was installed or changed.")
        raise SystemExit(1)

    for name in sorted(wanted):
        dest = workdir / name
        _phase("Preparing Talkvia ...")
        try:
            download(asset_url(tag, name), dest, "Talkvia")
        except urllib.error.HTTPError as exc:
            _error(f"Download of {name} failed (HTTP {exc.code}). "
                   "Nothing was installed or changed.")
            raise SystemExit(1)
        except Exception as exc:  # noqa: BLE001 - connection dropped, ...
            _error(f"Download of {name} failed ({exc}). "
                   "Nothing was installed or changed.")
            raise SystemExit(1)
        local[Path(name)] = str(dest)
    return local, hashes


def install(tag: str, install_dir: Path, desktop_dir: Path,
            source_dir: Path | None, reporter=None,
            auto_launch: bool = True) -> int:
    """Run the install/update. Returns a process exit code.

    reporter: a _HeadlessReporter / _GuiReporter (default: headless).
    auto_launch: False in GUI mode -- the Finish screen's
    "Open Talkvia" button launches the app instead, so the
    user sees the result first.
    """
    if reporter is not None:
        _set_reporter(reporter)
    if source_dir is None:
        payload = embedded_payload_dir()
        if payload is not None:
            source_dir = payload
            if tag != DEFAULT_TAG:
                _info(f"Embedded payload is {DEFAULT_TAG}; "
                      f"installing it now, auto-update will "
                      f"move to {tag} by itself.")
                tag = DEFAULT_TAG
    _info(f"Talkvia installer - release {tag}")
    _info(f"Install folder: {install_dir}")
    current = installed_version(install_dir)
    # Build-9 (Chrome-style launch): download ONLY what is actually
    # missing. The app zip is needed when the release differs or the
    # exe is gone; a model zip is needed only when its files are
    # incomplete on disk -- a new release never re-downloads the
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
        _info(f"Already up to date ({tag}); skipping downloads.")
    else:
        if current and current != tag:
            _info(f"Installed version is {current}; updating to {tag}.")
        elif current:
            _info("Installed version is already "
                  f"{tag}; repairing the missing files only.")
        else:
            _info("First install.")
        if not need_app:
            _info("App files are already there; skipping the app download.")
        if not need_qwen:
            _info("Bengali model is complete; skipping its download.")
        if not need_distil:
            _info("English model is complete; skipping its download.")
        workdir = Path(tempfile.mkdtemp(prefix="vk-setup-"))
        try:
            zips, hashes = _copy_or_download(source_dir, tag, workdir,
                                              needed)
            for name in ASSET_NAMES:
                if Path(name) not in zips:
                    continue
                expected = hashes.get(name)
                if expected:
                    _phase("Checking files ...")
                    if verify_sha256(Path(zips[Path(name)]), expected):
                        _info("File check OK.")
                    else:
                        _error(f"{name} failed its SHA-256 check. "
                               "The download may be corrupt; nothing was "
                               "installed or changed.")
                        return 1
                else:
                    _info("No hash listed; skipping check.")
            kill_app()
            models_dir = install_dir / "models"
            try:
                _phase("Installing Talkvia ...")
                if APP_ZIP in needed:
                    extract_app_zip(Path(zips[Path(APP_ZIP)]), install_dir)
                if QWEN_ZIP in needed:
                    extract_zip(Path(zips[Path(QWEN_ZIP)]), models_dir)
                if DISTIL_ZIP in needed:
                    extract_zip(Path(zips[Path(DISTIL_ZIP)]), models_dir)
            except OSError:
                # A running app (or a locked file) blocked the replace:
                # kill once more and retry a single time.
                _info("Replace was blocked; stopping the app and "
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
                    _error(f"Install failed ({exc}). The old "
                           "version may be partly replaced; run the "
                           "installer again.")
                    return 1
            if not is_complete(install_dir):
                _error("Install finished but files are missing "
                       "(exe or model markers not found). Run the "
                       "installer again.")
                return 1
            (install_dir / VERSION_FILE).write_text(tag + "\n",
                                                    encoding="utf-8")
            _info(f"Installed {tag}.")
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    # Build-9 (Chrome-style launch): the Desktop shortcut points at
    # VoiceKeyboard.exe DIRECTLY -- click opens the app, no console,
    # no network check, no download, ever. The installer copy in the
    # install dir stays (the app's Update / Repair button launches
    # it), but it is never on the everyday launch path again.
    if getattr(sys, "frozen", False):
        mine = Path(sys.executable).resolve()
        target = (install_dir / SETUP_EXE).resolve()
        # Full installer: place the embedded SLIM updater copy, never
        # the 1.9 GB installer itself. Slim build: copy itself.
        slim = None
        payload = embedded_payload_dir()
        if payload is not None and (payload / SLIM_SETUP_NAME).is_file():
            slim = payload / SLIM_SETUP_NAME
        try:
            if slim is not None:
                if slim.resolve() != target:
                    shutil.copy2(slim, target)
            elif mine != target and mine.stat().st_size < 200_000_000:
                shutil.copy2(mine, target)
            elif mine != target:
                _info("WARNING: no slim updater copy embedded; "
                      "updates from the app will need a fresh "
                      "Talkvia-Setup.exe download.")
        except OSError as exc:
            _info(f"WARNING: could not copy the installer into "
                  f"{install_dir} ({exc}); updates from the app "
                  "will need a fresh Setup.exe download.")
        shortcut_target = (install_dir / APP_EXE).resolve()
    else:
        # Dev / test run from a .py file: point the shortcut at it.
        shortcut_target = Path(__file__).resolve()

    icon = write_app_icon(install_dir)
    menu_dir = start_menu_dir()
    remove_old_shortcuts([desktop_dir, menu_dir])
    try:
        method = create_shortcut(shortcut_target, desktop_dir, icon)
        _info(f"Desktop shortcut 'Talkvia' created ({method}).")
    except Exception as exc:  # noqa: BLE001 - shortcut is not fatal
        _info(f"WARNING: could not create the Desktop shortcut ({exc}). "
              f"Run {shortcut_target} directly to open Talkvia.")
    if menu_dir is not None:
        try:
            method = create_shortcut(shortcut_target, menu_dir, icon)
            _info(f"Start-menu shortcut 'Talkvia' created ({method}).")
        except Exception as exc:  # noqa: BLE001 - not fatal
            _info(f"WARNING: could not create the Start-menu "
                  f"shortcut ({exc}).")

    if auto_launch:
        if launch_app(install_dir):
            _info("Talkvia is starting.")
    return 0


# ----------------------------------------------------------------------
# GUI (Tkinter/ttk, stdlib only -- no PySide6/Qt in the installer).
# The install runs in a worker thread; the window polls a queue with
# after() and never blocks. The worker never touches a widget.
# ----------------------------------------------------------------------

def _message_box(text: str) -> None:
    """Native Windows message box (stdlib ctypes). Silent elsewhere."""
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text,
                                         "Talkvia Setup", 0x10)
    except Exception:
        pass


class _InstallerWindow:
    """The installer window: title, status line, progress bar, log
    pane, and a Finish screen with an Open button. Created in the UI
    thread; the install itself runs in a daemon worker thread."""

    def __init__(self, root, tag: str, install_dir: Path,
                 desktop_dir: Path, source_dir: Path | None) -> None:
        import tkinter as tk
        from tkinter import ttk

        self._tk = tk
        self.root = root
        self.tag = tag
        self.install_dir = install_dir
        self.desktop_dir = desktop_dir
        self.source_dir = source_dir
        self.events: queue.Queue = queue.Queue()
        self.exit_code = 1
        self.done = False

        root.title("Talkvia Setup")
        root.geometry("540x420")
        root.resizable(False, False)
        try:
            root.attributes("-topmost", True)
            root.after(1500, lambda: root.attributes("-topmost", False))
        except Exception:
            pass

        pad = {"padx": 16, "pady": 4}
        title = tk.Label(root, text="Talkvia Setup",
                         font=("Segoe UI", 16, "bold"), anchor="w")
        title.pack(fill="x", **pad)
        subtitle = tk.Label(
            root, text="Installing Talkvia and its voice models. "
                       "This takes a few minutes on first install.",
            font=("Segoe UI", 10), anchor="w", wraplength=500,
            justify="left")
        subtitle.pack(fill="x", **pad)

        self.status_var = tk.StringVar(value="Starting...")
        self.status = tk.Label(root, textvariable=self.status_var,
                               font=("Segoe UI", 11), anchor="w",
                               wraplength=500, justify="left")
        self.status.pack(fill="x", **pad)

        self.bar = ttk.Progressbar(root, orient="horizontal",
                                   length=500, mode="determinate",
                                   maximum=100)
        self.bar.pack(fill="x", **pad)

        log_label = tk.Label(root, text="Details:", anchor="w",
                             font=("Segoe UI", 10, "bold"))
        log_label.pack(fill="x", **pad)
        self.log_text = tk.Text(root, height=10, width=62,
                                font=("Consolas", 9), state="disabled",
                                wrap="none")
        self.log_text.pack(fill="both", expand=True, **pad)
        self._log_lines = 0

        btn_row = tk.Frame(root)
        btn_row.pack(fill="x", padx=16, pady=10)
        self.open_button = tk.Button(
            btn_row, text="Open Talkvia",
            font=("Segoe UI", 11, "bold"), state="disabled",
            command=self._on_open)
        self.open_button.pack(side="right", padx=(8, 0))
        self.finish_button = tk.Button(
            btn_row, text="Finish", font=("Segoe UI", 11),
            state="disabled", command=self._on_finish)
        self.finish_button.pack(side="right")

        self.worker = threading.Thread(target=self._run_install,
                                       daemon=True)
        self.worker.start()
        root.after(100, self._poll)

    # -- worker thread -------------------------------------------------
    def _run_install(self) -> None:
        reporter = _GuiReporter(self.events)
        try:
            code = install(self.tag, self.install_dir, self.desktop_dir,
                           self.source_dir, reporter=reporter,
                           auto_launch=False)
        except SystemExit as exc:
            code = int(exc.code or 1)
            reporter.error(f"Installation stopped (exit {code}).")
        except Exception as exc:  # noqa: BLE001 - show it, don't crash
            code = 1
            reporter.error(f"Installation failed: {exc}")
        self.events.put(("done", code, None))

    # -- UI thread -----------------------------------------------------
    def _append_log(self, msg: str) -> None:
        self.log_text.configure(state="normal")
        self.log_text.insert("end", msg + "\n")
        self._log_lines += 1
        if self._log_lines > 300:  # keep the pane bounded
            self.log_text.delete("1.0", "100.0")
            self._log_lines -= 100
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _set_status(self, msg: str, color: str | None = None) -> None:
        self.status_var.set(msg)
        if color:
            self.status.configure(fg=color)

    def _show_determinate(self, done: int, total: int,
                          label: str) -> None:
        if self.bar["mode"] != "determinate":
            try:
                self.bar.stop()
            except Exception:
                pass
            self.bar.configure(mode="determinate")
        pct = (100.0 * done / total) if total else 0.0
        self.bar["value"] = pct
        if total:
            self._set_status(f"{label}: {done / 1048576:.1f} / "
                             f"{total / 1048576:.1f} MB ({pct:.0f}%)")
        else:
            self._set_status(f"{label}: {done / 1048576:.1f} MB")

    def _show_phase(self, msg: str) -> None:
        if self.bar["mode"] != "indeterminate":
            self.bar.configure(mode="indeterminate")
            try:
                self.bar.start(10)
            except Exception:
                pass
        self._set_status(msg)

    def _poll(self) -> None:
        while True:
            try:
                event = self.events.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "log":
                self._append_log(event[1])
            elif kind == "phase":
                self._append_log(event[1])
                self._show_phase(event[1])
            elif kind == "progress":
                self._show_determinate(event[1], event[2], event[3])
            elif kind == "error":
                self._append_log("ERROR: " + event[1])
                self._set_status(event[1], color="#d93025")
            elif kind == "done":
                self._finish(event[1])
        if not self.done:
            self.root.after(100, self._poll)

    def _finish(self, code: int) -> None:
        self.done = True
        self.exit_code = code
        try:
            self.bar.stop()
        except Exception:
            pass
        self.bar.configure(mode="determinate")
        if code == 0:
            self.bar["value"] = 100
            self._set_status("Installation complete.",
                             color="#137333")
            self._append_log("Installation complete.")
            self._append_log(f"Log: {_filelog().path}")
            self.open_button.configure(state="normal")
            self.finish_button.configure(state="normal")
            self.open_button.focus_set()
        else:
            self.bar["value"] = 0
            self._set_status("Installation failed -- see the log below.",
                             color="#d93025")
            self._append_log(f"Log: {_filelog().path}")
            self.finish_button.configure(text="Close", state="normal")

    def _on_open(self) -> None:
        if launch_app(self.install_dir):
            self.root.destroy()
        else:
            self._set_status("Could not start Talkvia. "
                             "Use the Desktop shortcut.",
                             color="#d93025")

    def _on_finish(self) -> None:
        self.root.destroy()


def _run_gui(tag: str, install_dir: Path, desktop_dir: Path,
             source_dir: Path | None) -> int:
    """Build the window and run it. Raises on any Tk failure so the
    caller can fall back to headless mode. Returns the exit code."""
    import tkinter as tk

    root = tk.Tk()
    win = _InstallerWindow(root, tag, install_dir, desktop_dir, source_dir)
    root.mainloop()
    return win.exit_code


def _gui_smoke_test() -> int:
    """CI check: prove a Tk window can be created and drawn, then
    close it. Writes installer-gui-smoke-result.txt in the CWD and
    returns 0/1. Used by the workflow with continue-on-error (a
    headless runner may legitimately have no display)."""
    result_path = Path.cwd() / "installer-gui-smoke-result.txt"
    try:
        import tkinter as tk
        from tkinter import ttk

        root = tk.Tk()
        root.title("Talkvia Setup")
        root.geometry("540x420")
        tk.Label(root, text="Talkvia Setup").pack()
        bar = ttk.Progressbar(root, orient="horizontal", length=500,
                              mode="determinate", maximum=100)
        bar.pack()
        bar["value"] = 50
        root.update()
        root.after(600, root.destroy)
        root.mainloop()
        result_path.write_text(
            "GUI-SMOKE-TEST-OK tkinter=" + str(tk.TkVersion) + "\n",
            encoding="utf-8")
        return 0
    except Exception as exc:  # noqa: BLE001 - the file carries the why
        try:
            result_path.write_text(
                f"GUI-SMOKE-TEST-FAILED: {exc}\n", encoding="utf-8")
        except OSError:
            pass
        return 1


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    """CLI: --tag, --source-dir (offline test), --install-dir,
    --desktop-dir, --headless, --gui-smoke-test."""
    parser = argparse.ArgumentParser(
        prog="Talkvia-Setup",
        description="Install or update Talkvia (app + models), "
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
    parser.add_argument("--auto-update", action="store_true",
                        help="silent self-update: no window, download "
                             "only what changed (models/settings "
                             "kept), replace, relaunch Talkvia. The "
                             "app launches this itself when a new "
                             "version exists; the owner never "
                             "uninstalls/reinstalls.")
    parser.add_argument("--headless", action="store_true",
                        help="install without a window (log file + "
                             "console output only)")
    parser.add_argument("--gui-smoke-test", action="store_true",
                        help="CI only: open the installer window briefly "
                             "and exit; writes "
                             "installer-gui-smoke-result.txt")
    args = parser.parse_args(argv)

    _filelog()  # create the log file first; every line after lands in it
    _set_reporter(_HeadlessReporter())

    if args.gui_smoke_test:
        return _gui_smoke_test()

    if args.tag:
        tag = args.tag
    else:
        tag = latest_tag() or DEFAULT_TAG
        if tag != DEFAULT_TAG:
            _info(f"Newest release is {tag}.")

    install_dir = (Path(args.install_dir) if args.install_dir
                   else default_install_dir())
    desktop_dir = (Path(args.desktop_dir) if args.desktop_dir
                   else default_desktop_dir())
    source_dir = Path(args.source_dir) if args.source_dir else None

    if args.auto_update:
        _info(f"Talkvia auto-update to {tag} (silent).")
        return install(tag, install_dir, desktop_dir, source_dir,
                       reporter=_HeadlessReporter(), auto_launch=True)

    if args.headless:
        return install(tag, install_dir, desktop_dir, source_dir,
                       reporter=_HeadlessReporter(), auto_launch=True)

    # Default: the GUI window. If no window can open (no display in a
    # dev run, tkinter missing in a frozen build), fall back to the
    # headless install and -- on Windows -- say so in a message box on
    # failure, so a failed install is never silent.
    try:
        return _run_gui(tag, install_dir, desktop_dir, source_dir)
    except Exception as exc:  # noqa: BLE001 - fall back, don't crash
        _info(f"Could not open the installer window ({exc}); "
              "installing without a window.")
        code = install(tag, install_dir, desktop_dir, source_dir,
                       reporter=_HeadlessReporter(), auto_launch=True)
        if code != 0:
            _message_box("Talkvia install failed.\n\nLog: "
                         f"{_filelog().path}")
        return code


if __name__ == "__main__":
    raise SystemExit(main())
