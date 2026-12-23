"""Windows wake hooks for the idle watcher (Talkvia sleep/wake).

Owner rule (2026-12-22): when unused the app sleeps using
~nothing; it wakes by itself when the user starts writing, with
no click. This module is the Windows event source for
``features/idle_watcher.IdleWatcher``:

* ``SetWinEventHook(EVENT_OBJECT_FOCUS)`` — focus moved to a
  control. If the control's window class is a known text-editing
  class, the checker dictionaries preload on the hook thread
  (``focus_editable``), so the first check is instant. Focus
  anywhere else is activity only: it keeps an awake engine
  awake but never loads one.
* ``SetWinEventHook(EVENT_SYSTEM_FOREGROUND)`` — app switch,
  activity only.

Deliberately NO keyboard hook and NO text reading: typed
content is never observed, recorded or logged. Only the focused
control's window *class name* is inspected. Hooks are
out-of-context (no DLL injection into other apps) and skip our
own process. Off Windows, ``start()`` is a no-op returning
False; the platform-free routing (``handle_focus``) is unit
tested anywhere.
"""
from __future__ import annotations

import logging
import sys
import threading
import time

log = logging.getLogger("voicekeyboard.win_wake")

# Window classes that mean "the user is in a writing field".
# Prefix-matched, case-insensitive (RichEdit20W, RICHEDIT50W...).
EDITABLE_CLASS_PREFIXES = (
    "edit",                        # Win32 EDIT / Notepad
    "richedit",                    # WordPad, classic RichEdit
    "scintilla",                   # Notepad++, many editors
    "chrome_renderwidgethosthwnd",  # Chrome/Edge page content
    "mozillawindowclass",          # Firefox content
    "_wwg",                        # Word document pane
    "excel7",                      # Excel sheet grid
    "soffice",                     # LibreOffice document
    "textedit",                    # assorted custom editors
    "avalonedit",                  # WPF AvalonEdit
    "windowsforms10.edit",         # WinForms TextBox
    "windowsforms10.richedit",     # WinForms RichTextBox
)


def is_editable_class(class_name: str | None) -> bool:
    if not class_name:
        return False
    name = class_name.strip().lower()
    return any(name.startswith(p) for p in EDITABLE_CLASS_PREFIXES)


class WakeHooks:
    """Route OS focus/foreground events into an IdleWatcher.

    ``watcher`` needs notify()/notify_activity(). Focus events
    are throttled: a burst of focus changes (alt-tabbing through
    windows) must not re-arm the idle timer hundreds of times.
    """

    def __init__(self, watcher, throttle_s: float = 2.0,
                 clock=time.monotonic):
        self._watcher = watcher
        self._throttle_s = throttle_s
        self._clock = clock
        self._last_focus_at = None
        self._thread = None
        self._thread_id = None
        self._stop_requested = threading.Event()
        self.running = False

    # -- platform-free routing (unit tested) --------------------
    def handle_focus(self, class_name: str | None) -> str:
        """One focus event -> 'wake' | 'activity' | 'throttled'."""
        now = self._clock()
        if self._last_focus_at is not None and \
                now - self._last_focus_at < self._throttle_s:
            return "throttled"
        self._last_focus_at = now
        try:
            if is_editable_class(class_name):
                self._watcher.notify("focus_editable")
                return "wake"
            self._watcher.notify_activity("focus_other")
            return "activity"
        except Exception:
            # A dictionary load failure must never kill the hook
            # thread or the app; the panel path loads on demand
            # and reports errors there.
            log.exception("wake hook: watcher notify failed")
            return "activity"

    def handle_foreground(self) -> str:
        try:
            self._watcher.notify_activity("foreground")
        except Exception:
            log.exception("wake hook: foreground notify failed")
        return "activity"

    # -- Windows hook thread ------------------------------------
    def start(self) -> bool:
        """Start the WinEvent hook thread. False off Windows or
        if already running / hook registration fails (the app
        then simply loads dictionaries on demand, as before)."""
        if sys.platform != "win32" or self.running:
            return False
        self._stop_requested.clear()
        ready = threading.Event()
        self._thread = threading.Thread(
            target=self._run, args=(ready,),
            name="talkvia-wake-hooks", daemon=True)
        self._thread.start()
        ready.wait(timeout=5.0)
        return self.running

    def stop(self) -> None:
        if not self.running or self._thread_id is None:
            return
        self._stop_requested.set()
        try:
            import ctypes
            WM_QUIT = 0x0012
            ctypes.windll.user32.PostThreadMessageW(
                self._thread_id, WM_QUIT, 0, 0)
        except Exception:
            log.exception("wake hook: stop post failed")
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self.running = False

    def _run(self, ready: threading.Event) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        WINEVENT_OUTOFCONTEXT = 0x0000
        WINEVENT_SKIPOWNPROCESS = 0x0002
        EVENT_SYSTEM_FOREGROUND = 0x0003
        EVENT_OBJECT_FOCUS = 0x8005
        OBJID_WINDOW = 0
        OBJID_CLIENT = -4

        proc_type = ctypes.WINFUNCTYPE(
            None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
            wintypes.LONG, wintypes.LONG, wintypes.DWORD,
            wintypes.DWORD)

        def _class_name(hwnd) -> str:
            buf = ctypes.create_unicode_buffer(256)
            if user32.GetClassNameW(hwnd, buf, 256):
                return buf.value
            return ""

        def _on_event(_hook, event, hwnd, id_object, _id_child,
                      _tid, _time):
            try:
                if event == EVENT_SYSTEM_FOREGROUND:
                    self.handle_foreground()
                elif event == EVENT_OBJECT_FOCUS and \
                        id_object in (OBJID_WINDOW, OBJID_CLIENT) \
                        and hwnd:
                    self.handle_focus(_class_name(hwnd))
            except Exception:
                log.exception("wake hook callback failed")

        callback = proc_type(_on_event)  # keep alive for thread life
        flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS
        hooks = []
        for event in (EVENT_OBJECT_FOCUS, EVENT_SYSTEM_FOREGROUND):
            hook = user32.SetWinEventHook(
                event, event, None, callback, 0, 0, flags)
            if hook:
                hooks.append(hook)
        if not hooks:
            log.warning("wake hooks: SetWinEventHook failed; "
                        "dictionaries will load on demand only")
            ready.set()
            return
        self.running = True
        log.info("wake hooks running (%d WinEvent hooks)", len(hooks))
        ready.set()
        try:
            msg = wintypes.MSG()
            while not self._stop_requested.is_set():
                # GetMessageW blocks; stop() posts WM_QUIT.
                result = user32.GetMessageW(
                    ctypes.byref(msg), None, 0, 0)
                if result in (0, -1):  # WM_QUIT or error
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hook in hooks:
                user32.UnhookWinEvent(hook)
            self.running = False
            log.info("wake hooks stopped")
