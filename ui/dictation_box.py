"""Dictation Box (extra feature #10): floating editor for stubborn fields.

INTEGRATION (for the coordinator / main.py wiring — do NOT wire here):
  - Config fields (ui/config.py, coordinator-owned): none new. The box
    is opened on demand, not by a setting.
  - main.py hook point: when safe_type() reports "blocked-elevated"
    (admin window, UIPI) or typing into a remote-desktop window fails,
    open a DictationBox with the transcript instead of the ReviewDialog.
    Wire the signals:
      box.type_requested.connect(...)     -> normal type path
      box.transfer_requested.connect(...) -> vk_typing.paste_text(text)
          (clipboard + Ctrl+V — the path that works where keystroke
          injection fails: RDP, Citrix, admin/elevated windows)
      box.discard_requested.connect(...)  -> throw the text away
    The box itself never calls the typer — like ReviewDialog, it only
    emits signals; main.py does the typing/pasting.
  - Trigger (coordinator-owned): main.py decides when to show the box
    vs the review dialog; a tray-menu "Dictation Box" entry is the
    manual trigger.

Reuses ReviewDialog (ui/review.py): same editable text box, same
Type / Discard buttons and signals, plus a Transfer button that emits
transfer_requested(text) and closes the dialog. "Transfer" pastes via
the clipboard; "Type" types normally; "Discard" throws it away.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton

from .review import ReviewDialog


class DictationBox(ReviewDialog):
    """Review dialog + a Transfer (paste) button for stubborn fields.

    Signals: type_requested(str), transfer_requested(str),
    discard_requested(). Transfer is the clipboard path — use it when
    the field in front will not take typed text.
    """

    transfer_requested = Signal(str)

    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setWindowTitle("VoiceKeyboard — Dictation Box")

        row = QHBoxLayout()
        hint = QPushButton("Transfer", self)
        hint.setToolTip(
            "Paste via clipboard — for fields where typing fails "
            "(remote desktop, admin windows).")
        hint.setDefault(True)
        hint.clicked.connect(self._on_transfer)
        self.transfer_btn = hint
        row.addStretch(1)
        row.addWidget(self.transfer_btn)
        # Insert the Transfer row just above the Type/Discard row:
        # layout() is the QVBoxLayout built by ReviewDialog.
        self.layout().insertLayout(self.layout().count() - 1, row)

    # -- slots ----------------------------------------------------------
    def _on_transfer(self) -> None:
        self.transfer_requested.emit(self.text())
        self.accept()

    # -- blocking helper ------------------------------------------------
    @classmethod
    def review_blocking(cls, text: str, parent=None):
        """Modal dictation box.

        Returns ("type", text) | ("transfer", text) | ("discard", "").
        Transfer vs Type is told apart by which signal fired.
        """
        dlg = cls(text, parent)
        outcome: dict = {}

        def _on_type(t: str) -> None:
            outcome.update(kind="type", text=t)

        def _on_transfer(t: str) -> None:
            outcome.update(kind="transfer", text=t)

        def _on_discard() -> None:
            outcome.update(kind="discard", text="")

        dlg.type_requested.connect(_on_type)
        dlg.transfer_requested.connect(_on_transfer)
        dlg.discard_requested.connect(_on_discard)
        dlg.exec()
        kind = outcome.get("kind", "discard")
        return kind, outcome.get("text", "")
