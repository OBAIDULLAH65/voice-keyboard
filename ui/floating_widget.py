"""Bolun floating bubble (owner design correction 2026-12-16).

Like a mobile screen-recorder bubble: very small, parked in one
corner/side, smart looking, draggable, hideable. A round mic bubble
shows ON/OFF by colour (green = listening, grey = off, red = error)
with a small timer underneath so the user can see it is working.
Tap = ON/OFF. Drag = move (position remembered). Long-press or
right-click = menu (Settings / Open Bolun / Hide 10 minutes).

CRITICAL: never steal keyboard focus from the dictation target app
(WindowDoesNotAcceptFocus + WA_ShowWithoutActivating).
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QMenu, QWidget

GREEN = QColor("#1e9e4a")
GREEN_DARK = QColor("#137333")
GREY = QColor("#5f6368")
GREY_LIGHT = QColor("#e8eaed")
RED = QColor("#d93025")
WHITE = QColor("#ffffff")
INK = QColor("#202124")


class FloatingWidget(QWidget):
    """Tiny draggable mic bubble that never takes focus."""

    toggle_requested = Signal(bool)
    settings_requested = Signal()
    expand_requested = Signal()
    moved = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._on = False
        self._error = False
        self._level = 0.0
        self._started_at: float | None = None
        self._press_pos: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self._long_pressed = False

        self.setWindowTitle("Bolun")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(64, 84)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Bolun — tap: ON/OFF, drag: move, right-click: menu")

        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self.update)
        self._long_press = QTimer(self)
        self._long_press.setSingleShot(True)
        self._long_press.setInterval(550)
        self._long_press.timeout.connect(self._on_long_press)

    # -- public API -----------------------------------------------------
    @property
    def is_on(self) -> bool:
        return self._on

    def set_on(self, on: bool) -> None:
        on = bool(on)
        if on and not self._on:
            self._started_at = time.monotonic()
            self._error = False
            self._tick.start()
        elif not on:
            self._started_at = None
            self._level = 0.0
            self._tick.stop()
        self._on = on
        self.update()

    def set_status_text(self, text: str) -> None:
        self._error = text.startswith("⚠")
        if self._error:
            self.setToolTip(text)
        self.update()

    def set_level(self, level: float) -> None:
        if not self._on:
            return
        try:
            self._level = max(0.0, min(1.0, float(level)))
        except (TypeError, ValueError):
            return
        self.update()

    def place_at_side(self, x: int | None = None, y: int | None = None) -> None:
        if x is not None and y is not None and x >= 0 and y >= 0:
            self.move(int(x), int(y))
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 14,
                  geo.center().y() - self.height() // 2)

    # -- painting ---------------------------------------------------------
    def _timer_text(self) -> str:
        if self._on and self._started_at is not None:
            s = int(time.monotonic() - self._started_at)
            return f"{s // 60:02d}:{s % 60:02d}"
        return "OFF"

    def paintEvent(self, event):  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, cy, r = 32.0, 30.0, 24.0

        # soft shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 45))
        p.drawEllipse(QRectF(cx - r, cy - r + 3, 2 * r, 2 * r))

        # mic-level ring while listening
        if self._on and self._level > 0.02:
            pen = QPen(QColor(30, 158, 74, 110), 3 + 5 * self._level)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = r + 3
            p.drawEllipse(QRectF(cx - rr, cy - rr, 2 * rr, 2 * rr))

        # bubble body
        body = RED if self._error else (GREEN if self._on else GREY)
        p.setPen(QPen(WHITE, 2))
        p.setBrush(body)
        p.drawEllipse(QRectF(cx - r, cy - r, 2 * r, 2 * r))

        # mic glyph (drawn, no emoji font dependence)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(WHITE)
        p.drawRoundedRect(QRectF(cx - 4.5, cy - 12, 9, 15), 4.5, 4.5)
        arc_pen = QPen(WHITE, 2.4)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(arc_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - 9, cy - 8, 18, 18), 180 * 16, 180 * 16)
        p.drawLine(QPoint(int(cx), int(cy + 10)), QPoint(int(cx), int(cy + 14)))
        p.drawLine(QPoint(int(cx - 6), int(cy + 14)), QPoint(int(cx + 6), int(cy + 14)))

        # status pill: timer while ON, OFF otherwise
        label = self._timer_text()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(WHITE if not self._on else GREEN_DARK)
        p.drawRoundedRect(QRectF(10, 60, 44, 18), 9, 9)
        p.setPen(WHITE if self._on else INK)
        font = QFont()
        font.setPixelSize(11)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(10, 60, 44, 18), Qt.AlignmentFlag.AlignCenter, label)
        p.end()

    # -- interaction: tap toggles, drag moves, long-press opens menu -----
    def _on_long_press(self) -> None:
        if self._press_pos is not None and not self._dragging:
            self._long_pressed = True
            self._show_menu(self.mapToGlobal(QPoint(32, 30)))

    def _show_menu(self, global_pos: QPoint) -> None:
        menu = QMenu(self)
        settings = menu.addAction("⚙  Settings")
        expand = menu.addAction("⤢  Open Bolun")
        hide = menu.addAction("Hide for 10 minutes")
        chosen = menu.exec(global_pos)
        if chosen is settings:
            self.settings_requested.emit()
        elif chosen is expand:
            self.expand_requested.emit()
        elif chosen is hide:
            self.hide()
            QTimer.singleShot(10 * 60 * 1000, self.show)

    def contextMenuEvent(self, event):  # noqa: N802
        self._show_menu(event.globalPos())

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._drag_offset = self._press_pos - self.frameGeometry().topLeft()
            self._dragging = False
            self._long_pressed = False
            self._long_press.start()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802
        if self._press_pos is not None and (
                event.buttons() & Qt.MouseButton.LeftButton):
            pos = event.globalPosition().toPoint()
            if (pos - self._press_pos).manhattanLength() > 6:
                self._dragging = True
                self._long_press.stop()
            if self._dragging and self._drag_offset is not None:
                self.move(pos - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):  # noqa: N802
        self._long_press.stop()
        if event.button() == Qt.MouseButton.LeftButton:
            if self._dragging:
                self.moved.emit(self.x(), self.y())
            elif not self._long_pressed:
                self.toggle_requested.emit(not self._on)
            self._press_pos = None
            self._drag_offset = None
            self._dragging = False
        super().mouseReleaseEvent(event)
