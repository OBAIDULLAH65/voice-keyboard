"""Spreadsheet voice commands, Bengali + English (extra feature #5).

INTEGRATION (for the coordinator / main.py wiring — do NOT wire here):
  - Config fields (ui/config.py, coordinator-owned): ``spreadsheet_mode``
    ("auto" — the only mode; active only when a spreadsheet is the
    foreground app, never elsewhere).
  - main.py hook point: after transcription, before review/type — if
    ``is_spreadsheet_foreground()`` is true, hand the transcript to
    ``SpreadsheetMode.handle(transcript)``; when it returns True the
    transcript was a command and must NOT be typed as dictation.
    When it returns False, fall through to normal dictation.
  - The mode emits actions through the ``on_action`` callback only; it
    never touches a real spreadsheet itself. main.py (or a thin
    executor there) turns actions into keystrokes via
    ``keys_for_action()`` + vk_typing.
  - Detection reuses vk_typing.target classification: Excel / LibreOffice
    Calc exes, plus Google Sheets in a browser (foreground window
    title contains "Google Sheets"). Nothing here imports pywin32 at
    module level — the Windows title lookup is lazy, inside
    ``_foreground_window_title_windows()``.
  - Zero budget, offline only: pure stdlib + vk_typing + features.numbers.

Commands (both languages; numbers always become digits via
features.numbers — a cell never receives a number word):
  goto_cell  "go to B4" / "go to cell B4" / "B4-এ যাও" / bare "B4"
  move       "move down 3" / "down 3" / "নিচে ৩ ঘর" / "উপরে ২" /
             "next cell" (right 1) / "পরের ঘর" (right 1) /
             "previous cell" / "আগের ঘর" (left 1)
  type_number  a bare number: "one hundred point five" -> "100.5",
             "৪৫" -> "45". A number + a direction in one breath is
             TWO actions: "24 right" -> type_number "24", move right 1.
             ("ডানে" / "বামে" / "উপরে" / "নিচে" after a number work
             the same way: "২৪ ডানে" -> type "24", move right 1.)

Actions are plain dicts:
  {"kind": "goto_cell", "cell": "B4"}
  {"kind": "move", "direction": "down"|"up"|"left"|"right", "count": 3}
  {"kind": "type_number", "value": "100.5"}

NOT implemented (documented gaps, not silent failures): formulas
("sum the numbers above" needs the current cell + range — the mode
keeps no sheet state); selecting ranges; formatting commands.
"""

from __future__ import annotations

import os
import re

from .numbers import words_to_digits

# ---------------------------------------------------------------------------
# Foreground detection
# ---------------------------------------------------------------------------

SPREADSHEET_EXES = {
    "excel.exe",        # Microsoft Excel
    "scalc.exe",        # LibreOffice Calc (Windows)
    "soffice.exe",      # LibreOffice (generic; Calc docs open under it)
    "gnumeric.exe",
    "excel", "soffice", "libreoffice",
}

# Browser tab titles that mean "a spreadsheet is open".
_SHEET_TITLE_MARKERS = ("google sheets", "sheets - google")


def _foreground_window_title_windows() -> str:
    """Title of the foreground window (Windows only, lazy pywin32)."""
    import win32gui

    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return ""
        return win32gui.GetWindowText(hwnd) or ""
    except Exception:
        return ""


def _foreground_window_title() -> str:
    """Foreground window title, or "" when it cannot be read.

    Linux (this VM / tests): the VOICEKB_SHEET_TITLE env override,
    so tests can fake a Google Sheets tab without a GUI.
    """
    if os.name == "nt":
        return _foreground_window_title_windows()
    return os.environ.get("VOICEKB_SHEET_TITLE", "")


def is_spreadsheet_foreground(exe: str | None = None,
                             window_title: str | None = None) -> bool:
    """True when the foreground app is a spreadsheet.

    *exe* / *window_title* override the live detection (tests pass
    them; production calls with no args). A spreadsheet exe (Excel,
    Calc) always counts. A browser counts only when its tab title
    says Google Sheets — a browser showing anything else is not a
    spreadsheet.
    """
    if exe is None:
        from vk_typing.target import get_foreground_exe

        exe = get_foreground_exe()
    exe = (exe or "").strip().lower()
    if exe in SPREADSHEET_EXES:
        return True
    if window_title is None:
        window_title = _foreground_window_title()
    title = (window_title or "").strip().lower()
    if not title:
        return False
    # Any known browser exe + a Sheets title. (A non-browser exe with
    # a Sheets title cannot happen in practice; the title check alone
    # is the signal — a spreadsheet exe already returned True above.)
    return any(m in title for m in _SHEET_TITLE_MARKERS)


# ---------------------------------------------------------------------------
# Command parsing
# ---------------------------------------------------------------------------

_CELL_RE = re.compile(r"\b([A-Za-z]{1,3})(\d{1,7})\b")

_BN_DIR = {"নিচে": "down", "উপরে": "up", "ডানে": "right", "বামে": "left"}
_EN_DIR = {"down": "down", "up": "up", "left": "left", "right": "right"}
_ALL_DIR_WORDS = set(_BN_DIR) | set(_EN_DIR)

