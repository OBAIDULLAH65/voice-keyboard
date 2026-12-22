"""Type recognised text at the cursor in ANY Windows app.

Windows (real path, runs on Mim's PC):
  - type_text(): pynput ``keyboard.Controller().type(text)`` -- sends
    real Unicode keystrokes to the focused app (Word, browser, form,
    WhatsApp, ...). No clipboard involved, no focus change.
  - paste_text(): clipboard + Ctrl+V fallback, for apps where
    simulated typing is slow or drops characters. Clipboard via
    pywin32 (win32clipboard); Ctrl+V via pynput.

Linux (this VM -- no GUI target, no X server):
  - There is nothing to type into, so typing is SIMULATED: the text
    that would have been typed is printed (and logged) instead of
    sent anywhere. If ``xdotool`` is present it is used for a real
    ``xdotool type``; on this VM it is not installed, so simulation
    is what runs. The Windows code path is real, not a stub -- only
    the Linux branch simulates.

Public API:
  type_text(text) -> None
  paste_text(text) -> None
  type_for_target(text, target=None) -> None  (convert + type in one call)
  safe_type(text, ...) -> dict   (the call the main app loop should use:
    focus check, password-field guard, elevated-window guard, long-text
    paste, per-app profile, terminal newline rule — see safe_type())
  get_foreground_hwnd() -> int | None
  is_password_field() -> bool    (Windows only; browsers undetectable)
  is_foreground_elevated() -> bool | None
  prepare_text_for_class(text, cls) -> str
"""

import logging
import os
import platform
import shutil
import subprocess
import sys
import time

logger = logging.getLogger(__name__)

SIMULATED_LOG = os.path.expanduser("~/.voicekb-typing-sim.log")


def get_platform():
    """'windows', 'linux', 'darwin', or sys.platform lowercased."""
    system = platform.system().lower()
    if system in ("windows", "linux", "darwin"):
        return system
    return sys.platform.lower()


def is_windows():
    return get_platform() == "windows"


