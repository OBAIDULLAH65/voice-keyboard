"""VoiceKeyboard - one-file Windows installer / updater (build-13).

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
     VoiceKeyboard.exe itself -- click opens the app directly, no
     network check, no download, ever (build-9, Chrome-style launch).
  6. Shows a Finish screen with an "Open VoiceKeyboard" button.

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

USER_AGENT = "VoiceKeyboard-Setup/1.0"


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
        _info(f"winshell shortcut failed ({exc}); trying PowerShell.")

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
        _info(f"PowerShell shortcut failed ({proc.stderr.strip()}); "
              "using .bat fallback.")
    except Exception as exc:  # noqa: BLE001 - fall through to .bat
        _info(f"PowerShell shortcut failed ({exc}); using .bat fallback.")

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
        _phase(f"Downloading {name} ...")
        try:
            download(asset_url(tag, name), dest, name)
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
    "Open VoiceKeyboard" button launches the app instead, so the
    user sees the result first.
    """
    if reporter is not None:
        _set_reporter(reporter)
    _info(f"VoiceKeyboard installer - release {tag}")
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
                    _phase(f"Checking {name} ...")
                    if verify_sha256(Path(zips[Path(name)]), expected):
                        _info(f"{name}: SHA-256 OK")
                    else:
                        _error(f"{name} failed its SHA-256 check. "
                               "The download may be corrupt; nothing was "
                               "installed or changed.")
                        return 1
                else:
                    _info(f"No hash listed for {name}; skipping check.")
            kill_app()
            models_dir = install_dir / "models"
            try:
                _phase("Installing files ...")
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
        try:
            if mine != target:
                shutil.copy2(mine, target)
        except OSError as exc:
            _info(f"WARNING: could not copy the installer into "
                  f"{install_dir} ({exc}); updates from the app "
                  "will need a fresh Setup.exe download.")
        shortcut_target = (install_dir / APP_EXE).resolve()
    else:
        # Dev / test run from a .py file: point the shortcut at it.
        shortcut_target = Path(__file__).resolve()

    try:
        method = create_shortcut(shortcut_target, desktop_dir)
        _info(f"Desktop shortcut created ({method}).")
    except Exception as exc:  # noqa: BLE001 - shortcut is not fatal
        _info(f"WARNING: could not create the Desktop shortcut ({exc}). "
              f"Run {shortcut_target} directly to open the app.")

    if auto_launch:
        if launch_app(install_dir):
            _info("VoiceKeyboard is starting.")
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
                                         "VoiceKeyboard Setup", 0x10)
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

        root.title("VoiceKeyboard Setup")
        root.geometry("540x420")
        root.resizable(False, False)
        try:
            root.attributes("-topmost", True)
            root.after(1500, lambda: root.attributes("-topmost", False))
        except Exception:
            pass

        pad = {"padx": 16, "pady": 4}
        title = tk.Label(root, text="VoiceKeyboard Setup",
                         font=("Segoe UI", 16, "bold"), anchor="w")
        title.pack(fill="x", **pad)
        subtitle = tk.Label(
            root, text="Installing the app and voice models. "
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
            btn_row, text="Open VoiceKeyboard",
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
            self._set_status("Could not start VoiceKeyboard. "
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
        root.title("VoiceKeyboard Setup")
        root.geometry("540x420")
        tk.Label(root, text="VoiceKeyboard Setup").pack()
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
            _message_box("VoiceKeyboard install failed.\n\nLog: "
                         f"{_filelog().path}")
        return code


if __name__ == "__main__":
    raise SystemExit(main())
