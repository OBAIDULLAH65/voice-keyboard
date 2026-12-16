"""Bolun floating side widget (owner order 2026-12-16).

When Bolun is running it shrinks to this small always-on-top pill at
the side of the screen: a big ON/OFF toggle, a listening indicator
with live mic level, a settings button and an expand button (opens
the main window). ON starts dictation typing at the cursor, OFF
stops it.

CRITICAL: this window must NEVER steal keyboard focus from the app
the user is dictating into. It is created with
WindowDoesNotAcceptFocus + WA_ShowWithoutActivating, and its buttons
use NoFocus, so clicking ON/OFF leaves the cursor exactly where it
was in Word / Notepad / the browser. (The old flow opened a review
dialog that took focus, so typed text could not reach the target
app — one half of the "listening but no text" bug.)
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class FloatingWidget(QWidget):
    """Small draggable ON/OFF pill that never takes focus."""

    toggle_requested = Signal(bool)   # True = turn ON, False = OFF
    settings_requested = Signal()
    expand_requested = Signal()
    moved = Signal(int, int)          # x, y (for remembering position)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on = False
        self._drag_offset: QPoint | None = None

        self.setWindowTitle("Bolun")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedSize(168, 64)
        self.setStyleSheet(
            "FloatingWidget { background-color: #ffffff;"
            " border: 1px solid #dadce0; border-radius: 16px; }"
            "QLabel { color: #202124; background: transparent; }"
            "QPushButton { border: none; border-radius: 12px; }"
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(2)

        row = QHBoxLayout()
        row.setSpacing(6)

        self.toggle_btn = QPushButton("OFF")
        self.toggle_btn.setFixedSize(72, 36)
        self.toggle_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.toggle_btn.clicked.connect(self._on_toggle_clicked)
        row.addWidget(self.toggle_btn)

        self.settings_btn = QPushButton("⚙")
        self.settings_btn.setFixedSize(34, 36)
        self.settings_btn.setToolTip("Settings")
        self.settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.settings_btn.setStyleSheet(
            "QPushButton { background-color: #f1f3f4; color: #202124;"
            " font-size: 16px; }"
            "QPushButton:hover { background-color: #e8eaed; }")
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        row.addWidget(self.settings_btn)

        self.expand_btn = QPushButton("⤢")
        self.expand_btn.setFixedSize(34, 36)
        self.expand_btn.setToolTip("Open Bolun window")
        self.expand_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.expand_btn.setStyleSheet(
            "QPushButton { background-color: #f1f3f4; color: #202124;"
            " font-size: 15px; }"
            "QPushButton:hover { background-color: #e8eaed; }")
        self.expand_btn.clicked.connect(self.expand_requested.emit)
        row.addWidget(self.expand_btn)
        outer.addLayout(row)

        self.status_label = QLabel("Bolun — OFF")
        self.status_label.setStyleSheet("font-size: 11px; color: #3d475c;")
        outer.addWidget(self.status_label)

        self._paint_toggle()

    # -- public API -----------------------------------------------------
    @property
    def is_on(self) -> bool:
        return self._on

    def set_on(self, on: bool) -> None:
        self._on = bool(on)
        self._paint_toggle()
        self.status_label.setText(
            "● Listening — বলুন" if self._on else "Bolun — OFF")
        self.status_label.setStyleSheet(
            "font-size: 11px; color: %s;"
            % ("#137333" if self._on else "#3d475c"))

    def set_status_text(self, text: str) -> None:
        self.status_label.setText(text)

    def set_level(self, level: float) -> None:
        """Mic level shown as dots while ON (no focus, no repaint storm)."""
        if not self._on:
            return
        try:
            n = int(max(0.0, min(1.0, float(level))) * 5 + 0.5)
        except (TypeError, ValueError):
            return
        self.status_label.setText("● Listening " + "▮" * n + "▯" * (5 - n))

    def place_at_side(self, x: int | None = None, y: int | None = None) -> None:
        """Saved position, else right side, vertically centred."""
        if x is not None and y is not None and x >= 0 and y >= 0:
            self.move(int(x), int(y))
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 12,
                  geo.center().y() - self.height() // 2)

    # -- internals --------------------------------------------------------
    def _paint_toggle(self) -> None:
        self.toggle_btn.setText("ON" if self._on else "OFF")
        if self._on:
            self.toggle_btn.setStyleSheet(
                "QPushButton { background-color: #34a853; color: #ffffff;"
                " font-size: 16px; font-weight: bold; }"
                "QPushButton:hover { background-color: #2e8b47; }")
        else:
            self.toggle_btn.setStyleSheet(
                "QPushButton { background-color: #e8eaed; color: #202124;"
                " font-size: 16px; font-weight: bold; }"
                "QPushButton:hover { background-color: #dadce0; }")

    def _on_toggle_clicked(self) -> None:
        self.toggle_requested.emit(not self._on)

    def contextMenuEvent(self, event):  # noqa: N802
        """Right-click: snooze (hide 10 min, Aqua-style) or settings."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        hide = menu.addAction("Hide for 10 minutes")
        settings = menu.addAction("Settings")
        chosen = menu.exec(event.globalPos())
        if chosen is hide:
            self.hide()
            QTimer.singleShot(10 * 60 * 1000, self.show)
        elif chosen is settings:
            self.settings_requested.emit()

    # Drag anywhere on the pill (buttons still click normally).
    def mousePressEvent(self, event):  # noqa: N802 - Qt naming
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = (
                event.globalPosition().toPoint() - self.frameGeometry().topLeft())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._drag_offset is not None and (
                event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self._drag_offset is not None:
            self._drag_offset = None
            self.moved.emit(self.x(), self.y())
        super().mouseReleaseEvent(event)