# "move down 3" / "go down" / "নিচে যাও" — direction + optional count.
_MOVE_RE = re.compile(
    r"^(?:move\s+|go\s+|যাও\s+)?"
    r"(down|up|left|right|নিচে|উপরে|ডানে|বামে)"
    r"(?:\s+(\d+))?\s*(?:ঘর|cell|cells|যাও)?\s*$",
    re.IGNORECASE,
)
# Trailing direction after something else: "24 right", "২৪ ডানে".
_TRAILING_DIR_RE = re.compile(
    r"\s+(down|up|left|right|নিচে|উপরে|ডানে|বামে)\s*$", re.IGNORECASE)
# "go to B4" / "B4-এ যাও" / "সেল B4" / "go to cell B4".
_GOTO_WORDS = ("go to", "যাও", "সেল", "cell", "goto")


def _direction_of(word: str) -> str:
    w = word.strip().lower()
    return _BN_DIR.get(w) or _EN_DIR.get(w, "")


def _normalise(text: str) -> str:
    """Number words -> digits, Bengali digits -> Western, single spaces."""
    return re.sub(r"\s+", " ", words_to_digits(text.strip())).strip()


def parse_spreadsheet_command(transcript: str) -> list[dict]:
    """Parse one spoken transcript into spreadsheet actions.

    Returns a (possibly empty) list of action dicts. Empty list means
    "not a spreadsheet command" — the caller must fall through to
    normal dictation. Never raises on odd input.
    """
    if not transcript or not transcript.strip():
        return []
    text = _normalise(transcript)
    low = text.lower()

    # -- goto cell ------------------------------------------------------
    m = _CELL_RE.search(text)
    if m:
        cell = m.group(1).upper() + m.group(2)
        before = low[:m.start()].strip()
        after = low[m.end():].strip()
        # A cell reference counts as goto when the transcript is just
        # the reference, or says go/cell/যাও/সেল around it. "B4" alone
        # is a goto; "price B4" is not (that is dictation mentioning
        # a cell).
        gotoish = (
            not before and not after
            or any(w in before for w in _GOTO_WORDS)
            or "যাও" in after
            or before.endswith(("এ", "তে"))
        )
        if gotoish:
            return [{"kind": "goto_cell", "cell": cell}]

    # -- next / previous cell -------------------------------------------
    if low in ("next cell", "পরের ঘর", "পরের সেল", "next"):
        return [{"kind": "move", "direction": "right", "count": 1}]
    if low in ("previous cell", "prev cell", "আগের ঘর", "আগের সেল",
               "previous", "prev"):
        return [{"kind": "move", "direction": "left", "count": 1}]

    # -- move ------------------------------------------------------------
    m = _MOVE_RE.match(low)
    if m:
        direction = _direction_of(m.group(1))
        count = int(m.group(2)) if m.group(2) else 1
        if direction:
            return [{"kind": "move", "direction": direction, "count": count}]

    # -- number (+ optional trailing direction) --------------------------
    m = _TRAILING_DIR_RE.search(low)
    actions: list[dict] = []
    number_part = low
    if m:
        number_part = low[:m.start()].strip()
        direction = _direction_of(m.group(1))
    else:
        direction = ""
    # A bare number (digits, optional decimal, optional leading minus).
    if re.fullmatch(r"-?\d+(?:\.\d+)?", number_part):
        actions.append({"kind": "type_number", "value": number_part})
        if direction:
            actions.append({"kind": "move", "direction": direction,
                            "count": 1})
        return actions
    # Number + direction but the number part was not pure digits
    # (e.g. words_to_digits left something behind) — not a command.
    return []


# ---------------------------------------------------------------------------
# Mode object: detection + callback emission
# ---------------------------------------------------------------------------

def keys_for_action(action: dict) -> list[str]:
    """Pure mapping: action -> key names a real executor would press.

    goto_cell: Ctrl+G (Excel "Go To"), type the cell, Enter.
    move: arrow key, repeated *count* times.
    type_number: the digits as literal keystrokes.
    This function sends nothing; it only describes the keys.
    """
    kind = action.get("kind")
    if kind == "goto_cell":
        return ["ctrl+g"] + list(str(action.get("cell", ""))) + ["enter"]
    if kind == "move":
        arrows = {"down": "down", "up": "up",
                  "left": "left", "right": "right"}
        key = arrows.get(action.get("direction"), "right")
        return [key] * max(1, int(action.get("count", 1)))
    if kind == "type_number":
        return list(str(action.get("value", "")))
    return []


class SpreadsheetMode:
    """Spreadsheet mode: active only with a spreadsheet in front.

    ``on_action`` is called once per parsed action, in order. Tests
    pass a list-append callback and assert on the log — no real
    spreadsheet is ever needed.
    """

    def __init__(self, on_action=None):
        self.on_action = on_action or (lambda action: None)

    def active(self, exe: str | None = None,
               window_title: str | None = None) -> bool:
        """Is a spreadsheet the foreground app right now?"""
        return is_spreadsheet_foreground(exe=exe,
                                         window_title=window_title)

    def handle(self, transcript: str, exe: str | None = None,
               window_title: str | None = None) -> bool:
        """Handle one transcript. Returns True when it was a command.

        False means "not a spreadsheet command, or no spreadsheet in
        front" — the caller must fall through to normal dictation.
        The mode never swallows dictation outside a spreadsheet.
        """
        if not self.active(exe=exe, window_title=window_title):
            return False
        actions = parse_spreadsheet_command(transcript)
        if not actions:
            return False
        for action in actions:
            self.on_action(action)
        return True