def _simulate(action, text):
    """Linux fallback: print (and log) what would have been typed/pasted."""
    line = "[SIMULATED %s] %s" % (action, text)
    print(line, flush=True)
    try:
        with open(SIMULATED_LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        logger.debug("could not write simulated-typing log: %s", exc)
    return line


def _type_windows(text):
    from pynput.keyboard import Controller, Key  # noqa: F401  (Key unused here)

    kb = Controller()
    # Chunked: a very long transcript sent as one burst can drop
    # characters in some apps (they cannot keep up with per-key events).
    # 200 chars per chunk with a 20 ms breather is still fast to a human
    # and far more reliable. Short texts take exactly one chunk.
    chunk_size = 200
    for i in range(0, len(text), chunk_size):
        kb.type(text[i:i + chunk_size])
        if i + chunk_size < len(text):
            time.sleep(0.02)


def save_clipboard():
    """Snapshot the current clipboard (Windows only).

    Returns {"unicode": str} / {"text": str} / both, or None when there
    is nothing to save or the check cannot run (non-Windows, clipboard
    busy, empty). Never raises — paste must not fail because the
    snapshot did.
    """
    if os.name != "nt":
        return None
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            saved = {}
            if win32clipboard.IsClipboardFormatAvailable(
                    win32clipboard.CF_UNICODETEXT):
                saved["unicode"] = win32clipboard.GetClipboardData(
                    win32clipboard.CF_UNICODETEXT)
            if win32clipboard.IsClipboardFormatAvailable(
                    win32clipboard.CF_TEXT):
                saved["text"] = win32clipboard.GetClipboardData(
                    win32clipboard.CF_TEXT)
            return saved or None
        finally:
            win32clipboard.CloseClipboard()
    except Exception as exc:
        logger.debug("clipboard snapshot failed (%s); not restoring.", exc)
        return None


def restore_clipboard(saved):
    """Put a snapshot from save_clipboard() back. Best-effort, bool."""
    if os.name != "nt" or not saved:
        return False
    try:
        import win32clipboard
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            if "unicode" in saved:
                win32clipboard.SetClipboardText(
                    saved["unicode"], win32clipboard.CF_UNICODETEXT)
            elif "text" in saved:
                win32clipboard.SetClipboardText(
                    saved["text"], win32clipboard.CF_TEXT)
            return True
        finally:
            win32clipboard.CloseClipboard()
    except Exception as exc:
        logger.debug("clipboard restore failed (%s).", exc)
        return False


def _paste_windows(text):
    import win32clipboard
    from pynput.keyboard import Controller, Key

    saved = save_clipboard()  # paste must not eat the user's clipboard
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()
    kb = Controller()
    with kb.pressed(Key.ctrl):
        kb.press("v")
        kb.release("v")
    # The target app reads the clipboard asynchronously; give it a beat
    # before putting the user's old content back, or the paste is empty.
    time.sleep(0.25)
    restore_clipboard(saved)


def get_foreground_hwnd():
    """Handle of the foreground window (Windows), else None."""
    if os.name != "nt":
        return None
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        return int(hwnd) if hwnd else None
    except Exception:
        return None


def is_password_field():
    """True if keyboard focus is on a native password field (Windows).

    Checks the focused control (via AttachThreadInput, the standard
    technique for another thread's focus window) for the ES_PASSWORD
    style (0x20) on an edit-like control. Best-effort: any failure
    returns False (do not block typing on a guess).

    LIMIT: inside a browser the focused window is the browser's render
    widget, not the form field — a web password field is NOT detectable
    from outside the browser. There the review dialog is the guard: the
    user sees the text before pressing Type.
    """
    if os.name != "nt":
        return False
    try:
        import win32api
        import win32con
        import win32gui
        import win32process

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return False
        _, tid = win32process.GetWindowThreadProcessId(hwnd)
        cur_tid = win32api.GetCurrentThreadId()
        attached = False
        try:
            if tid != cur_tid:
                win32api.AttachThreadInput(cur_tid, tid, True)
                attached = True
            focus = win32gui.GetFocus()
        finally:
            if attached:
                win32api.AttachThreadInput(cur_tid, tid, False)
        if not focus:
            return False
        style = win32gui.GetWindowLong(focus, win32con.GWL_STYLE)
        if not (style & 0x20):  # ES_PASSWORD
            return False
        cls = win32gui.GetClassName(focus).lower()
        return "edit" in cls
    except Exception:
        return False


def is_foreground_elevated():
    """True if the foreground app runs elevated (as administrator).

    Windows only, via the process token (TokenElevation). Returns None
    when the check cannot run (non-Windows, or the token could not be
    read) — "unknown", not "not elevated". Callers must treat None as
    "do not block": UIPI is only enforced when the check positively
    says True.

    Why: UIPI blocks a non-elevated app from sending input to an
    elevated window. Typing there silently fails — the user sees
    nothing typed and has no idea why. Blocking with a plain warning
    is honest; running VoiceKeyboard elevated would fix it but
    contradicts the no-admin requirement, so it stays a documented
    limit (see UNIVERSAL.md §6).
    """
    if os.name != "nt":
        return None
    try:
        import win32api
        import win32con
        import win32gui
        import win32process
        import win32security

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        handle = win32api.OpenProcess(
            win32con.PROCESS_QUERY_INFORMATION, False, pid)
        try:
            token = win32security.OpenProcessToken(
                handle, win32security.TOKEN_QUERY)
            try:
                elev = win32security.GetTokenInformation(
                    token, win32security.TokenElevation)
                if isinstance(elev, (tuple, list)):
                    elev = elev[0]
                return bool(elev)
            finally:
                win32api.CloseHandle(token)
        finally:
            win32api.CloseHandle(handle)
    except Exception:
        return None


def prepare_text_for_class(text, cls):
    """Per-app-class text preparation, before conversion/typing.

    "terminal": newlines become spaces. A newline typed into a console
    acts as Enter and can RUN a command — a dictated multi-line
    transcript must never do that. Other classes: text unchanged.
    """
    if cls == "terminal":
        return text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return text


LONG_TEXT_PASTE_THRESHOLD = 500


def _type_linux(text):
    """xdotool if present, else simulated output. Returns 'xdotool'/'simulated'."""
    if shutil.which("xdotool"):
        try:
            subprocess.run(
                ["xdotool", "type", "--clearmodifiers", "--", text],
                check=True, timeout=30,
            )
            return "xdotool"
        except Exception as exc:
            logger.warning("xdotool type failed (%s); simulating instead.", exc)
    _simulate("TYPE", text)
    return "simulated"


def _paste_linux(text):
    """xclip/xsel + Ctrl+V if available, else simulated output."""
    clip = shutil.which("xclip") or shutil.which("xsel")
    if clip and shutil.which("xdotool"):
        try:
            subprocess.run([clip, "-selection", "clipboard"],
                           input=text.encode("utf-8"), check=True, timeout=10)
            subprocess.run(["xdotool", "key", "ctrl+v"], check=True, timeout=10)
            return "clipboard"
        except Exception as exc:
            logger.warning("Linux paste failed (%s); simulating instead.", exc)
    _simulate("PASTE", text)
    return "simulated"


def type_text(text):
    """Type ``text`` at the cursor in the focused app. Returns None."""
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    if not text:
        return None
    if is_windows():
        _type_windows(text)
    elif get_platform() == "linux":
        _type_linux(text)
    else:
        _simulate("TYPE", text)
    return None


def paste_text(text):
    """Paste ``text`` at the cursor via clipboard + Ctrl+V. Returns None."""
    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    if not text:
        return None
    if is_windows():
        _paste_windows(text)
    elif get_platform() == "linux":
        _paste_linux(text)
    else:
        _simulate("PASTE", text)
    return None


def type_for_target(text, target=None):
    """Convert for the target app, then type. ``target`` in
    {"desktop", "browser"}; None = auto-resolve (override, else detect).

    This is the one call the main app loop uses after recognition:
    recognised Unicode in, correctly-fonted text at the cursor out.
    """
    from .fonts import convert_for_target
    from .target import resolve_target

    if target is None:
        target = resolve_target()
    type_text(convert_for_target(text, target))


def safe_type(text, target=None, expected_hwnd=None,
              password_guard=True, paste_long_text=True,
              long_text_threshold=LONG_TEXT_PASTE_THRESHOLD,
              app_profiles=None, font_mode="unicode"):
    """Type *text* at the cursor with the safety checks. Returns a dict:

      {"status": "typed" | "pasted" | "blocked-password" |
                 "blocked-elevated" | "focus-changed" | "skipped-empty",
       "method": "type" | "paste" | None,
       "detail": "<plain sentence>"}

    Checks, in order (each failure returns WITHOUT typing anything):
      1. Empty text -> "skipped-empty".
      2. Password field (Windows native apps only; see is_password_field):
         never type OR paste a transcript into a password field. The
         clipboard fallback is equally blocked — pasting there would
         silently fill a password box with dictated text.
      3. Elevated foreground window (UIPI): a non-elevated app cannot
         send input to an admin-run window; typing would silently fail,
         so block with a plain warning instead.
      4. Focus: if *expected_hwnd* is given (the window that was
         focused when the review dialog opened) and the foreground
         window is now a different, known window, the user switched
         apps mid-review — do NOT type into the wrong window. When
         either handle is unknown (Linux: no hwnd exists) the check is
         skipped, never blocking on a guess.
      5. Per-app profile (config ``app_profiles``: exe -> {"font",
         "method"}): font/method overrides win over auto detection.
      6. Long text: when paste_long_text is on and the converted text
         is longer than *long_text_threshold* chars, paste instead of
         typing — one atomic paste beats thousands of key events and
         does not drop characters.
      7. Terminal class: newlines are replaced with spaces first
         (prepare_text_for_class) so a transcript can never run a
         command by accident.

    ``target``: "desktop" | "browser" | None (auto-detect). Output
    is Unicode everywhere unless Bijoy was explicitly chosen
    (font_mode="sutonnymj" or a per-app profile); conversion then
    happens here, at insert time only (features/bijoy.py), and
    falls back to the original Unicode if it cannot be verified.
    """
    from .fonts import convert_for_target
    from .target import (detect_target_class, get_foreground_exe,
                         get_profile_for_exe, resolve_target)

    if not isinstance(text, str):
        raise TypeError("text must be str, got %r" % type(text).__name__)
    if not text:
        return {"status": "skipped-empty", "method": None,
                "detail": "Nothing to type (empty text)."}

    # 2. Password field — never type or paste into one.
    if password_guard and is_password_field():
        return {"status": "blocked-password", "method": None,
                "detail": "The cursor is in a password field — nothing "
                          "was typed or pasted. Move to a normal text "
                          "field and try again."}

    # 3. Elevated window (UIPI) — typing would silently fail.
    if is_foreground_elevated() is True:
        return {"status": "blocked-elevated", "method": None,
                "detail": "The focused app runs as administrator, so "
                          "Windows blocks typing into it. Nothing was "
                          "typed. Click into a normal app window and "
                          "try again."}

    # 4. Focus changed since the review dialog opened?
    current_hwnd = get_foreground_hwnd()
    if (expected_hwnd is not None and current_hwnd is not None
            and int(current_hwnd) != int(expected_hwnd)):
        return {"status": "focus-changed", "method": None,
                "detail": "The focused window changed while you were "
                          "reviewing — nothing was typed, so the text "
                          "cannot land in the wrong app. Click back "
                          "into the right window and press Type again."}

    # 5. Class + profile -> font target and method.
    cls = detect_target_class()
    profile = get_profile_for_exe(get_foreground_exe(), app_profiles)
    if target is None:
        target = resolve_target()
        if cls == "terminal":
            target = "browser"  # terminal uses Unicode, like a browser
    if profile["font"] == "unicode":
        target = "browser"
    elif profile["font"] == "sutonnymj":
        target = "sutonny"
    elif font_mode == "sutonnymj":
        target = "sutonny"
    else:
        # auto/unicode: normal Unicode everywhere (owner rule).
        target = "browser"

    prepared = prepare_text_for_class(text, cls)
    converted = convert_for_target(prepared, target)

    if profile["method"] == "paste":
        method = "paste"
    elif profile["method"] == "type":
        method = "type"
    elif paste_long_text and len(converted) > long_text_threshold:
        method = "paste"
    else:
        method = "type"

    if method == "paste":
        paste_text(converted)
        return {"status": "pasted", "method": "paste",
                "detail": "Pasted (%d chars, long text uses paste)."
                          % len(converted)}
    type_text(converted)
    return {"status": "typed", "method": "type",
            "detail": "Typed %d chars." % len(converted)}
