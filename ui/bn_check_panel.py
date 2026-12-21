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

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "ভুল শব্দ লাল দাগে দেখাচ্ছে। ঠিক বানান বেছে নিলেই কেবল "
            "বদলাবে — নিজে থেকে কিছু বদলায় না।"))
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
    def _refresh(self) -> None:
        issues = self._checker.check(self._text)
        self.editor.setPlainText(self._text)
        # Red wavy underline on every issue span.
        fmt = QTextCharFormat()
        fmt.setUnderlineStyle(QTextCharFormat.UnderlineStyle.WaveUnderline)
        fmt.setUnderlineColor(QColor("#d93025"))
        fmt.setForeground(QColor("#b3261e"))
        doc = self.editor.document()
        for issue in issues:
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
            return
        self.status.setText(f"{len(issues)}টি সম্ভাব্য ভুল পাওয়া গেছে।")
        for issue in issues:
            self.issues_layout.addWidget(self._issue_row(issue))

    def _issue_row(self, issue) -> QWidget:
        box = QWidget(self)
        lay = QVBoxLayout(box)
        kind_bn = {"spelling": "বানান", "repeated": "একই শব্দ দুবার",
                   "punct-space": "যতিচিহ্নের আগে ফাঁক",
                   "punct-nospace": "যতিচিহ্নের পরে ফাঁক নেই",
                   "double-space": "দুইবার ফাঁক"}.get(
                       issue.kind, issue.kind)
        lay.addWidget(QLabel(
            f"❌ “{issue.word.strip()}” — {kind_bn}"))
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
        row.addStretch(1)
        lay.addLayout(row)
        return box

    def _accept(self, issue, choice: str) -> None:
        from features.bn_check import apply_fix
        self._text = apply_fix(self._text, issue, choice)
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
