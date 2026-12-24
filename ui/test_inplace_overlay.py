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
    # No real foreground window here (hwnd 42 is synthetic): the
    # 400ms stale poll would hide marks mid-test depending on CI
    # timing (27z Spellcheck failure, card already None). Stale
    # logic itself is covered via OverlayState tests.
    overlay.POLL_MS = 3_600_000
    accepted, learned = [], []
    overlay.accept_requested.connect(
        lambda i, s: accepted.append((i.word, s)))
    overlay.learn_requested.connect(learned.append)

    check("marks show", overlay.show_marks(
        42, "আমি কারন জানি", [mark]) and overlay.marks_visible)
    check("one mark widget", len(overlay._marks) == 1)
    widget = overlay._marks[0]
    check("mark at word rect", widget.x() == 200
          and 300 < widget.y() <= 300 + 22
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

    # Round 5: underline is a strip under the word (word itself
    # stays clickable), marks/card never take keyboard focus.
    from PySide6.QtCore import Qt
    overlay.show_marks(42, "আমি কারন জানি", [mark])
    widget = overlay._marks[0]
    check("mark is underline strip",
          widget.y() >= 300 + 22 - 8 and widget.y() + widget.height()
          <= 300 + 22 + 5)
    check("mark no-focus flag",
          bool(widget.windowFlags()
               & Qt.WindowType.WindowDoesNotAcceptFocus))
    widget.clicked.emit(mark)
    app.processEvents()
    check("card no-focus flag",
          bool(overlay._card.windowFlags()
               & Qt.WindowType.WindowDoesNotAcceptFocus))
    check("timeout paused while card open",
          not overlay._timeout.isActive())
    overlay._card.close()
    app.processEvents()
    check("card esc-close keeps marks, timeout resumes",
          overlay.marks_visible and overlay._card is None
          and overlay._timeout.isActive())
    overlay.hide_marks()

    # Round 5: dismissing one mark leaves the other up.
    issue2 = Issue(9, 13, "word", "spelling", suggestions=["words"])
    mark2 = Mark(issue=issue2, rects=[Rect(300, 300, 50, 22)])
    overlay.show_marks(42, "আমি কারন word", [mark, mark2])
    check("two marks shown", len(overlay._marks) == 2)
    overlay._marks[0].clicked.emit(mark)
    app.processEvents()
    dismiss = [b for b in overlay._card.findChildren(QPushButton)
               if "বাদ দাও" in b.text()]
    dismiss[0].click()
    app.processEvents()
    check("dismiss one leaves other",
          overlay.marks_visible and len(overlay._marks) == 1
          and overlay._marks[0]._mark is mark2)
    overlay.hide_marks()

    # Round 5: long explanation/suggestions wrap inside the card.
    long_issue = Issue(
        0, 4, "কারন", "spelling",
        suggestions=["কারণে অনেক লম্বা একটি প্রস্তাবিত বাক্যাংশ এখানে"],
        explanation="এটি একটি অনেক লম্বা ব্যাখ্যা যা কার্ডের ভিতরে "
                    "ভেঙে ভেঙে দেখানো উচিত যাতে কার্ড পর্দার "
                    "বাইরে চলে না যায় এবং পড়া যায়।")
    long_mark = Mark(issue=long_issue, rects=[Rect(200, 300, 60, 22)])
    overlay.show_marks(42, "কারন", [long_mark])
    overlay._marks[0].clicked.emit(long_mark)
    app.processEvents()
    check("card width capped", overlay._card is not None
          and overlay._card.width() <= 400)
    overlay.hide_marks()
    print(f"\nALL PASS ({len(PASS)} checks)")


if __name__ == "__main__":
    main()
