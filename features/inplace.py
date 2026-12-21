"""In-place (Grammarly-style) correction geometry + state — pure logic.

Owner clarification (2026-12-21): correction must appear where the
user writes (Word / Excel / browser / anywhere), as an underline
under the wrong word with a card on click — not only in Bolun's own
panel. This module is the platform-free half of that layer:

  * Rect / wavy-underline geometry for a word's screen rectangle
  * card placement that stays on screen (below the word if it fits,
    above it otherwise, clamped horizontally)
  * mapping checker Issues onto screen rects (one mark per line
    fragment; issues without a rect are dropped -> panel fallback)
  * hide-state rules: marks must vanish when the foreground window
    changes, the text scrolls/moves, or focus is lost — a stale
    underline over the wrong word is worse than none.

The Windows half (reading focused text + word rects via UI
Automation) lives in features/uia_focus.py; the Qt overlay widgets
live in ui/inplace_overlay.py. Nothing here imports Qt or Windows,
so it is unit-tested everywhere. Accept-only: this module never
changes text; it only decides where marks go and when they hide.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Underline colour per severity (matches the panel: red error,
# amber warning). Info (thesaurus) never gets an in-place mark.
SEVERITY_COLOURS = {"error": "#d93025", "warning": "#e37400"}


@dataclass(frozen=True)
class Rect:
    """Screen rectangle in physical pixels (UIA coordinates)."""
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height

    def is_valid(self, min_w: float = 2.0, min_h: float = 4.0) -> bool:
        return self.width >= min_w and self.height >= min_h

    def moved_by(self, other: "Rect", tol: float = 2.0) -> bool:
        """True if this rect drifted from ``other`` beyond tolerance
        (scroll / window move / reflow -> marks are stale)."""
        return (abs(self.x - other.x) > tol
                or abs(self.y - other.y) > tol
                or abs(self.width - other.width) > tol
                or abs(self.height - other.height) > tol)


def wavy_points(rect: Rect, amplitude: float = 1.6,
                wavelength: float = 6.0) -> list[tuple[float, float]]:
    """Polyline points for a wavy underline under ``rect``.

    The wave sits just below the text baseline area (bottom of the
    rect), spanning the word width. Pure geometry, unit-tested.
    """
    if rect.width <= 0:
        return []
    y = rect.bottom - 1.0
    points: list[tuple[float, float]] = []
    steps = max(2, int(rect.width / (wavelength / 2.0)))
    for i in range(steps + 1):
        x = rect.x + rect.width * i / steps
        dy = amplitude if i % 2 else -amplitude
        points.append((x, y + dy))
    return points


def card_position(word: Rect, card_w: float, card_h: float,
                  screen: Rect, gap: float = 6.0) -> tuple[float, float]:
    """Top-left for the suggestion card near ``word``.

    Below the word when it fits on screen, above it otherwise;
    horizontally clamped inside the screen. Never covers the word
    itself when there is room on either side.
    """
    x = min(max(word.x, screen.x), max(screen.x, screen.right - card_w))
    below_y = word.bottom + gap
    if below_y + card_h <= screen.bottom:
        return (x, below_y)
    above_y = word.y - gap - card_h
    if above_y >= screen.y:
        return (x, above_y)
    # Neither side fits fully: clamp vertically on screen.
    y = min(max(below_y, screen.y), max(screen.y, screen.bottom - card_h))
    return (x, y)


@dataclass
class Mark:
    """One in-place underline: an issue + where it sits on screen."""
    issue: object                 # features.bn_check.Issue
    rects: list[Rect] = field(default_factory=list)  # per line fragment

    @property
    def colour(self) -> str:
        return SEVERITY_COLOURS.get(
            getattr(self.issue, "severity", "error"), "#d93025")

    @property
    def anchor(self) -> Rect:
        """Rect the card hangs from (first fragment)."""
        return self.rects[0]


def map_issues_to_marks(issues, rects_for_range) -> list[Mark]:
    """Pair checker issues with screen rects.

    ``rects_for_range(start, end)`` returns a list of Rect (one per
    line fragment) or [] when the app exposes no geometry. Issues
    with no valid rect are dropped — the caller falls back to the
    panel for those, never guesses a position. Info-severity
    (thesaurus) issues never become marks.
    """
    marks: list[Mark] = []
    for issue in issues:
        if getattr(issue, "severity", "error") == "info":
            continue
        try:
            rects = [r for r in rects_for_range(issue.start, issue.end)
                     if isinstance(r, Rect) and r.is_valid()]
        except Exception:
            rects = []
        if rects:
            marks.append(Mark(issue=issue, rects=rects))
    return marks


def find_segment_offset(document_text: str, segment: str) -> int:
    """Offset of the dictated ``segment`` inside the document text.

    The cursor sits right after the segment, so the LAST occurrence
    is the one just dictated. -1 when not found (caller falls back
    to the panel). Whitespace at the edges is ignored on both sides.
    """
    seg = segment.strip()
    if not seg or not document_text:
        return -1
    idx = document_text.rfind(seg)
    if idx >= 0:
        return idx
    # The app may have normalised trailing space / line endings.
    normalised = document_text.replace("\r\n", "\n")
    return normalised.rfind(seg)


class OverlayState:
    """Hide/show rules for in-place marks (stale marks must vanish).

    Marks are shown for one foreground window + one text snapshot.
    Any of these hides them immediately:
      * foreground window handle changes (app switch / focus loss)
      * the anchor rect drifts (scroll, window move, reflow)
      * the document text no longer contains the segment
      * explicit dismiss / accept (text changed under the marks)
    """

    def __init__(self) -> None:
        self.visible = False
        self.hwnd: int = 0
        self.segment: str = ""
        self._anchors: list[Rect] = []

    def show(self, hwnd: int, segment: str, marks: list[Mark]) -> None:
        self.visible = bool(marks)
        self.hwnd = hwnd
        self.segment = segment
        self._anchors = [m.anchor for m in marks]

    def hide(self) -> None:
        self.visible = False
        self.hwnd = 0
        self.segment = ""
        self._anchors = []

    def should_hide(self, hwnd: int,
                    anchors_now: list[Rect] | None = None,
                    document_text: str | None = None) -> bool:
        if not self.visible:
            return False
        if hwnd != self.hwnd:
            return True
        if anchors_now is not None:
            if len(anchors_now) != len(self._anchors):
                return True
            if any(now.moved_by(old)
                   for now, old in zip(anchors_now, self._anchors)):
                return True
        if document_text is not None and \
                find_segment_offset(document_text, self.segment) < 0:
            return True
        return False
