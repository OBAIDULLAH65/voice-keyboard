"""Read focused text + word screen-rects via Windows UI Automation.

This is how the in-place underline finds the wrong word inside
Word / Excel / a browser: UIA's TextPattern gives the document text
and, for any character range, its bounding rectangles on screen
(GetBoundingRectangles). Grammarly-style, no clipboard, no text
injection, read-only.

Honest limits (prototype, owner-laptop verification still needed):
  * Works only where the app exposes UIA TextPattern with real
    geometry — Word/Excel/modern browsers generally do; some apps
    expose text without rects, or nothing at all. Every failure
    returns None and the caller falls back to the Bolun panel.
  * Rects are a snapshot: scrolling/moving makes them stale, which
    is why OverlayState hides marks on drift/focus change.
  * Late-bound COM via comtypes (same approach as
    features/context.py); comtypes/pywin32 are Windows packaging
    deps, imported lazily, never required on Linux/CI import.

Nothing here modifies text. Accept/replace stays in main.py
(backspace + retype, clipboard-free, accept-only).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

from features.inplace import Rect, find_segment_offset

_UIA_CLSID = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
_TEXT_PATTERN_ID = 10014
# TextPatternRangeEndpoint: Start=0, End=1
_ENDPOINT_START, _ENDPOINT_END = 0, 1
# TextUnit: Character=0
_UNIT_CHARACTER = 0


@dataclass
class FocusedText:
    """Snapshot of the focused control's text + geometry source."""
    hwnd: int
    document_text: str
    segment_offset: int          # where the dictated segment starts
    _range: object = None        # UIA TextRange (document), Windows only

    def rects_for_range(self, start: int, end: int) -> list[Rect]:
        """Screen rects for segment-relative [start, end)."""
        if self._range is None or end <= start:
            return []
        try:
            sub = self._range.Clone()
            # Move start endpoint forward to segment_offset+start,
            # then end endpoint to segment_offset+end.
            sub.MoveEndpointByUnit(
                _ENDPOINT_START, _UNIT_CHARACTER,
                self.segment_offset + start)
            sub.MoveEndpointByUnit(
                _ENDPOINT_END, _UNIT_CHARACTER,
                -(len(self.document_text)
                  - (self.segment_offset + end)))
            raw = sub.GetBoundingRectangles()
            return _rects_from_flat(raw)
        except Exception:
            return []


def _rects_from_flat(raw) -> list[Rect]:
    """UIA returns a flat sequence [x, y, w, h, x, y, w, h, ...]."""
    try:
        nums = [float(v) for v in raw]
    except (TypeError, ValueError):
        return []
    rects = []
    for i in range(0, len(nums) - 3, 4):
        rects.append(Rect(nums[i], nums[i + 1], nums[i + 2], nums[i + 3]))
    return [r for r in rects if r.is_valid()]


def foreground_hwnd() -> int:
    """Foreground window handle (0 when unavailable / non-Windows)."""
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def read_focused_segment(segment: str) -> FocusedText | None:
    """Locate ``segment`` in the focused control; None on any failure.

    Failure is normal (app without UIA geometry, focus elsewhere,
    segment already edited) — caller falls back to the panel.
    """
    if sys.platform != "win32" or not segment.strip():
        return None
    try:
        import comtypes.client  # type: ignore
    except ImportError:
        return None
    try:
        uia = comtypes.client.CreateObject(_UIA_CLSID)
        element = uia.GetFocusedElement()
        if element is None:
            return None
        pattern = element.GetCurrentPattern(_TEXT_PATTERN_ID)
        if pattern is None:
            return None
        doc_range = pattern.DocumentRange
        document_text = doc_range.GetText(-1) or ""
        offset = find_segment_offset(document_text, segment)
        if offset < 0:
            return None
        return FocusedText(
            hwnd=foreground_hwnd(),
            document_text=document_text,
            segment_offset=offset,
            _range=doc_range)
    except Exception:
        return None
