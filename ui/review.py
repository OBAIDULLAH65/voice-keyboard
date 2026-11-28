"""Review-before-type dialog.

Shows the transcript in a small editable text box BEFORE anything is typed
at the cursor. Manual editing is a hard requirement: the user can fix the
text, then press Type (types the edited text) or Discard (throws it away).

Usage (from main.py):
    dlg = ReviewDialog(transcript, parent=None)
    dlg.type_requested.connect(on_type)       # str: edited text
    dlg.discard_requested.connect(on_discard)
    dlg.show()

Or the one-shot helper:
    result = ReviewDialog.review_blocking(transcript)  # ("type", text) | ("discard", "")
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)


class ReviewDialog(QDialog):
    """Editable transcript review. Emits type_requested / discard_requested."""

    type_requested = Signal(str)
    discard_requested = Signal()

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("VoiceKeyboard — Review before typing")
        self.setMinimumSize(420, 220)
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint
        )

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Check the text, edit if needed, then Type:"))

        self.editor = QPlainTextEdit(self)
        self.editor.setPlainText(text)
        self.editor.setPlaceholderText("Transcript appears here…")
        layout.addWidget(self.editor)

        row = QHBoxLayout()
        self.type_btn = QPushButton("Type", self)
        self.type_btn.setDefault(True)
        self.type_btn.clicked.connect(self._on_type)
        self.discard_btn = QPushButton("Discard", self)
        self.discard_btn.clicked.connect(self._on_discard)
        row.addStretch(1)
        row.addWidget(self.discard_btn)
        row.addWidget(self.type_btn)
        layout.addLayout(row)

    # -- API ------------------------------------------------------------
    def text(self) -> str:
        return self.editor.toPlainText()

    def set_text(self, text: str) -> None:
        self.editor.setPlainText(text)
        self.editor.moveCursor(QTextCursor.MoveOperation.End)

    # -- slots ----------------------------------------------------------
    def _on_type(self) -> None:
        self.type_requested.emit(self.text())
        self.accept()

    def _on_discard(self) -> None:
        self.discard_requested.emit()
        self.reject()

    # -- blocking helper ------------------------------------------------
    @classmethod
    def review_blocking(cls, text: str, parent=None):
        """Modal review. Returns ("type", edited_text) or ("discard", "")."""
        dlg = cls(text, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return "type", dlg.text()
        return "discard", ""
