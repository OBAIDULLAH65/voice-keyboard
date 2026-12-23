"""Idle sleep/wake wiring tests (owner light-app rule).

Run: python features/test_idle_wake.py

Proves: activity never loads dictionaries, focus on a writing
field wakes (loads once), focus elsewhere does not, bursts are
throttled, idle timeout unloads via the real unload_checker,
config default/toggle, and main.py wiring points exist. The
Windows hook thread itself can only run on Windows; here
start() must be a safe no-op off Windows.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.idle_watcher import IdleWatcher  # noqa: E402
from features.win_wake import WakeHooks, is_editable_class  # noqa: E402

FAIL = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


class FakeTimer:
    def __init__(self, delay, fn):
        self.delay, self.fn, self.cancelled = delay, fn, False
        self.daemon = False

    def start(self):
        pass

    def cancel(self):
        self.cancelled = True


now = [1000.0]
loads, unloads = [], []
w = IdleWatcher(lambda: loads.append(1) or {"engine": len(loads)},
                unloader=lambda e: unloads.append(e),
                idle_timeout_s=300, clock=lambda: now[0],
                timer_factory=FakeTimer)
hooks = WakeHooks(w, throttle_s=2.0, clock=lambda: now[0])

# Editable-class recognition (writing fields wake; others don't).
for cls in ("Edit", "RichEdit20W", "RICHEDIT50W", "Scintilla",
            "Chrome_RenderWidgetHostHWND", "_WwG", "EXCEL7",
            "WindowsForms10.EDIT.app.0.1"):
    check(f"editable class {cls}", is_editable_class(cls))
for cls in ("Button", "Static", "CabinetWClass", "", None,
            "Shell_TrayWnd"):
    check(f"non-editable class {cls!r}", not is_editable_class(cls))

# Activity / non-writing focus: never loads.
check("foreground activity no load",
      hooks.handle_foreground() == "activity" and not loads)
now[0] += 3
check("focus Button activity no load",
      hooks.handle_focus("Button") == "activity" and not loads
      and not w.awake)

# Focus burst throttled (alt-tab storm).
check("focus burst throttled",
      hooks.handle_focus("Edit") == "throttled" and not loads)

# Writing field wakes, loads exactly once.
now[0] += 3
check("focus Edit wakes + loads",
      hooks.handle_focus("Edit") == "wake" and w.awake
      and len(loads) == 1)
now[0] += 3
check("focus Word reuses engine",
      hooks.handle_focus("_WwG") == "wake" and len(loads) == 1)

# Activity while awake resets idle deadline.
now[0] += 250
hooks.handle_foreground()
now[0] += 250
w._on_idle()
check("activity kept engine awake", w.awake and not unloads)
now[0] += 100
w._on_idle()
check("idle timeout unloads", not w.awake and len(unloads) == 1)

# Loader failure inside hook routing never propagates.
bad = IdleWatcher(lambda: (_ for _ in ()).throw(RuntimeError("x")),
                  clock=lambda: now[0], timer_factory=FakeTimer)
bad_hooks = WakeHooks(bad, clock=lambda: now[0])
now[0] += 3
check("loader failure swallowed by hook",
      bad_hooks.handle_focus("Edit") == "activity")

# Real checker: wake preload + idle unload frees cache, reload ok.
from features import bn_check  # noqa: E402
bn_check.unload_checker()
real = IdleWatcher(lambda: bn_check.get_checker(),
                   unloader=lambda e: bn_check.unload_checker(),
                   idle_timeout_s=300, clock=lambda: now[0],
                   timer_factory=FakeTimer)
real_hooks = WakeHooks(real, clock=lambda: now[0])
now[0] += 3
check("real wake preloads checker",
      real_hooks.handle_focus("RichEdit20W") == "wake"
      and bn_check._checker_cache is not None)
check("preloaded checker works",
      any(i.word == "Teh"
          for i in real.engine.check("Teh schol is big.")))
now[0] += 301
real._on_idle()
check("real idle unload frees cache",
      bn_check._checker_cache is None and not real.awake)
check("reload after sleep works",
      any(i.word == "Teh"
          for i in bn_check.get_checker().check("Teh schol.")))
bn_check.unload_checker()

# Concurrent preload vs panel load: same object, one load.
import threading  # noqa: E402
results = []
threads = [threading.Thread(
    target=lambda: results.append(bn_check.get_checker()))
    for _ in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("concurrent get_checker same object",
      len({id(r) for r in results}) == 1)
bn_check.unload_checker()

# Config: default on, toggle respected by main.get_idle_watcher.
from ui.config import DEFAULTS, Config  # noqa: E402
check("idle sleep default on", DEFAULTS["bn_check_idle_sleep"] is True)
off = Config(data={**DEFAULTS, "bn_check_idle_sleep": False})
check("config toggle off read", off.bn_check_idle_sleep is False)
on = Config(data=dict(DEFAULTS))
check("config toggle on read", on.bn_check_idle_sleep is True)
try:
    import main as app_main  # noqa: E402
except Exception as exc:  # no Qt on this dev box; Windows CI has it
    print(f"SKIP main import checks ({exc})")
    app_main = None
if app_main is not None:
    check("idle sleep off -> no watcher",
          app_main.get_idle_watcher(off) is None)
    watcher = app_main.get_idle_watcher(on)
    check("idle sleep on -> watcher", watcher is not None)
    check("wake hooks start safe off Windows",
          app_main.start_wake_hooks(on) is False
          or sys.platform == "win32")
    app_main.stop_wake_hooks()
    check("stop wake hooks safe", True)

# Wiring points present in main.py / settings.
root = Path(__file__).resolve().parent.parent
main_src = (root / "main.py").read_text(encoding="utf-8")
check("main starts/stops wake hooks",
      "start_wake_hooks(config)" in main_src
      and "stop_wake_hooks()" in main_src)
check("panel open goes through watcher",
      'watcher.notify("panel_open")' in main_src)
settings_src = (root / "ui" / "settings.py").read_text(
    encoding="utf-8")
check("settings idle-sleep checkbox wired",
      settings_src.count("bn_idle_sleep_check") >= 4)
win_src = (root / "features" / "win_wake.py").read_text(
    encoding="utf-8")
check("no keyboard hook / no text reading in wake hooks",
      "WH_KEYBOARD" not in win_src
      and "GetWindowText" not in win_src
      and "SetWinEventHook" in win_src)


# Regression (23v): wake during unload must not load mid-unload.
# The app unloader clears the shared checker cache; a load in
# between would be cleared under the new engine (duplicate
# reload). Order must be unload fully, then load.
import threading as _th  # noqa: E402
import time as _time  # noqa: E402
_order, _started, _release = [], _th.Event(), _th.Event()


def _race_loader():
    _order.append("load")
    return object()


def _race_unloader(_e):
    _order.append("unload-start")
    _started.set()
    _release.wait(2)
    _order.append("unload-end")


_rw = IdleWatcher(_race_loader, unloader=_race_unloader,
                  idle_timeout_s=999)
_rw.notify("typing")
_order.clear()
_t1 = _th.Thread(target=_rw.sleep_now)
_t1.start()
_started.wait(2)
_t2 = _th.Thread(target=lambda: _rw.notify("typing"))
_t2.start()
_time.sleep(0.3)
_release.set()
_t1.join()
_t2.join()
check("wake during unload serialised after unload",
      _order == ["unload-start", "unload-end", "load"]
      and _rw.awake)

print("ALL PASS" if not FAIL else f"FAILURES: {FAIL}")
sys.exit(1 if FAIL else 0)
