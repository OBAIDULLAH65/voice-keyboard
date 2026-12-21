"""In-place correction geometry/state tests (pure, no Qt/Windows).

Run: python features/test_inplace.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))

from features.bn_check import Issue
from features.inplace import (
    Mark, OverlayState, Rect, card_position, find_segment_offset,
    map_issues_to_marks, wavy_points,
)
from features.uia_focus import _rects_from_flat, read_focused_segment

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


if __name__ == "__main__":
    test_rect_and_wave()
    test_card_position()
    test_map_issues()
    test_segment_offset()
    test_overlay_state()
    test_uia_helpers()
    print(f"\nALL PASS ({len(PASS)} checks)")
