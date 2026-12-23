"""In-place (Grammarly-style) correction geometry + state — pure logic.

Owner clarification (2026-12-21): correction must appear where the
user writes (Word / Excel / browser / anywhere), as an underline
under the wrong word with a card on click — not only in Talkvia's own
panel. This module is the platform-free half of that layer:

  * Rect / wavy-underline geometry for a word's screen rectangle
  * card placement that stays on screen (below the word if it fits,
    above it otherwise, clamped horizontally; any monitor)
  * locating the dictated segment inside the document text even
    when the app normalised it (CRLF, smart quotes, ellipsis,
    em dash, NBSP, nukta form, space runs) — with an index
    alignment so issue offsets still land on the right characters
  * mapping checker Issues onto screen rects (one mark per span,
    implausible rects dropped -> panel fallback, never guessed)
  * hide-state rules: marks must vanish when the foreground window
    changes, the text scrolls/moves, or the caret leaves the
    segment — a stale underline over the wrong word, or an accept
    that backspaces from the wrong caret, is worse than none.
    Talkvia's own mark/card windows and an unknown (0) foreground
    handle never hide marks.
  * UIA physical pixels -> Qt logical pixels conversion (Windows
    display scaling), so marks land on the word at 125%/150%.

The Windows half (reading focused text + word rects via UI
Automation) lives in features/uia_focus.py; the Qt overlay widgets
live in ui/inplace_overlay.py. Nothing here imports Qt or Windows,
so it is unit-tested everywhere. Accept-only: this module never
changes text; it only decides where marks go and when they hide.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

# Underline colour per severity (matches the panel: red error,
# amber warning). Info (thesaurus) never gets an in-place mark.
SEVERITY_COLOURS = {"error": "#d93025", "warning": "#e37400"}
_SEVERITY_RANK = {"error": 0, "warning": 1, "info": 2}


@dataclass(frozen=True)
class Rect:
    """Screen rectangle (UIA physical px, or Qt logical px)."""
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
        return (all(math.isfinite(v) for v in
                    (self.x, self.y, self.width, self.height))
                and self.width >= min_w and self.height >= min_h)

    def moved_by(self, other: "Rect", tol: float = 2.0) -> bool:
        """True if this rect drifted from ``other`` beyond tolerance
        (scroll / window move / reflow -> marks are stale)."""
        return (abs(self.x - other.x) > tol
                or abs(self.y - other.y) > tol
                or abs(self.width - other.width) > tol
                or abs(self.height - other.height) > tol)


def physical_to_logical_rect(rect: Rect, dpr: float,
                             physical_origin=(0.0, 0.0),
                             logical_origin=(0.0, 0.0)) -> Rect:
    """UIA physical-pixel rect -> Qt logical-pixel rect.

    UIA GetBoundingRectangles returns physical screen pixels; Qt
    widget geometry is logical pixels. At 150% display scaling a
    word at physical x=1500 sits at logical x=1000 — placing the
    mark at 1500 would underline empty space far right of the
    word. ``physical_origin``/``logical_origin`` are the primary
    monitor's top-left in each coordinate space (both (0,0) for a
    single monitor). Mixed-DPI secondary monitors remain an
    approximation (honest limit; drift checks still use physical
    rects internally).
    """
    if not dpr or not math.isfinite(dpr) or dpr <= 0:
        return rect
    return Rect(
        logical_origin[0] + (rect.x - physical_origin[0]) / dpr,
        logical_origin[1] + (rect.y - physical_origin[1]) / dpr,
        rect.width / dpr,
        rect.height / dpr)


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
    horizontally clamped inside the screen. ``screen`` may be any
    monitor (negative origins included). Never covers the word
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


def _rect_plausible(rect: Rect, span_len: int) -> bool:
    """Reject geometry that cannot be the flagged word.

    Some apps return the whole cell / paragraph / block rect for a
    range (Excel grid, browser block). Underlining that whole area
    — and swallowing clicks over it — is worse than the panel.
    Generous bounds keep legit large-font / 200%-zoom words.
    """
    if not rect.is_valid():
        return False
    if rect.height > 140:
        return False
    if rect.width > max(360.0, 72.0 * max(1, span_len)):
        return False
    return True


def map_issues_to_marks(issues, rects_for_range) -> list[Mark]:
    """Pair checker issues with screen rects.

    ``rects_for_range(start, end)`` returns a list of Rect (one per
    line fragment) or [] when the app exposes no geometry. Issues
    with no plausible rect are dropped — the caller falls back to
    the panel for those, never guesses a position. Info-severity
    (thesaurus) issues never become marks. Duplicate spans (a
    spelling + a grammar rule on the same word) become ONE mark,
    keeping the most severe issue, so marks never stack.
    """
    best: dict[tuple[int, int], object] = {}
    order: list[tuple[int, int]] = []
    for issue in issues:
        if getattr(issue, "severity", "error") == "info":
            continue
        key = (issue.start, issue.end)
        if key not in best:
            best[key] = issue
            order.append(key)
        else:
            cur = best[key]
            rank = _SEVERITY_RANK.get(
                getattr(issue, "severity", "error"), 0)
            cur_rank = _SEVERITY_RANK.get(
                getattr(cur, "severity", "error"), 0)
            if rank < cur_rank or (
                    rank == cur_rank
                    and getattr(issue, "suggestions", None)
                    and not getattr(cur, "suggestions", None)):
                best[key] = issue
    marks: list[Mark] = []
    for key in order:
        issue = best[key]
        try:
            raw = rects_for_range(issue.start, issue.end)
        except Exception:
            raw = []
        rects: list[Rect] = []
        for r in raw or []:
            if (isinstance(r, Rect)
                    and _rect_plausible(r, issue.end - issue.start)
                    and r not in rects):
                rects.append(r)
        rects.sort(key=lambda r: (r.y, r.x))
        if rects:
            marks.append(Mark(issue=issue, rects=rects))
    return marks


def marks_cover_issues(issues, marks) -> bool:
    """True when every non-info issue has an in-place mark.

    Partial coverage must not silently drop issues: the caller
    shows the panel (complete list) instead of partial marks.
    """
    spans = {(m.issue.start, m.issue.end) for m in marks}
    return all((i.start, i.end) in spans for i in issues
               if getattr(i, "severity", "error") != "info")


# --- segment location with app normalisation ---------------------------
# Word autocorrect / browsers / Excel may store the dictated text
# normalised: CRLF line endings, curly quotes, ellipsis, em dash,
# NBSP, decomposed nukta, collapsed space runs. Exact search then
# fails and in-place silently never happens. Canonicalise both
# sides for SEARCH, but keep an index alignment so issue offsets
# (relative to the dictated segment) map to document indices.
_CANON_SINGLE = {
    "\u00a0": " ", "\u202f": " ", "\t": " ",
    "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"',
    "\u2013": "-",                      # en dash
    "\u09df": "\u09af\u09bc",           # য় -> য + ়
    "\u09dc": "\u09a1\u09bc",           # ড় -> ড + ়
    "\u09dd": "\u09a2\u09bc",           # ঢ় -> ঢ + ়
}
_SPACE_CHARS = " \t\u00a0\u202f"


def _canonical(text: str):
    """(canonical, canon->orig index map, orig->canon offset list)."""
    canon: list[str] = []
    index_map: list[int] = []
    orig_to_canon = [0] * (len(text) + 1)
    i = 0
    while i < len(text):
        ch = text[i]
        orig_to_canon[i] = len(canon)
        if text.startswith("\r\n", i):
            canon.append("\n")
            index_map.append(i)
            orig_to_canon[i + 1] = len(canon) - 1
            i += 2
        elif ch == "\r":
            canon.append("\n")
            index_map.append(i)
            i += 1
        elif ch == "\u2026":            # … -> ...
            for c in "...":
                canon.append(c)
                index_map.append(i)
            i += 1
        elif ch == "\u2014":            # — -> --
            for c in "--":
                canon.append(c)
                index_map.append(i)
            i += 1
        elif ch in _SPACE_CHARS:
            j = i
            while j < len(text) and text[j] in _SPACE_CHARS:
                orig_to_canon[j] = len(canon)
                j += 1
            canon.append(" ")
            index_map.append(i)
            i = j
        elif ch in ("\u200c", "\u200d"):  # ZWNJ/ZWJ: ignore for search
            i += 1
        elif ch in _CANON_SINGLE:
            for c in _CANON_SINGLE[ch]:
                canon.append(c)
                index_map.append(i)
            i += 1
        else:
            canon.append(ch)
            index_map.append(i)
            i += 1
    orig_to_canon[len(text)] = len(canon)
    return "".join(canon), index_map, orig_to_canon


def find_segment_alignment(document_text: str, segment: str,
                           caret_offset: int | None = None):
    """Align ``segment.strip()`` inside ``document_text``.

    Returns a list mapping each segment index (0..len) to the
    corresponding document index, or None when not found. With
    ``caret_offset`` known, only occurrences ending at/before the
    caret (+1 trailing space) count, nearest first — the dictated
    segment is the one the caret just left, not an identical
    sentence elsewhere in the document. Without a caret, the last
    occurrence wins (cursor sits right after dictation).
    """
    seg = segment.strip()
    if not seg or not document_text:
        return None
    doc_canon, doc_map, _ = _canonical(document_text)
    seg_canon, _, seg_orig_to_canon = _canonical(seg)
    if not seg_canon:
        return None
    starts = []
    pos = doc_canon.find(seg_canon)
    while pos >= 0:
        starts.append(pos)
        pos = doc_canon.find(seg_canon, pos + 1)
    if not starts:
        return None

    def doc_end(start: int) -> int:
        end_canon = start + len(seg_canon)
        if end_canon < len(doc_map):
            return doc_map[end_canon]
        return len(document_text)

    if caret_offset is not None:
        before = [s for s in starts if doc_end(s) <= caret_offset + 1]
        if not before:
            return None
        chosen = max(before, key=doc_end)
    else:
        chosen = starts[-1]
    alignment: list[int] = []
    for j in range(len(seg) + 1):
        canon_pos = chosen + seg_orig_to_canon[j]
        if canon_pos < len(doc_map):
            idx = doc_map[canon_pos]
        else:
            idx = len(document_text)
        if alignment and idx < alignment[-1]:
            idx = alignment[-1]
        alignment.append(idx)
    return alignment


def find_segment_offset(document_text: str, segment: str,
                        caret_offset: int | None = None) -> int:
    """Offset of the dictated ``segment`` inside the document text.

    -1 when not found (caller falls back to the panel). See
    find_segment_alignment for normalisation/caret rules.
    """
    alignment = find_segment_alignment(
        document_text, segment, caret_offset=caret_offset)
    return alignment[0] if alignment else -1


def caret_allows_inplace(segment_offset: int, segment: str,
                         caret_offset: int | None) -> bool:
    """Accept replaces by backspacing from the caret, so in-place
    is only safe while the caret still sits right after the
    segment (+ its trailing space). Unknown caret: allow (the
    overlay poll hides marks if a caret later proves moved)."""
    if caret_offset is None:
        return True
    end = segment_offset + len(segment.strip())
    return end <= caret_offset <= end + 1


class OverlayState:
    """Hide/show rules for in-place marks (stale marks must vanish).

    Marks are shown for one foreground window + one text snapshot.
    Any of these hides them immediately:
      * foreground window handle changes (app switch / focus loss)
        — except Talkvia's own mark/card windows (clicking a mark
        must not hide the card it just opened) and an unknown (0)
        handle on either side
      * the anchor rect drifts (scroll, window move, reflow)
      * the document text no longer contains the segment
      * the caret leaves the end of the segment (user typed more,
        clicked elsewhere — accept would backspace wrong text)
      * explicit dismiss / accept (text changed under the marks)
    Dismissing one mark leaves the others up.
    """

    def __init__(self) -> None:
        self.visible = False
        self.hwnd: int = 0
        self.segment: str = ""
        self.segment_offset: int | None = None
        self._marks: list[Mark] = []
        self._anchors: list[Rect] = []

    def show(self, hwnd: int, segment: str, marks: list[Mark],
             segment_offset: int | None = None) -> None:
        self.visible = bool(marks)
        self.hwnd = hwnd
        self.segment = segment
        self.segment_offset = segment_offset
        self._marks = list(marks)
        self._anchors = [m.anchor for m in marks]

    def hide(self) -> None:
        self.visible = False
        self.hwnd = 0
        self.segment = ""
        self.segment_offset = None
        self._marks = []
        self._anchors = []

    @property
    def marks(self) -> list[Mark]:
        return list(self._marks)

    def remove_mark(self, mark: Mark) -> int:
        """Dismiss one mark; returns how many remain."""
        if mark in self._marks:
            self._marks.remove(mark)
            self._anchors = [m.anchor for m in self._marks]
        self.visible = bool(self._marks)
        return len(self._marks)

    def should_hide(self, hwnd: int,
                    anchors_now: list[Rect] | None = None,
                    document_text: str | None = None,
                    caret_offset: int | None = None,
                    own_hwnds=()) -> bool:
        if not self.visible:
            return False
        if (hwnd and self.hwnd and hwnd != self.hwnd
                and hwnd not in own_hwnds):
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
        if caret_offset is not None and self.segment_offset is not None:
            if not caret_allows_inplace(
                    self.segment_offset, self.segment, caret_offset):
                return True
        return False
