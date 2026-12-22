"""Bolun বানান পরীক্ষা panel — Bengali + English spell check.

Grammarly-style: the last dictated text is shown with wrong words
underlined in red; each issue lists suggestions; the text changes
ONLY when the user clicks a suggestion (accept-only, never
auto-fix). "এই বানান ঠিক আছে" adds the word to the personal
dictionary so it is not flagged again.

Signals:
  apply_requested(str)  -- corrected text; main.py replaces the
                           last typed segment with it (backspace +
                           retype at the cursor).
  learn_requested(str)  -- word to add to the personal dictionary.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)


class BnCheckPanel(QDialog):
    apply_requested = Signal(str)
    learn_requested = Signal(str)

    def __init__(self, text: str, checker, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Bolun — বানান পরীক্ষা (বাংলা + English)")
        self.setMinimumSize(460, 380)
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self._checker = checker
        self._text = text
        self._history: list[str] = []      # undo stack (accepted fixes)
        self._ignore_once: list[tuple] = []  # signatures, one use each
        self._ignore_all: set[tuple] = set()  # session-only signatures

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "ভুল শব্দ লাল দাগে, সতর্কতা হলুদে দেখাচ্ছে। ঠিকটা বেছে "
            "নিলেই কেবল বদলাবে — নিজে থেকে কিছু বদলায় না।"))
        self.stats_label = QLabel("", self)
        layout.addWidget(self.stats_label)
        self.tone_label = QLabel("", self)
        layout.addWidget(self.tone_label)
        self.editor = QPlainTextEdit(self)
        self.editor.setPlainText(text)
        self.editor.setReadOnly(True)
        layout.addWidget(self.editor)

        self.issues_box = QWidget(self)
        self.issues_layout = QVBoxLayout(self.issues_box)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.issues_box)
        layout.addWidget(scroll)

        row = QHBoxLayout()
        self.status = QLabel("", self)
        row.addWidget(self.status)
        row.addStretch(1)
        self.undo_btn = QPushButton("↩ আগেরটা ফেরাও (undo)", self)
        self.undo_btn.clicked.connect(self._undo)
        row.addWidget(self.undo_btn)
        close_btn = QPushButton("বন্ধ করো", self)
        close_btn.clicked.connect(self.reject)
        self.apply_btn = QPushButton("ঠিক করা লেখা প্রয়োগ করো", self)
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(self._on_apply)
        row.addWidget(close_btn)
        row.addWidget(self.apply_btn)
        layout.addLayout(row)
        self._refresh()

    # -- internals ------------------------------------------------------
    @staticmethod
    def _sig(issue) -> tuple:
        return (issue.kind, issue.word.strip().lower())

    def _visible_issues(self):
        once = list(self._ignore_once)
        out = []
        for issue in self._checker.check(self._text):
            sig = self._sig(issue)
            if sig in self._ignore_all:
                continue
            if sig in once:
                once.remove(sig)
                continue
            out.append(issue)
        return out

    def _refresh(self) -> None:
        issues = self._visible_issues()
        self.undo_btn.setEnabled(bool(self._history))
        try:
            st = self._checker.stats(self._text)
            self.stats_label.setText(
                f"শব্দ {st['words']} · বাক্য {st['sentences']} · "
                f"গড় বাক্য {st['avg_sentence_words']} শব্দ · "
                f"পড়ার সহজতা: {st['readability']}")
        except Exception:
            self.stats_label.setText("")
        try:
            from features.writing_tools import detect_tone
            tone = detect_tone(self._text)
            self.tone_label.setText(
                f"🎭 লেখার ভঙ্গি (tone): {tone.summary_bn()}")
        except Exception:
            self.tone_label.setText("")
        self.editor.setPlainText(self._text)
        # Wavy underline: red = error, amber = warning.
        doc = self.editor.document()
        for issue in issues:
            colour = "#e37400" if issue.severity == "warning" \
                else "#d93025"
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(
                QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(QColor(colour))
            fmt.setForeground(QColor(colour))
            cur = QTextCursor(doc)
            cur.setPosition(issue.start)
            cur.setPosition(issue.end, QTextCursor.MoveMode.KeepAnchor)
            cur.mergeCharFormat(fmt)
        # Rebuild the issue rows.
        while self.issues_layout.count():
            item = self.issues_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # Detach now, not just deleteLater: a stale row must
                # never stay clickable (or findable) after a refresh.
                widget.setParent(None)
                widget.deleteLater()
        if not issues:
            self.issues_layout.addWidget(QLabel(
                "✅ কোনো ভুল পাওয়া যায়নি (বাংলা + English)।"))
            self.status.setText("সব ঠিক আছে।")
        else:
            self.status.setText(
                f"{len(issues)}টি সম্ভাব্য ভুল পাওয়া গেছে।")
            for issue in issues:
                self.issues_layout.addWidget(self._issue_row(issue))
        # Optional word-choice (thesaurus) — info only, never errors.
        try:
            hits = self._checker.thesaurus_hits(self._text)
        except Exception:
            hits = []
        if hits:
            self.issues_layout.addWidget(QLabel(
                "💡 শব্দ বদল (ঐচ্ছিক, ভুল নয়):"))
            for hit in hits:
                self.issues_layout.addWidget(self._issue_row(hit))

    def _issue_row(self, issue) -> QWidget:
        box = QWidget(self)
        lay = QVBoxLayout(box)
        from features.bn_check import kind_label
        icon = {"warning": "⚠️", "info": "💡"}.get(
            issue.severity, "❌")
        shown = issue.word.strip()
        if len(shown) > 60:
            shown = shown[:57] + "…"
        lay.addWidget(QLabel(
            f"{icon} “{shown}” — {kind_label(issue.kind)}"))
        if issue.explanation:
            lay.addWidget(QLabel(issue.explanation))
        row = QHBoxLayout()
        for sug in issue.suggestions[:5]:
            btn = QPushButton(f"✓ {sug}", box)
            btn.clicked.connect(
                lambda _=False, i=issue, s=sug: self._accept(i, s))
            row.addWidget(btn)
        if issue.kind == "spelling":
            keep = QPushButton("এই বানান ঠিক আছে", box)
            keep.clicked.connect(
                lambda _=False, w=issue.word: self._learn(w))
            row.addWidget(keep)
        if issue.severity != "info":
            once = QPushButton("একবার এড়াও", box)
            once.clicked.connect(
                lambda _=False, i=issue: self._ignore(i, once=True))
            row.addWidget(once)
            always = QPushButton("সবসময় এড়াও", box)
            always.clicked.connect(
                lambda _=False, i=issue: self._ignore(i, once=False))
            row.addWidget(always)
        row.addStretch(1)
        lay.addLayout(row)
        return box

    def _accept(self, issue, choice: str) -> None:
        from features.bn_check import apply_fix
        self._history.append(self._text)
        self._text = apply_fix(self._text, issue, choice)
        self._refresh()

    def _undo(self) -> None:
        if self._history:
            self._text = self._history.pop()
            self._refresh()

    def _ignore(self, issue, once: bool) -> None:
        # Session-only: ignore-all does not persist (the persistent
        # path for spelling is "এই বানান ঠিক আছে" -> dictionary).
        if once:
            self._ignore_once.append(self._sig(issue))
        else:
            self._ignore_all.add(self._sig(issue))
        self._refresh()

    def _learn(self, word: str) -> None:
        from features.bn_check import _norm_bn
        self.learn_requested.emit(word)
        self._checker.bn.personal.add(_norm_bn(word).lower())
        self._checker.en.personal.add(word.lower())
        self._checker.bn._known_cache.clear()
        self._checker.en._known_cache.clear()
        self._refresh()

    def _on_apply(self) -> None:
        self.apply_requested.emit(self._text)
        self.accept()

    def corrected_text(self) -> str:
        return self._text
