"""In-place overlay UI test (offscreen Qt; runs in Windows CI).

Proves: marks show at the word rect, click opens the card, accept
emits the suggestion (accept-only), dismiss/learn hide marks.
Geometry here is synthetic — real Word/Excel rect accuracy needs
the owner's laptop.

Run: QT_QPA_PLATFORM=offscreen python ui/test_inplace_overlay.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from features.bn_check import Issue
from features.inplace import Mark, Rect
from ui.inplace_overlay import InplaceOverlay

PASS = []


def check(name, cond):
    assert cond, name
    PASS.append(name)
    print("PASS", name)


def main():
    app = QApplication(sys.argv)
    issue = Issue(4, 8, "কারন", "spelling", suggestions=["কারণ"],
                  explanation="ণত্ব বিধান: র-এর পর ণ হয়।")
    mark = Mark(issue=issue, rects=[Rect(200, 300, 60, 22)])
    overlay = InplaceOverlay()
    accepted, learned = [], []
    overlay.accept_requested.connect(
        lambda i, s: accepted.append((i.word, s)))
    overlay.learn_requested.connect(learned.append)

    check("marks show", overlay.show_marks(
        42, "আমি কারন জানি", [mark]) and overlay.marks_visible)
    check("one mark widget", len(overlay._marks) == 1)
    widget = overlay._marks[0]
    check("mark at word rect", widget.x() == 200 and widget.y() == 300
          and widget.width() >= 60)

    widget.clicked.emit(mark)
    app.processEvents()
    check("card opened", overlay._card is not None
          and overlay._card.isVisible())
    buttons = overlay._card.findChildren(QPushButton)
    fix = [b for b in buttons if "কারণ" in b.text()]
    check("fix button present", len(fix) == 1)
    fix[0].click()
    app.processEvents()
    check("accept emitted", accepted == [("কারন", "কারণ")])
    check("marks hidden after accept", not overlay.marks_visible)

    # Learn path hides marks and emits the word.
    overlay.show_marks(42, "আমি কারন জানি", [mark])
    overlay._marks[0].clicked.emit(mark)
    app.processEvents()
    keep = [b for b in overlay._card.findChildren(QPushButton)
            if "ঠিক আছে" in b.text()]
    check("learn button present", len(keep) == 1)
    keep[0].click()
    app.processEvents()
    check("learn emitted", learned == ["কারন"])
    check("marks hidden after learn", not overlay.marks_visible)

    # No marks -> nothing shown (panel fallback is caller's job).
    check("empty marks no show",
          not overlay.show_marks(42, "সব ঠিক", []))
    print(f"\nALL PASS ({len(PASS)} checks)")


if __name__ == "__main__":
    main()
