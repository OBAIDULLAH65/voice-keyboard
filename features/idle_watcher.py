"""Tiny idle watcher — Talkvia sleeps when unused, wakes by itself.

Owner rule (2026-12-22): very little RAM/storage, no GPU. When
unused the app sleeps using ~nothing; it wakes without a click
when the user needs it — typing in a text field, dictation
hotkey/bubble, focus change to an editable control.

Design: event-driven only. No polling loop burns CPU: the
watcher sits on OS events (Windows UI Automation focus events /
global hotkey / bubble interaction, wired in the UI layer) and
a single idle timer. Dictionaries/engine lazy-load on first
wake and unload after the idle timeout, returning RAM.

This module is the platform-free state machine + loader, so it
is unit-testable anywhere; the Windows event hooks call
``notify(event)``.
"""
from __future__ import annotations

import gc
import threading
import time

WAKE_EVENTS = frozenset({
    "typing",            # keystrokes in a text field
    "focus_editable",    # focus moved to an editable control
    "dictation_hotkey",  # voice-typing hotkey pressed
    "bubble",            # bubble tapped/hovered
    "panel_open",
})

# Activity keeps an awake engine awake but never loads one:
# focus moving between ordinary windows must not pull ~28 MB of
# dictionaries into RAM when the user is not writing/checking.
ACTIVITY_EVENTS = frozenset({
    "focus_other",       # focus moved to a non-editable control
    "foreground",        # foreground app changed
    "dictation",         # dictation started (GUI thread: no load)
})


class IdleWatcher:
    """Sleep/wake state machine with lazy engine load/unload.

    loader() -> engine object (dictionaries etc.);
    unloader(engine) optional extra teardown. clock/timer are
    injectable for tests. Thread-safe; notify() is cheap and
    safe to call from OS event callbacks.
    """

    def __init__(self, loader, unloader=None,
                 idle_timeout_s: float = 300.0,
                 clock=time.monotonic, timer_factory=None):
        self._loader = loader
        self._unloader = unloader
        self.idle_timeout_s = idle_timeout_s
        self._clock = clock
        self._timer_factory = timer_factory or threading.Timer
        self._lock = threading.Lock()
        self._engine = None
        self._timer = None
        self._last_activity = None
        self.wake_count = 0
        self.sleep_count = 0

    @property
    def awake(self) -> bool:
        return self._engine is not None

    @property
    def engine(self):
        """Loaded engine or None while asleep (never loads)."""
        return self._engine

    def notify(self, event: str):
        """OS event entry point. Wake events load the engine on
        first use and reset the idle timer; anything else is
        ignored. Returns the engine when awake, else None."""
        if event not in WAKE_EVENTS:
            return self._engine
        with self._lock:
            self._last_activity = self._clock()
            if self._engine is None:
                self._engine = self._loader()
                self.wake_count += 1
            self._arm_timer_locked()
            return self._engine

    def notify_activity(self, event: str):
        """Activity entry point: reset the idle timer only when
        already awake; never loads. Returns engine or None."""
        if event not in ACTIVITY_EVENTS:
            return self._engine
        with self._lock:
            if self._engine is None:
                return None
            self._last_activity = self._clock()
            self._arm_timer_locked()
            return self._engine

    def _arm_timer_locked(self):
        if self._timer is not None:
            self._timer.cancel()
        timer = self._timer_factory(self.idle_timeout_s,
                                    self._on_idle)
        timer.daemon = True
        timer.start()
        self._timer = timer

    def _unload_locked(self):
        # Caller holds _lock. Unload must stay serialised with
        # notify(): the app unloader clears the shared checker
        # cache, so a wake loading a fresh engine mid-unload
        # would have its cache cleared under it (duplicate
        # reload / doubled RAM). Holding the lock makes a
        # concurrent wake wait, then load cleanly after.
        if self._engine is None:
            return
        engine, self._engine = self._engine, None
        self._timer = None
        self.sleep_count += 1
        if self._unloader is not None:
            self._unloader(engine)
        del engine
        gc.collect()  # return dictionary RAM to the OS

    def _on_idle(self):
        with self._lock:
            if self._engine is None:
                return
            if self._last_activity is not None and \
                    self._clock() - self._last_activity \
                    < self.idle_timeout_s:
                self._arm_timer_locked()  # activity raced us
                return
            self._unload_locked()

    def sleep_now(self):
        """Force sleep (app hidden / system suspend). Atomic:
        a wake racing us either lands before (and sleeps) or
        after (and stays awake), never half-way."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._last_activity = None
            self._unload_locked()

    def memory_bytes(self) -> int:
        """Rough resident size of this process (for tests/logs).
        Linux: /proc/self/statm; elsewhere resource module."""
        try:
            with open("/proc/self/statm") as f:
                pages = int(f.read().split()[1])
            import os
            return pages * os.sysconf("SC_PAGE_SIZE")
        except Exception:
            try:
                import resource
                return resource.getrusage(
                    resource.RUSAGE_SELF).ru_maxrss * 1024
            except Exception:
                return 0
