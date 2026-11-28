"""System-tray app for VoiceKeyboard.

Tray menu:
  - Start dictation / Stop dictation (toggles with state)
  - Font: SutonnyMJ / Unicode (toggle, check-marked)
  - Settings…
  - Quit

Status indicator: the tray icon is a coloured dot plus a tooltip —
  idle      grey    "VoiceKeyboard — Idle"
  listening green   "VoiceKeyboard — Listening…"
  typing    blue    "VoiceKeyboard — Typing…"
  error     red     "VoiceKeyboard — Error: <message>"

Emits Qt signals; main.py connects them to the engine/typer. This module
never imports the engine or typer itself.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

STATUS_COLORS = {
    "idle": "#9aa0a6",
    "listening": "#34a853",
    "typing": "#4285f4",
    "error": "#ea4335",
}
STATUS_LABELS = {
    "idle": "Idle",
    "listening": "Listening…",
    "typing": "Typing…",
    "error": "Error",
}


def _status_icon(status: str) -> QIcon:
    """Draw a simple coloured-dot tray icon for a status."""
    pix = QPixmap(64, 64)
    pix.fill(QColor("transparent"))
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QColor(STATUS_COLORS.get(status, "#9aa0a6")))
    painter.setPen(QColor("white"))
    painter.drawEllipse(6, 6, 52, 52)
    painter.end()
    return QIcon(pix)


class TrayApp(QObject):
    """Owns the QSystemTrayIcon and its menu. Signals drive main.py."""

    start_requested = Signal()
    stop_requested = Signal()
    notes_requested = Signal()       # Wave 4 #9: record meeting notes
    notes_stop_requested = Signal()  # M1: stop the live notes recording
    font_toggled = Signal(str)          # new font_mode: "sutonnymj" | "unicode"
    settings_requested = Signal()
    quit_requested = Signal()
    # Build-8: the main window mirrors the tray, so status/dictating
    # changes are signals too - main.py connects them to the window and
    # every existing tray.set_status / set_dictating call stays valid.
    status_changed = Signal(str, str)   # status, error_message
    dictating_changed = Signal(bool)

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        self._status = "idle"
        self._error_message = ""
        self._dictating = False

        self.tray = QSystemTrayIcon(self)
        self.tray.setIcon(_status_icon("idle"))
        self.tray.setToolTip("VoiceKeyboard — Idle")
        self.tray.activated.connect(self._on_activated)

        self.menu = QMenu()

        self.toggle_action = QAction("Start dictation", self.menu)
        self.toggle_action.triggered.connect(self._on_toggle_dictation)
        self.menu.addAction(self.toggle_action)

        self.menu.addSeparator()

        self.font_action = QAction("Font: SutonnyMJ", self.menu)
        self.font_action.setCheckable(True)
        self.font_action.setChecked(config.font_mode == "sutonnymj")
        self.font_action.triggered.connect(self._on_font_toggle)
        self.menu.addAction(self.font_action)

        self.menu.addSeparator()

        notes_action = QAction("Record meeting notes…", self.menu)
        notes_action.triggered.connect(self.notes_requested.emit)
        self.menu.addAction(notes_action)

        # M1: enabled only while a notes recording is running; closes
        # the live mic source so MeetingNotes can finish and save.
        self.notes_stop_action = QAction("Stop meeting notes", self.menu)
        self.notes_stop_action.setEnabled(False)
        self.notes_stop_action.triggered.connect(
            self.notes_stop_requested.emit)
        self.menu.addAction(self.notes_stop_action)

        self.menu.addSeparator()

        settings_action = QAction("Settings…", self.menu)
        settings_action.triggered.connect(self.settings_requested.emit)
        self.menu.addAction(settings_action)

        quit_action = QAction("Quit", self.menu)
        quit_action.triggered.connect(self.quit_requested.emit)
        self.menu.addAction(quit_action)

        self.tray.setContextMenu(self.menu)
        self._refresh_font_action()

    # -- public API -----------------------------------------------------
    def show(self) -> None:
        self.tray.show()

    def hide(self) -> None:
        self.tray.hide()

    def is_visible(self) -> bool:
        return self.tray.isVisible()

    @property
    def status(self) -> str:
        return self._status

    def set_status(self, status: str, error_message: str = "") -> None:
        """Update the status indicator (idle/listening/typing/error)."""
        if status not in STATUS_LABELS:
            raise ValueError(f"unknown status {status!r}")
        self._status = status
        self._error_message = error_message
        self.tray.setIcon(_status_icon(status))
        label = STATUS_LABELS[status]
        tip = f"VoiceKeyboard — {label}"
        if status == "error" and error_message:
            tip += f": {error_message}"
        self.tray.setToolTip(tip)
        self.status_changed.emit(status, error_message)

    def set_dictating(self, dictating: bool) -> None:
        """Sync the Start/Stop menu label with the real dictation state."""
        self._dictating = dictating
        self.toggle_action.setText("Stop dictation" if dictating else "Start dictation")
        self.dictating_changed.emit(dictating)

    def set_notes_recording(self, recording: bool) -> None:
        """Enable/disable the "Stop meeting notes" action (M1)."""
        self.notes_stop_action.setEnabled(recording)

    def show_warning(self, title: str, message: str) -> None:
        """Show one non-blocking tray balloon. No-op where balloons are unsupported."""
        self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Warning)

    def show_info(self, title: str, message: str) -> None:
        """Show one non-blocking info balloon (build-8 launch notice)."""
        self.tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information)

    # -- slots ----------------------------------------------------------
    def _on_toggle_dictation(self) -> None:
        if self._dictating:
            self.stop_requested.emit()
        else:
            self.start_requested.emit()

    def _on_activated(self, reason) -> None:
        # Single click on the tray icon toggles dictation too.
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._on_toggle_dictation()

    def _on_font_toggle(self) -> None:
        new_mode = "unicode" if self._config.font_mode == "sutonnymj" else "sutonnymj"
        self._config.set("font_mode", new_mode)
        self._config.save()
        self._refresh_font_action()
        self.font_toggled.emit(new_mode)

    def _refresh_font_action(self) -> None:
        mode = self._config.font_mode
        label = "SutonnyMJ" if mode == "sutonnymj" else "Unicode"
        self.font_action.setText(f"Font: {label}")
        self.font_action.setChecked(mode == "sutonnymj")


def ensure_tray_available() -> bool:
    """True when the platform reports a system tray (headless: False)."""
    return QSystemTrayIcon.isSystemTrayAvailable()
