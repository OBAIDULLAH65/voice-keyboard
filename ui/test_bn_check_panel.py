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
    text = "আমি বাংলাদেস যাবো বলুনক্স recieve"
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
    assert learned and "বলুনক্স" in learned[0], learned
    assert "বলুনক্স" in panel.corrected_text()  # word itself kept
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

    # ---- Writing tools wired into the panel (accept-only) ----
    import tempfile
    tools_dir = tempfile.mkdtemp(prefix="bolun-tools-")
    essay_text = ("ভূমিকা: এই রচনায় শিক্ষা নিয়ে আলোচনা করা হবে। "
                  "শিক্ষা মানুষের জীবনে খুব দরকার।\n\n"
                  "প্রথমত, শিক্ষা জ্ঞান দেয়। তবে শুধু বই পড়লেই "
                  "হয় না, চর্চাও লাগে। সুতরাং দুটোই দরকার।\n\n"
                  "উপসংহারে বলা যায়, শিক্ষাই এগিয়ে যাওয়ার পথ।")
    tools_text = "আমরা utilize করবো। " + essay_text
    tp = BnCheckPanel(tools_text, get_checker(), tools_dir=tools_dir)
    tp.show()
    app.processEvents()
    assert tp.corrected_text() == tools_text

    # Style Guide: add rule, warning shown, text unchanged until
    # the explicit accept click; undo restores.
    tp.style_btn.click()
    app.processEvents()
    sg = tp._tool_dialogs[-1]
    sg.avoid_edit.setText("utilize")
    sg.prefer_edit.setText("use")
    sg.add_btn.click()
    app.processEvents()
    assert "utilize" in sg.rules_label.text(), sg.rules_label.text()
    accept = [b for b in sg.findChildren(QPushButton)
              if "use বসাও" in b.text()]
    assert accept, [b.text() for b in sg.findChildren(QPushButton)]
    assert tp.corrected_text() == tools_text  # not yet accepted
    accept[0].click()
    app.processEvents()
    assert "আমরা use করবো।" in tp.corrected_text(), \
        tp.corrected_text()
    assert "utilize" not in tp.corrected_text()
    tp.undo_btn.click()
    app.processEvents()
    assert tp.corrected_text() == tools_text
    sg.close()
    print("PASS style guide rule + warning + accept-only replace")

    # Snippets: add, insert only on click.
    tp.snippets_btn.click()
    app.processEvents()
    sn = tp._tool_dialogs[-1]
    sn.shortcut_edit.setText("dhonnobad")
    sn.text_edit.setText("আপনাকে অনেক ধন্যবাদ।")
    sn.add_btn.click()
    app.processEvents()
    insert = [b for b in sn.findChildren(QPushButton)
              if "dhonnobad" in b.text()]
    assert insert, [b.text() for b in sn.findChildren(QPushButton)]
    assert tp.corrected_text() == tools_text  # not yet inserted
    insert[0].click()
    app.processEvents()
    assert tp.corrected_text().endswith("আপনাকে অনেক ধন্যবাদ।"), \
        tp.corrected_text()
    sn.close()
    print("PASS snippet add + insert on click")

    # Analytics: record this check, summary shows counts.
    tp.analytics_btn.click()
    app.processEvents()
    an = tp._tool_dialogs[-1]
    assert "পরীক্ষা: 0 বার" in an.summary_label.text(), \
        an.summary_label.text()
    an.record_btn.click()
    app.processEvents()
    assert "পরীক্ষা: 1 বার" in an.summary_label.text(), \
        an.summary_label.text()
    assert "প্রতি ১০০ শব্দে সমস্যা:" in an.summary_label.text()
    an.close()
    print("PASS analytics record + summary:",
          an.summary_label.text().splitlines()[0])

    # Citation: generate APA book, insert only on click.
    before_citation = tp.corrected_text()
    tp.citation_btn.click()
    app.processEvents()
    ct = tp._tool_dialogs[-1]
    ct.fields["author"].setText("Rabindranath Tagore")
    ct.fields["title"].setText("Gitanjali")
    ct.fields["year"].setText("1912")
    ct.fields["publisher"].setText("Macmillan")
    ct.generate_btn.click()
    app.processEvents()
    assert "Tagore, R. (1912). Gitanjali. Macmillan." in \
        ct.result_label.text(), ct.result_label.text()
    assert tp.corrected_text() == before_citation  # not inserted yet
    ct.insert_btn.click()
    app.processEvents()
    assert tp.corrected_text().endswith(
        "Tagore, R. (1912). Gitanjali. Macmillan."), \
        tp.corrected_text()
    ct.close()
    print("PASS citation generate + insert on click")

    # Essay: structure report shown, text untouched.
    before_essay = tp.corrected_text()
    tp.essay_btn.click()
    app.processEvents()
    es = tp._tool_dialogs[-1]
    report = es.report_label.text()
    assert "অনুচ্ছেদ:" in report and "শব্দ:" in report, report
    assert "ভূমিকার ইঙ্গিত: আছে" in report, report
    assert "উপসংহারের ইঙ্গিত: আছে" in report, report
    assert "প্রথমত" in report, report  # transition found
    assert tp.corrected_text() == before_essay
    es.close()
    print("PASS essay report shown, text untouched")

    # Persistence: JSON files written only inside the injected dir.
    from pathlib import Path as _P
    for name in ("style_guide.json", "snippets.json",
                 "analytics.json"):
        assert (_P(tools_dir) / name).is_file(), name
    print("PASS writing-tools JSON persisted in injected dir")
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
