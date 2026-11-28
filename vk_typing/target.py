"""Foreground-app detection: is the user typing into a browser or a desktop app?

Rule (Mim, corrected twice): Word/desktop apps -> SutonnyMJ,
ANY browser -> Unicode always.

Windows (real path): pywin32 -- win32gui.GetForegroundWindow plus the
owning process exe name via win32process. A window counts as a browser
if its process exe or window class is a known browser.

Linux (this VM -- stub): no GUI target exists, so detection is best
effort only: an explicit ``VOICEKB_TARGET`` env override (for tests),
else ``xdotool`` if present, else "desktop". Nothing here is trusted
for production; the Windows path is the real one.
"""

import logging
import os
import shutil
import subprocess

logger = logging.getLogger(__name__)

BROWSER_EXES = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe",
    "opera.exe", "vivaldi.exe", "iexplore.exe", "arc.exe",
    "chrome", "chromium", "firefox", "msedge", "brave", "opera",
    # Electron / Chromium-shell apps (2026-11-28 universality audit):
    # they render text in Chromium, so they can only show Unicode
    # correctly — SutonnyMJ codes typed into them would arrive as
    # Latin gibberish. Treat them as browsers, not desktop apps.
    "whatsapp.exe", "slack.exe", "discord.exe", "teams.exe",
    "ms-teams.exe", "code.exe", "notion.exe", "obsidian.exe",
    # Native chat apps (2026-11-28 any-app audit): Qt/native font stacks
    # render Unicode Bengali correctly but cannot render Bijoy codes as
    # Bengali — SutonnyMJ typed into them would show as Latin letters.
    # Same for email: the text LEAVES the PC, so the recipient would get
    # Bijoy codes as gibberish unless they have the font. Unicode always.
    "telegram.exe", "zoom.exe", "messenger.exe",
    "outlook.exe", "olk.exe", "thunderbird.exe",
}

# Terminals: typing into a terminal is possible, but a newline in the
# text acts as Enter and can RUN a command. The typing layer replaces
# newlines with spaces for this class (see typer.prepare_text_for_class).
TERMINAL_EXES = {
    "wt.exe", "windowsterminal.exe", "cmd.exe", "powershell.exe",
    "pwsh.exe", "conhost.exe",
}

BROWSER_CLASSES = {
    "Chrome_WidgetWin_1",  # Chrome / Edge / Brave / Opera
    "MozillaWindowClass",  # Firefox
}

# One-tap toggle override. set_target_override() wins over auto
# detection until clear_target_override() is called. The app UI wires
# a single toggle button to these two calls.
_override = None


def set_target_override(target):
    """Force 'desktop' or 'browser' regardless of the foreground app."""
    global _override
    if target not in ("desktop", "browser"):
        raise ValueError("target must be 'desktop' or 'browser', got %r" % (target,))
    _override = target


def clear_target_override():
    """Drop the manual override; go back to auto detection."""
    global _override
    _override = None


def get_target_override():
    """Current manual override, or None if auto detection is active."""
    return _override


def classify_exe(exe_name, class_name=""):
    """Pure classification of one foreground app.

    Returns "desktop" | "browser" | "terminal" (terminal = a console
    window: newlines in typed text must never reach it as Enter).
    For FONT purposes terminal behaves like "browser" (Unicode) —
    a console cannot render Bijoy codes as Bengali either.
    """
    exe = (exe_name or "").strip().lower()
    if not exe:
        return "desktop"
    if exe in TERMINAL_EXES:
        return "terminal"
    if exe in BROWSER_EXES or class_name in BROWSER_CLASSES:
        return "browser"
    return "desktop"


def _foreground_info_windows():
    """(exe_basename_lower, window_class) of the foreground window.

    Windows only, via pywin32. Never raises — on any error returns
    ("", "").
    """
    import win32gui
    import win32process
    import win32api
    import win32con

    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return "", ""
        try:
            cls = win32gui.GetClassName(hwnd)
        except Exception:
            cls = ""
        exe = ""
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            handle = win32api.OpenProcess(
                win32con.PROCESS_QUERY_INFORMATION | win32con.PROCESS_VM_READ,
                False, pid)
            try:
                exe = os.path.basename(win32process.GetModuleFileNameEx(handle, 0))
            finally:
                win32api.CloseHandle(handle)
        except Exception as exc:
            logger.debug("could not read foreground exe: %s", exc)
        return exe.lower(), cls
    except Exception as exc:
        logger.debug("foreground info failed: %s", exc)
        return "", ""


