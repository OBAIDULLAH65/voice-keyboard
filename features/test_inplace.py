"""In-place correction geometry/state tests (pure, no Qt/Windows).

Run: python features/test_inplace.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from features.bn_check import Issue
from features.inplace import (
    Mark, OverlayState, Rect, card_position, caret_allows_inplace,
    find_segment_alignment, find_segment_offset, map_issues_to_marks,
    marks_cover_issues, physical_to_logical_rect, wavy_points,
)
from features.uia_focus import (
    FocusedText, _focused_from_pattern, _rects_from_flat,
    read_focused_segment,
)

PASS = []


def check(name, cond):
    assert cond, name
    PASS.append(name)
    print("PASS", name)


def test_rect_and_wave():
    r = Rect(100, 50, 60, 20)
    check("rect valid", r.is_valid() and r.right == 160
          and r.bottom == 70)
    check("rect invalid tiny", not Rect(0, 0, 1, 1).is_valid())
    check("drift small ok", not r.moved_by(Rect(101, 51, 60, 20)))
    check("drift scroll detected", r.moved_by(Rect(100, 90, 60, 20)))
    pts = wavy_points(r)
    check("wave spans word", pts[0][0] == 100 and pts[-1][0] == 160)
    check("wave under text", all(65 <= y <= 72 for _, y in pts))
    check("wave empty", wavy_points(Rect(0, 0, 0, 10)) == [])


def test_card_position():
    screen = Rect(0, 0, 1920, 1080)
    x, y = card_position(Rect(100, 100, 60, 20), 320, 160, screen)
    check("card below word", (x, y) == (100, 126))
    x, y = card_position(Rect(100, 1000, 60, 20), 320, 160, screen)
    check("card above near bottom", y == 1000 - 6 - 160)
    x, y = card_position(Rect(1850, 100, 60, 20), 320, 160, screen)
    check("card clamped right", x == 1920 - 320)
    x, y = card_position(Rect(10, 500, 60, 20), 320, 160,
                         Rect(0, 0, 300, 600))
    check("card clamped small screen", 0 <= x <= 300
          and 0 <= y <= 600)


def test_map_issues():
    issues = [
        Issue(0, 4, "কারন", "spelling", suggestions=["কারণ"]),
        Issue(5, 9, "word", "spelling", severity="info"),
        Issue(10, 14, "নাই", "spelling", severity="warning"),
        Issue(15, 19, "gone", "spelling"),
    ]
    rects = {(0, 4): [Rect(10, 10, 50, 18)],
             (5, 9): [Rect(70, 10, 40, 18)],
             (10, 14): [Rect(120, 10, 30, 18),
                        Rect(10, 34, 20, 18)]}  # wrapped word
    marks = map_issues_to_marks(issues, lambda a, b: rects.get((a, b), []))
    check("info + no-rect dropped", len(marks) == 2)
    check("error red", marks[0].colour == "#d93025")
    check("warning amber", marks[1].colour == "#e37400")
    check("wrapped word two fragments", len(marks[1].rects) == 2)
    check("anchor first fragment", marks[1].anchor.x == 120)


def test_segment_offset():
    doc = "আগের লেখা। আমি কারন জানি। আমি কারন জানি।"
    off = find_segment_offset(doc, "আমি কারন জানি।")
    check("last occurrence", doc[off:].startswith("আমি কারন")
          and off > 10)
    check("missing segment", find_segment_offset(doc, "নেই") == -1)
    check("empty segment", find_segment_offset(doc, "  ") == -1)


def test_overlay_state():
    issue = Issue(0, 4, "কারন", "spelling", suggestions=["কারণ"])
    mark = Mark(issue=issue, rects=[Rect(10, 10, 50, 18)])
    st = OverlayState()
    st.show(123, "আমি কারন জানি", [mark])
    check("visible", st.visible)
    check("same window stays", not st.should_hide(123))
    check("focus change hides", st.should_hide(999))
    check("scroll hides", st.should_hide(
        123, anchors_now=[Rect(10, 60, 50, 18)]))
    check("text gone hides", st.should_hide(
        123, document_text="সম্পূর্ণ অন্য লেখা"))
    st.hide()
    check("hidden", not st.visible and not st.should_hide(999))


def test_uia_helpers():
    rects = _rects_from_flat([10, 20, 50, 18, 0, 0, 0, 0, 70, 20, 30, 18])
    check("flat rects parsed, invalid dropped", len(rects) == 2)
    check("flat garbage", _rects_from_flat(None) == []
          and _rects_from_flat(["x"]) == [])
    if sys.platform != "win32":
        check("non-windows reader None",
              read_focused_segment("আমি কারন জানি") is None)


def test_round5_alignment():
    # App-normalised document text must still locate the segment,
    # with issue offsets mapping to the right characters.
    seg = "I don't recieve it."
    doc = "Note: I don’t recieve it. End"
    a = find_segment_alignment(doc, seg)
    i = seg.index("recieve")
    check("smart quote alignment", doc[a[i]:a[i + 7]] == "recieve")
    seg2 = "প্রথম লাইন\nআমি কারন জানি।"
    doc2 = "ভূমিকা\r\nপ্রথম লাইন\r\nআমি কারন জানি। শেষ"
    a2 = find_segment_alignment(doc2, seg2)
    check("crlf alignment end", doc2[a2[-1] - 1] == "।")
    seg3 = "আমি কারন জানি।"
    doc3 = seg3 + " মাঝখানে। " + seg3
    check("caret-near occurrence",
          find_segment_offset(doc3, seg3, caret_offset=len(seg3) + 1) == 0)
    check("caret before all -> panel",
          find_segment_offset("আগে। " + seg3, seg3, caret_offset=2) == -1)
    check("alignment missing", find_segment_alignment(doc, "নেই এখানে")
          is None)


def test_round5_marks_and_state():
    issues = [Issue(0, 4, "কারন", "grammar", severity="warning"),
              Issue(0, 4, "কারন", "spelling", suggestions=["কারণ"]),
              Issue(5, 9, "word", "spelling")]
    marks = map_issues_to_marks(
        issues, lambda a, b: [Rect(10, 10, 50, 18)])
    check("exact-span dedupe keeps error",
          len(marks) == 2 and marks[0].issue.severity == "error")
    check("huge cell rect dropped", map_issues_to_marks(
        issues[:1], lambda a, b: [Rect(0, 0, 900, 28)]) == [])
    check("coverage partial false",
          not marks_cover_issues(issues, marks[:1])
          and marks_cover_issues(issues, marks))
    check("dpi 150% conversion",
          physical_to_logical_rect(Rect(1500, 750, 90, 30), 1.5)
          == Rect(1000, 500, 60, 20))
    st = OverlayState()
    m1, m2 = marks
    st.show(123, "কারন word", [m1, m2], segment_offset=20)
    check("own card hwnd no hide",
          not st.should_hide(777, own_hwnds={777}))
    check("hwnd 0 unknown no hide", not st.should_hide(0))
    check("caret at end stays",
          not st.should_hide(123, caret_offset=20 + 9 + 1))
    check("caret moved hides", st.should_hide(123, caret_offset=40))
    check("caret inside hides", st.should_hide(123, caret_offset=22))
    check("caret_allows unknown", caret_allows_inplace(0, "কারন", None))
    check("remove one leaves other",
          st.remove_mark(m1) == 1 and st.visible)
    check("remove last hides", st.remove_mark(m2) == 0
          and not st.visible)


class _FakeRange:
    """Minimal UIA TextRange stand-in (see round-5 notes)."""

    def __init__(self, doc, start=0, end=None, text_override=None):
        self.doc, self.start = doc, start
        self.end = len(doc) if end is None else end
        self.text_override = text_override

    def Clone(self):
        return type(self)(self.doc, self.start, self.end,
                          self.text_override)

    def MoveEndpointByUnit(self, endpoint, unit, count):
        if endpoint == 0:
            new = max(0, min(len(self.doc), self.start + count))
            moved, self.start = new - self.start, new
        else:
            new = max(0, min(len(self.doc), self.end + count))
            moved, self.end = new - self.end, new
        return moved

    def MoveEndpointByRange(self, endpoint, target, target_ep):
        pos = target.start if target_ep == 0 else target.end
        if endpoint == 0:
            self.start = pos
        else:
            self.end = pos

    def GetText(self, _max):
        if self.text_override is not None:
            return self.text_override
        return self.doc[self.start:self.end]

    def GetBoundingRectangles(self):
        return [10, 10, 50, 18]


def test_round5_uia_verification():
    doc = "আমি কারন জানি"
    ft = FocusedText(hwnd=1, document_text=doc, segment_offset=0,
                     _range=_FakeRange(doc))
    check("verified rects returned", len(ft.rects_for_range(4, 8)) == 1)
    bad = FocusedText(hwnd=1, document_text=doc, segment_offset=0,
                      _range=_FakeRange(doc, text_override="অন্য লেখা"))
    check("text mismatch -> no rects", bad.rects_for_range(4, 8) == [])
    check("out of bounds -> no rects",
          ft.rects_for_range(4, 999) == [])

    seg = "আমি কারন জানি।"
    full = "আগের অনুচ্ছেদ।\n" + seg + " \nপরের অনুচ্ছেদ।"
    p_start = full.index(seg)

    class _Sel(_FakeRange):
        def ExpandToEnclosingUnit(self, unit):
            self.start, self.end = p_start, p_start + len(seg) + 1

    class _Pattern:
        @property
        def DocumentRange(self):
            return _FakeRange(full)

        def GetSelection(self):
            caret = p_start + len(seg) + 1
            return [_Sel(full, caret, caret)]

    focused = _focused_from_pattern(_Pattern(), seg, hwnd=9)
    check("paragraph scope snapshot",
          focused is not None
          and focused.document_text == seg + " "
          and focused.segment_offset == 0)
    check("caret from selection",
          focused.caret_offset() == len(seg) + 1)


if __name__ == "__main__":
    test_rect_and_wave()
    test_card_position()
    test_map_issues()
    test_segment_offset()
    test_overlay_state()
    test_uia_helpers()
    test_round5_alignment()
    test_round5_marks_and_state()
    test_round5_uia_verification()
    print(f"\nALL PASS ({len(PASS)} checks)")
