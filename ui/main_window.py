"""Lingvox main window (build-8).

Why this exists (owner, 2026-11-29): a tray-only app with a hidden
icon is not a professional app - on launch the user saw nothing and
could not tell the app was running. This window opens on EVERY launch
and shows, in plain words: what the app is doing (Ready / Listening /
Typing / Error), a big Start/Stop button, whether the mic and the
models are OK, and the hotkey. Build-9 adds an update / repair note
row (hidden until the background check has something to say): a newer
release shows "নতুন ভার্সন আছে" with an Update button, a missing model
file shows which file with a Repair button — either button just launches
the installer; nothing ever downloads on launch. Closing the window only hides it to
the tray - it never quits the app (Quit is a button, like the tray
menu). While listening, a live mic-level bar and an elapsed timer run.

Design (owner's standing panel rules): fresh white background, dark
clear text (floor #3d475c), bold only for the title and the main
button. No window is ever shown on screen by the self-test.

Signals mirror the tray's so main.py connects the same slots:
  start_requested / stop_requested / settings_requested / quit_requested
  closed_to_tray - emitted when the window is closed (hidden, not quit)
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

STATUS_TEXT = {
    "idle": "Ready",
    "listening": "Listening…",
    "typing": "Typing…",
    "error": "Error",
}
STATUS_COLORS = {
    "idle": "#3d475c",
    "listening": "#137333",
    "typing": "#1a73e8",
    "error": "#d93025",
}


class MainWindow(QWidget):
    """The visible face of Lingvox."""

    start_requested = Signal()
    stop_requested = Signal()
    settings_requested = Signal()
    quit_requested = Signal()
    update_requested = Signal()
    closed_to_tray = Signal()

    def __init__(self, config, parent=None):
        super().__init__(parent)
        self._config = config
        self._dictating = False
        self._status = "idle"
        self._listen_started: float | None = None

        self.setWindowTitle("Lingvox — Voice Typing & Grammar Checker")
        self.setMinimumSize(360, 400)
        self.setStyleSheet(
            "MainWindow { background-color: #ffffff; }"
            "QLabel { color: #202124; }"
            "QPushButton { border-radius: 8px; padding: 10px 16px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)

        title = QLabel("Lingvox — Voice Typing & Grammar Checker")
        title.setStyleSheet(
            "font-size: 24px; font-weight: bold; color: #202124;")
        layout.addWidget(title)

        self.status_label = QLabel("Ready")
        self.status_label.setStyleSheet(
            "font-size: 16px; color: #3d475c;")
        layout.addWidget(self.status_label)

        # Live level + elapsed time: only while listening.
        self._level_row = QWidget()
        level_layout = QHBoxLayout(self._level_row)
        level_layout.setContentsMargins(0, 0, 0, 0)
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.setTextVisible(False)
        self.level_bar.setMinimumHeight(10)
        self.level_bar.setStyleSheet(
            "QProgressBar { border: 1px solid #dadce0; border-radius: 5px;"
            " background-color: #f1f3f4; }"
            "QProgressBar::chunk { background-color: #34a853;"
            " border-radius: 4px; }")
        self.elapsed_label = QLabel("00:00")
        self.elapsed_label.setStyleSheet(
            "font-size: 14px; color: #3d475c;")
        level_layout.addWidget(self.level_bar, stretch=1)
        level_layout.addWidget(self.elapsed_label)
        layout.addWidget(self._level_row)
        self._level_row.hide()

        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

        self.action_button = QPushButton("Start dictation")
        self.action_button.setMinimumHeight(56)
        self.action_button.setStyleSheet(
            "QPushButton { background-color: #34a853; color: #ffffff;"
            " font-size: 17px; font-weight: bold; border: none; }"
            "QPushButton:hover { background-color: #2e8b47; }")
        self.action_button.clicked.connect(self._on_action_clicked)
        layout.addWidget(self.action_button)

        self.mic_label = QLabel("Microphone: checking…")
        self.mic_label.setStyleSheet("font-size: 14px; color: #3d475c;")
        layout.addWidget(self.mic_label)

        self.models_label = QLabel("Models: checking…")
        self.models_label.setStyleSheet("font-size: 14px; color: #3d475c;")
        layout.addWidget(self.models_label)

        # Build-9 update / repair note: hidden until the background
        # check has something to say. Nothing downloads on launch —
        # the note only appears when a newer release exists (Update
        # button) or a model file is missing (Repair button); either
        # button just launches the installer, which the user asked
        # for by clicking it.
        self._update_row = QWidget()
        update_layout = QHBoxLayout(self._update_row)
        update_layout.setContentsMargins(0, 0, 0, 0)
        self.update_label = QLabel("")
        self.update_label.setWordWrap(True)
        self.update_label.setStyleSheet("font-size: 14px; color: #3d475c;")
        self.update_button = QPushButton("Update")
        self.update_button.setStyleSheet(
            "QPushButton { background-color: #f1f3f4; color: #202124;"
            " font-size: 14px; border: 1px solid #dadce0; }"
            "QPushButton:hover { background-color: #e8eaed; }")
        self.update_button.clicked.connect(self.update_requested.emit)
        update_layout.addWidget(self.update_label, stretch=1)
        update_layout.addWidget(self.update_button)
        layout.addWidget(self._update_row)
        self._update_row.hide()

        hotkey = getattr(config, "hotkey", "Ctrl+Alt+V") or "Ctrl+Alt+V"
        hint = QLabel(f"Hotkey: {hotkey}  —  or use the button above")
        hint.setStyleSheet("font-size: 12px; color: #5f6368;")
        layout.addWidget(hint)

        layout.addStretch(1)

        bottom = QHBoxLayout()
        settings_btn = QPushButton("Settings")
        settings_btn.setStyleSheet(
            "QPushButton { background-color: #f1f3f4; color: #202124;"
            " font-size: 14px; border: 1px solid #dadce0; }"
            "QPushButton:hover { background-color: #e8eaed; }")
        settings_btn.clicked.connect(self.settings_requested.emit)
        quit_btn = QPushButton("Quit")
        quit_btn.setStyleSheet(
            "QPushButton { background-color: #f1f3f4; color: #202124;"
            " font-size: 14px; border: 1px solid #dadce0; }"
            "QPushButton:hover { background-color: #fce8e6; }")
        quit_btn.clicked.connect(self.quit_requested.emit)
        bottom.addWidget(settings_btn, stretch=1)
        bottom.addWidget(quit_btn, stretch=1)
        layout.addLayout(bottom)

    # -- public API (called from main.py / tray signals) ---------------

    @property
    def status(self) -> str:
        """Current status: idle | listening | typing | error."""
        return self._status

    @property
    def dictating(self) -> bool:
        """True while a dictation session is running."""
        return self._dictating

    def set_status(self, status: str, error_message: str = "") -> None:
        """Update the status line (and the level row / timer)."""
        if status not in STATUS_TEXT:
            raise ValueError(f"unknown status {status!r}")
        self._status = status
        text = STATUS_TEXT[status]
        if status == "error" and error_message:
            text = f"Error: {error_message}"
        self.status_label.setText(text)
        self.status_label.setStyleSheet(
            f"font-size: 16px; color: {STATUS_COLORS[status]};")
        if status == "listening":
            self._listen_started = time.monotonic()
            self._tick_elapsed()
            self._level_row.show()
            self._elapsed_timer.start()
        else:
            self._level_row.hide()
            self._elapsed_timer.stop()
            self.level_bar.setValue(0)
            self._listen_started = None

    def set_dictating(self, dictating: bool) -> None:
        """Sync the big button with the real dictation state."""
        self._dictating = dictating
        if dictating:
            self.action_button.setText("Stop dictation")
            self.action_button.setStyleSheet(
                "QPushButton { background-color: #ea4335; color: #ffffff;"
                " font-size: 17px; font-weight: bold; border: none; }"
                "QPushButton:hover { background-color: #d33426; }")
        else:
            self.action_button.setText("Start dictation")
            self.action_button.setStyleSheet(
                "QPushButton { background-color: #34a853; color: #ffffff;"
                " font-size: 17px; font-weight: bold; border: none; }"
                "QPushButton:hover { background-color: #2e8b47; }")

    def set_mic_status(self, ok: bool, text: str) -> None:
        """Mic line: green check when found, red warning when not."""
        mark = "✓" if ok else "✗"
        color = "#137333" if ok else "#d93025"
        self.mic_label.setText(f"{mark} Microphone: {text}")
        self.mic_label.setStyleSheet(f"font-size: 14px; color: {color};")

    def set_models_status(self, ok: bool, text: str) -> None:
        """Models line: green check when ready, red warning when not."""
        mark = "✓" if ok else "✗"
        color = "#137333" if ok else "#d93025"
        self.models_label.setText(f"{mark} Models: {text}")
        self.models_label.setStyleSheet(f"font-size: 14px; color: {color};")

    def show_update_available(self, tag: str) -> None:
        """Build-9: a newer release exists — note + Update button.

        Plain words, no download: the installer runs only if the
        user clicks Update.
        """
        self.update_label.setText(
            f"নতুন ভার্সন ({tag}) নিজে থেকে বসছে — একটু পর "
            "Lingvox আবার খুলবে, কিছু করতে হবে না")
        self.update_label.setStyleSheet(
            "font-size: 14px; color: #137333;")
        self.update_button.setText("Update")
        self.update_button.show()
        self._update_row.show()

    def show_models_broken(self, reason: str) -> None:
        """Build-9: a model file is missing — name it, offer Repair.

        Nothing downloads by itself: Repair just launches the
        installer, which re-downloads only the broken asset.
        """
        self.update_label.setText(
            f"✗ মডেল অসম্পূর্ণ: {reason} — Repair চাপলে ঠিক হবে")
        self.update_label.setStyleSheet(
            "font-size: 14px; color: #d93025;")
        self.update_button.setText("Repair")
        self.update_button.show()
        self._update_row.show()

    def clear_update_note(self) -> None:
        """Hide the update / repair note row."""
        self._update_row.hide()

    def set_level(self, level: float) -> None:
        """Mic level 0.0-1.0 -> the level bar (clamped)."""
        try:
            value = int(max(0.0, min(1.0, float(level))) * 100)
        except (TypeError, ValueError):
            return
        self.level_bar.setValue(value)

    # -- internals ------------------------------------------------------

    def _on_action_clicked(self) -> None:
        if self._dictating:
            self.stop_requested.emit()
        else:
            self.start_requested.emit()

    def _tick_elapsed(self) -> None:
        if self._listen_started is None:
            return
        total = int(time.monotonic() - self._listen_started)
        self.elapsed_label.setText(f"{total // 60:02d}:{total % 60:02d}")

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Closing the window only hides it to the tray - never quits."""
        event.ignore()
        self.hide()
        self.closed_to_tray.emit()