def get_foreground_exe():
    """Basename of the foreground process exe (lowercase), or "".

    Windows: real pywin32 lookup. Linux (this VM): the VOICEKB_EXE env
    override (for tests), else "" — there is no GUI target here.
    """
    if os.name == "nt":
        return _foreground_info_windows()[0]
    return os.environ.get("VOICEKB_EXE", "").strip().lower()


def _detect_windows():
    """Real detection on Windows via pywin32. Returns 'desktop'/'browser'.

    Terminal windows map to "browser" here (Unicode) — detect_target_class()
    is the call that keeps the terminal distinction.
    """
    exe, cls = _foreground_info_windows()
    target = classify_exe(exe, cls)
    return "browser" if target in ("browser", "terminal") else "desktop"


def detect_target_class():
    """Richer foreground classification: 'desktop' | 'browser' | 'terminal'.

    Windows: real pywin32 detection. Linux: VOICEKB_TARGET env override
    ("terminal" also honoured), else VOICEKB_EXE, else "desktop".
    Never raises — on any error returns 'desktop'.
    """
    try:
        if os.name == "nt":
            exe, cls = _foreground_info_windows()
            return classify_exe(exe, cls)
        forced = os.environ.get("VOICEKB_TARGET", "").strip().lower()
        if forced in ("desktop", "browser", "terminal"):
            return forced
        return classify_exe(get_foreground_exe())
    except Exception as exc:
        logger.warning("target class detection failed (%s); assuming desktop.", exc)
        return "desktop"


def get_profile_for_exe(exe_name, profiles=None):
    """Per-app profile for *exe_name* (config's ``app_profiles`` dict).

    Returns {"font": "auto"|"unicode"|"sutonnymj",
             "method": "auto"|"type"|"paste"}.
    Unknown exes, missing profiles, and invalid values all fall back to
    "auto"/"auto" — a bad profile entry never breaks typing.
    """
    profile = {"font": "auto", "method": "auto"}
    if not profiles or not isinstance(profiles, dict):
        return profile
    raw = profiles.get((exe_name or "").strip().lower())
    if not isinstance(raw, dict):
        return profile
    if raw.get("font") in ("auto", "unicode", "sutonnymj"):
        profile["font"] = raw["font"]
    if raw.get("method") in ("auto", "type", "paste"):
        profile["method"] = raw["method"]
    return profile


def _detect_linux():
    """Best-effort stub on Linux. Env override first, then xdotool."""
    forced = os.environ.get("VOICEKB_TARGET", "").strip().lower()
    if forced in ("desktop", "browser"):
        return forced
    if forced == "terminal":
        return "browser"  # terminal uses Unicode, like a browser
    if shutil.which("xdotool"):
        try:
            out = subprocess.run(
                ["xdotool", "getwindowfocus", "getwindowname"],
                capture_output=True, text=True, timeout=3,
            ).stdout.strip().lower()
            if any(name in out for name in
                   ("chrome", "firefox", "chromium", "edge", "brave", "opera")):
                return "browser"
        except Exception as exc:
            logger.debug("xdotool detection failed: %s", exc)
    return "desktop"


def detect_target_app():
    """Detect the foreground app. Returns 'desktop' or 'browser'.

    Windows: real pywin32 detection. Any other platform: stub
    (see _detect_linux). Never raises -- on any error returns
    'desktop' (SutonnyMJ default) and logs.
    """
    try:
        if os.name == "nt":
            return _detect_windows()
        return _detect_linux()
    except Exception as exc:
        logger.warning("target detection failed (%s); assuming desktop.", exc)
        return "desktop"


def resolve_target():
    """Effective target: manual one-tap override if set, else auto detect."""
    if _override is not None:
        return _override
    return detect_target_app()
