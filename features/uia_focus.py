"""Read focused text + word screen-rects via Windows UI Automation.

This is how the in-place underline finds the wrong word inside
Word / Excel / a browser: UIA's TextPattern gives the document text
and, for any character range, its bounding rectangles on screen
(GetBoundingRectangles). Grammarly-style, no clipboard, no text
injection, read-only.

Robustness rules (round 5):
  * Paragraph scope first: the caret's paragraph is read, not the
    whole document (faster, more private, and an identical
    sentence elsewhere cannot be mistaken for the dictated one).
    Whole-document fallback only when the segment is not in the
    caret paragraph. The caret position is read from the UIA
    selection so callers can refuse in-place when the caret has
    moved away from the segment (accept backspaces from the
    caret — wrong caret would delete wrong text).
  * Rects are verified: the sub-range's own text must equal the
    expected document substring before its rects are trusted.
    Endpoint-move quirks, character-unit differences (combining
    marks, emoji) or a stale snapshot then yield NO rects and the
    caller falls back to the panel — never a mark on a wrong word.
  * App-normalised text (CRLF, smart quotes, …) is located via
    the alignment in features/inplace.py.

Honest limits (owner-laptop verification still needed):
  * Works only where the app exposes UIA TextPattern with real
    geometry — Word/Excel/modern browsers generally do; some apps
    expose text without rects, or nothing at all. Every failure
    returns None and the caller falls back to the Talkvia panel.
  * Rects are a snapshot: scrolling/moving makes them stale, which
    is why OverlayState hides marks on drift/focus/caret change.
  * Late-bound COM via comtypes (same approach as
    features/context.py); comtypes/pywin32 are Windows packaging
    deps, imported lazily, never required on Linux/CI import.

Nothing here modifies text. Accept/replace stays in main.py
(backspace + retype, clipboard-free, accept-only).
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

from features.inplace import Rect, find_segment_alignment

_UIA_CLSID = "{ff48dba4-60ef-4201-aa87-54103eef594e}"
_TEXT_PATTERN_ID = 10014
_FONT_NAME_ATTRIBUTE_ID = 40012  # UIA_FontNameAttributeId
# TextPatternRangeEndpoint: Start=0, End=1
_ENDPOINT_START, _ENDPOINT_END = 0, 1
# TextUnit: Character=0, Format=1, Word=2, Line=3, Paragraph=4,
# Page=5, Document=6
_UNIT_CHARACTER = 0
_UNIT_PARAGRAPH = 4


@dataclass
class FocusedText:
    """Snapshot of the focused control's text + geometry source.

    ``document_text`` is the paragraph text when paragraph scope
    succeeded, else the whole document; ``segment_offset`` and
    ``alignment`` are relative to it. ``caret_offset()`` re-reads
    the live selection when possible (poll use), else returns the
    snapshot value, else None (unknown).
    """
    hwnd: int
    document_text: str
    segment_offset: int          # where the dictated segment starts
    _range: object = None        # UIA TextRange (base), Windows only
    alignment: list | None = None
    _pattern: object = field(default=None, repr=False)
    _caret: int | None = field(default=None, repr=False)

    def caret_offset(self) -> int | None:
        """Caret index relative to document_text, or None."""
        if self._pattern is not None and self._range is not None:
            try:
                sel = _first_selection(self._pattern)
                if sel is None:
                    return None
                return _range_offset_of(self._range, sel)
            except Exception:
                return None
        return self._caret

    def rects_for_range(self, start: int, end: int) -> list[Rect]:
        """Screen rects for segment-relative [start, end).

        Verified: returns [] unless the provider sub-range's text
        is exactly the expected substring.
        """
        if self._range is None or end <= start or start < 0:
            return []
        if self.alignment is not None and end < len(self.alignment):
            doc_start = self.alignment[start]
            doc_end = self.alignment[end]
        else:
            doc_start = self.segment_offset + start
            doc_end = self.segment_offset + end
        if (doc_start < 0 or doc_end > len(self.document_text)
                or doc_end <= doc_start):
            return []
        expected = self.document_text[doc_start:doc_end]
        try:
            sub = self._range.Clone()
            # Move start endpoint forward to doc_start, then end
            # endpoint back to doc_end (base range spans
            # document_text). Counts are advisory — providers may
            # count character units differently — the text check
            # below is the authoritative verification.
            sub.MoveEndpointByUnit(
                _ENDPOINT_START, _UNIT_CHARACTER, doc_start)
            sub.MoveEndpointByUnit(
                _ENDPOINT_END, _UNIT_CHARACTER,
                -(len(self.document_text) - doc_end))
            if (sub.GetText(-1) or "") != expected:
                return []
            return _rects_from_flat(sub.GetBoundingRectangles())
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


def _first_selection(pattern):
    """First selection range from a TextPattern, or None."""
    try:
        selection = pattern.GetSelection()
    except Exception:
        return None
    if selection is None:
        return None
    try:
        if len(selection) == 0:
            return None
        return selection[0]
    except Exception:
        return selection


def _range_offset_of(base_range, target_range) -> int:
    """Character offset of target start within base range text."""
    clone = base_range.Clone()
    clone.MoveEndpointByRange(
        _ENDPOINT_END, target_range, _ENDPOINT_START)
    return len(clone.GetText(-1) or "")


def _focused_from_pattern(pattern, segment: str,
                          hwnd: int = 0) -> FocusedText | None:
    """Build a FocusedText from a UIA TextPattern (testable seam)."""
    seg = segment.strip()
    if not seg:
        return None
    try:
        doc_range = pattern.DocumentRange
        document_text = doc_range.GetText(-1) or ""
    except Exception:
        return None
    sel = _first_selection(pattern)

    # Paragraph scope: read only the caret's paragraph.
    if sel is not None:
        try:
            para = sel.Clone()
            para.ExpandToEnclosingUnit(_UNIT_PARAGRAPH)
            para_text = para.GetText(-1) or ""
            caret_para = _range_offset_of(para, sel)
            alignment = find_segment_alignment(
                para_text, seg, caret_offset=caret_para)
            if alignment is not None:
                return FocusedText(
                    hwnd=hwnd, document_text=para_text,
                    segment_offset=alignment[0], _range=para,
                    alignment=alignment, _pattern=pattern,
                    _caret=caret_para)
        except Exception:
            pass

    caret_doc = None
    if sel is not None:
        try:
            caret_doc = _range_offset_of(doc_range, sel)
        except Exception:
            caret_doc = None
    alignment = find_segment_alignment(
        document_text, seg, caret_offset=caret_doc)
    if alignment is None:
        return None
    return FocusedText(
        hwnd=hwnd, document_text=document_text,
        segment_offset=alignment[0], _range=doc_range,
        alignment=alignment, _pattern=pattern, _caret=caret_doc)


def foreground_hwnd() -> int:
    """Foreground window handle (0 when unavailable / non-Windows)."""
    if sys.platform != "win32":
        return 0
    try:
        import ctypes
        return int(ctypes.windll.user32.GetForegroundWindow())
    except Exception:
        return 0


def primary_monitor_physical_origin() -> tuple[int, int]:
    """Primary monitor top-left in physical pixels ((0,0) fallback).

    Needed to convert UIA physical rects to Qt logical pixels
    under display scaling when another monitor sits left/above
    the primary. Read-only EnumDisplayMonitors; any failure is
    (0, 0), which is exact for single-monitor setups.
    """
    if sys.platform != "win32":
        return (0, 0)
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        result = [(0, 0)]
        proc_type = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

        def _cb(hmonitor, _hdc, _rect, _data):
            info = MONITORINFO()
            info.cbSize = ctypes.sizeof(MONITORINFO)
            if ctypes.windll.user32.GetMonitorInfoW(
                    hmonitor, ctypes.byref(info)):
                if info.dwFlags & 1:  # MONITORINFOF_PRIMARY
                    result[0] = (info.rcMonitor.left,
                                 info.rcMonitor.top)
            return True

        ctypes.windll.user32.EnumDisplayMonitors(
            None, None, proc_type(_cb), None)
        return result[0]
    except Exception:
        return (0, 0)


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
        return _focused_from_pattern(
            pattern, segment, hwnd=foreground_hwnd())
    except Exception:
        return None


def _selected_from_pattern(pattern) -> str | None:
    """Selected text from a TextPattern (testable seam).

    Clipboard-free: reads the UIA selection range directly.
    Returns None when nothing is selected or on any failure.
    """
    sel = _first_selection(pattern)
    if sel is None:
        return None
    try:
        text = sel.GetText(-1) or ""
    except Exception:
        return None
    return text if text.strip() else None


def read_selected_text() -> str | None:
    """Text selected in the focused app, or None.

    For selected-text check: the caller runs the offline checker
    on the returned text and shows the panel; replacing stays
    accept-only through the existing apply path. No clipboard
    is read or written. Windows-only; None elsewhere.
    """
    if sys.platform != "win32":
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
        return _selected_from_pattern(pattern)
    except Exception:
        return None


def _font_name_from_pattern(pattern) -> str | None:
    """Font name at the caret from a TextPattern (testable seam).

    Reads UIA_FontNameAttributeId on the selection range. Some
    providers return a mixed/unknown sentinel or raise; anything
    that is not a plain non-empty string is None (caller falls
    back to the manual/default font — never guesses).
    """
    sel = _first_selection(pattern)
    if sel is None:
        return None
    try:
        value = sel.GetAttributeValue(_FONT_NAME_ATTRIBUTE_ID)
    except Exception:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def read_caret_font_name() -> str | None:
    """Font already set at the cursor in the focused app, or None.

    Owner 2027-01-02: writing in a Word file set to SutonnyMJ /
    Sonar Bangla / a Unicode font should make dictated text come
    up that way automatically. Windows UIA only; None elsewhere
    or when the app does not expose the caret font.
    """
    if sys.platform != "win32":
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
        return _font_name_from_pattern(pattern)
    except Exception:
        return None
