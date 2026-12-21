"""Offscreen UI test for the বানান পরীক্ষা panel (accept-only UX).

Run: QT_QPA_PLATFORM=offscreen python ui/test_bn_check_panel.py
Proves: issues are listed with suggestion buttons, text does NOT
change until a suggestion is clicked, clicking replaces only that
word, "এই বানান ঠিক আছে" learns the word so recheck passes, and
apply emits the corrected text. No auto-fix anywhere.
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QLabel, QPushButton,
)

from features.bn_check import get_checker  # noqa: E402
from ui.bn_check_panel import BnCheckPanel  # noqa: E402


def buttons(panel, needle):
    return [b for b in panel.findChildren(QPushButton)
            if needle in b.text()]


def main() -> int:
    app = QApplication(sys.argv)
    text = "আমি বাংলাদেস যাবো স্মার্টওয়াচ recieve"
    panel = BnCheckPanel(text, get_checker())
    panel.show()
    app.processEvents()

    # Issues shown, text untouched before any click (accept-only).
    assert panel.corrected_text() == text, panel.corrected_text()
    assert "সম্ভাব্য ভুল" in panel.status.text(), panel.status.text()
    sug = buttons(panel, "বাংলাদেশ")
    assert sug, [b.text() for b in panel.findChildren(QPushButton)]
    print("PASS panel lists issues, text unchanged before click")

    # Screenshot proof when a writable path is given.
    shot = os.environ.get("BN_PANEL_SCREENSHOT")
    if shot:
        panel.grab().save(shot)
        print(f"screenshot saved: {shot}")

    # Accept the Bengali suggestion: only that word changes.
    sug[0].click()
    app.processEvents()
    assert "বাংলাদেশ" in panel.corrected_text(), panel.corrected_text()
    assert "বাংলাদেস" not in panel.corrected_text()
    assert "recieve" in panel.corrected_text()  # others untouched
    print("PASS accept replaces only the clicked word")

    # Accept the English suggestion.
    eng = buttons(panel, "receive")
    assert eng, [b.text() for b in panel.findChildren(QPushButton)]
    eng[0].click()
    app.processEvents()
    assert "receive" in panel.corrected_text(), panel.corrected_text()
    print("PASS english suggestion accepted")

    # Learn the loanword: recheck must stop flagging it.
    learned = []
    panel.learn_requested.connect(learned.append)
    keep = buttons(panel, "এই বানান ঠিক আছে")
    assert keep, "learn button missing"
    keep[0].click()
    app.processEvents()
    assert learned and "স্মার্টওয়াচ" in learned[0], learned
    assert "স্মার্টওয়াচ" in panel.corrected_text()  # word itself kept
    assert not buttons(panel, "এই বানান ঠিক আছে"), \
        "learned word still flagged"
    print("PASS learn adds to personal dictionary, recheck clean")

    # Stats + Bengali explanation are shown.
    assert "শব্দ" in panel.stats_label.text(), panel.stats_label.text()
    labels = [w.text() for w in panel.findChildren(QLabel)]
    print("PASS stats shown:", panel.stats_label.text())

    # Undo restores the text before the last accepted fix.
    panel2 = BnCheckPanel("আমি বাংলাদেস যাবো", get_checker())
    panel2.show()
    app.processEvents()
    buttons(panel2, "বাংলাদেশ")[0].click()
    app.processEvents()
    assert "বাংলাদেশ" in panel2.corrected_text()
    panel2.undo_btn.click()
    app.processEvents()
    assert panel2.corrected_text() == "আমি বাংলাদেস যাবো", \
        panel2.corrected_text()
    print("PASS undo restores previous text")

    # Explanation text present on an issue row.
    labels2 = [w.text() for w in panel2.findChildren(QLabel)]
    assert any("অভিধানে" in t for t in labels2), labels2
    print("PASS Bengali explanation shown")

    # Ignore once hides one occurrence; ignore all hides every one.
    panel3 = BnCheckPanel("বাংলাদেস recieve", get_checker())
    panel3.show()
    app.processEvents()
    assert len(buttons(panel3, "একবার এড়াও")) == 2
    buttons(panel3, "একবার এড়াও")[0].click()
    app.processEvents()
    assert len(buttons(panel3, "একবার এড়াও")) == 1
    assert panel3.corrected_text() == "বাংলাদেস recieve"
    panel4 = BnCheckPanel("আমি বাংলাদেস যাবো", get_checker())
    panel4.show()
    app.processEvents()
    buttons(panel4, "সবসময় এড়াও")[0].click()
    app.processEvents()
    assert "কোনো ভুল" in " ".join(
        w.text() for w in panel4.findChildren(QLabel))
    assert panel4.corrected_text() == "আমি বাংলাদেস যাবো"
    print("PASS ignore once/all hide issues without changing text")

    # Thesaurus word-choice is optional info, accept replaces.
    panel5 = BnCheckPanel("ভালো বই", get_checker())
    panel5.show()
    app.processEvents()
    assert "সব ঠিক" in panel5.status.text(), panel5.status.text()
    syn = buttons(panel5, "উত্তম")
    assert syn, [b.text() for b in panel5.findChildren(QPushButton)]
    syn[0].click()
    app.processEvents()
    assert panel5.corrected_text() == "উত্তম বই", panel5.corrected_text()
    print("PASS thesaurus word-choice accept")

    # Apply emits exactly the corrected text.
    applied = []
    panel.apply_requested.connect(applied.append)
    panel.apply_btn.click()
    app.processEvents()
    assert applied == [panel.corrected_text()], applied
    print("PASS apply emits corrected text:", applied[0])
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
