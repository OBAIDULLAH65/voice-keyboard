"""Talkvia floating bubble (owner design correction 2026-12-16).

Like a mobile screen-recorder bubble: very small, parked in one
corner/side, smart looking, draggable, hideable. A round mic bubble
shows ON/OFF by colour (blue = listening, grey = off, red = error)
with a small timer underneath so the user can see it is working.
Tap = ON/OFF. Drag = move (position remembered). Long-press or
right-click = menu (Settings / Open Talkvia / Hide 10 minutes).

CRITICAL: never steal keyboard focus from the dictation target app
(WindowDoesNotAcceptFocus + WA_ShowWithoutActivating).
"""

from __future__ import annotations

import math
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ui.theme import (ACCENT_BG, BORDER, ERROR, MUTED, PRIMARY,
                      PRIMARY_DARK, TEXT)

# Design 2 Clean Blue: listening bubble is blue (was green).
GREEN = QColor(PRIMARY)
GREEN_DARK = QColor(PRIMARY_DARK)
GREY = QColor(MUTED)
GREY_LIGHT = QColor(BORDER)
RED = QColor(ERROR)
WHITE = QColor("#ffffff")
INK = QColor(TEXT)


class FloatingWidget(QWidget):
    """Tiny draggable mic bubble that never takes focus."""

    toggle_requested = Signal(bool)
    settings_requested = Signal()
    expand_requested = Signal()
    language_requested = Signal(str)
    font_requested = Signal(str)
    quit_requested = Signal()
    bn_check_requested = Signal()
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
        self._hold_talk = False
        self._options = None
        self._language = 'auto'
        self._font_mode = 'unicode'
        self._live_text = ''

        self.setWindowTitle("Talkvia")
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
        self.setToolTip("Talkvia — tap: ON/OFF, hold: talk, double-tap/right-click: options, drag: move")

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

    def set_live_text(self, text: str) -> None:
        # Owner 17:31: recognised words visible immediately.
        self._live_text = (text or '').strip()[-42:]
        if self._live_text:
            self.setFixedSize(120, 112)  # grow only to show live words
        self.setToolTip(self._live_text or 'Talkvia')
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
        cx, cy, r = self.width()/2, 30.0, 24.0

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

        if self._on:
            # subtle waveform bars + gentle pulse while listening
            phase = time.monotonic() * 6
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(WHITE)
            for i in range(5):
                h = 6 + 14 * max(0.15, self._level) * abs(math.sin(phase + i * 0.9))
                p.drawRoundedRect(QRectF(cx - 14 + i * 6.5, cy - h / 2, 3.6, h), 1.8, 1.8)
            label = self._timer_text()
            p.setBrush(GREEN_DARK)
            p.drawRoundedRect(QRectF(cx-22, 60, 44, 18), 9, 9)
            p.setPen(WHITE)
            font = QFont(); font.setPixelSize(11); font.setBold(True); p.setFont(font)
            p.drawText(QRectF(cx-22, 60, 44, 18), Qt.AlignmentFlag.AlignCenter, label)
            if self._live_text:
                p.setBrush(WHITE)
                p.drawRoundedRect(QRectF(4, 82, self.width()-8, 26), 8, 8)
                p.setPen(INK)
                f2 = QFont(); f2.setPixelSize(12); p.setFont(f2)
                p.drawText(QRectF(8, 82, self.width()-16, 26),
                           Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                           self._live_text)
            p.end()
            return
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
        p.drawRoundedRect(QRectF(cx-22, 60, 44, 18), 9, 9)
        p.setPen(WHITE if self._on else INK)
        font = QFont()
        font.setPixelSize(11)
        font.setBold(True)
        p.setFont(font)
        p.drawText(QRectF(cx-22, 60, 44, 18), Qt.AlignmentFlag.AlignCenter, label)
        p.end()

    # -- interaction: tap toggles, drag moves, long-press opens menu -----
    def _on_long_press(self) -> None:
        # Hold-to-talk: press-and-hold starts, release stops (Wispr-style).
        if self._press_pos is not None and not self._dragging and not self._on:
            self._hold_talk = True
            self.toggle_requested.emit(True)

    def set_language(self, lang: str) -> None:
        self._language = lang

    def set_font_mode(self, mode: str) -> None:
        self._font_mode = mode

    def _choose_font(self, mode: str) -> None:
        self._font_mode = mode
        self.font_requested.emit(mode)

    def _show_menu(self, global_pos: QPoint) -> None:
        """Options live in the bubble: small panel grows from it."""
        if self._options is not None and self._options.isVisible():
            self._options.hide()
            return
        panel = QWidget(None)
        panel.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus)
        panel.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        panel.setStyleSheet(
            f"QWidget {{ background: #ffffff; border: 1px solid {BORDER};"
            " border-radius: 14px; }"
            f"QPushButton {{ background: {ACCENT_BG}; color: {TEXT}; border: none;"
            " border-radius: 9px; padding: 7px 12px; font-size: 13px;"
            " text-align: left; }"
            f"QPushButton:hover {{ background: {BORDER}; }}")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(5)
        lang_names = {"auto": "Language: Auto", "bn": "ভাষা: বাংলা",
                      "en": "Language: English"}
        fonts = [("auto", "Auto (cursor-এর font অনুযায়ী)"),
                 ("unicode", "Unicode"), ("nikosh", "Nikosh"),
                 ("solaimanlipi", "SolaimanLipi"),
                 ("noto_sans_bengali", "Noto Sans Bengali"),
                 ("sonar_bangla", "Sonar Bangla"),
                 ("sutonnymj", "SutonnyMJ (Bijoy)"),
                 ("calibri", "Calibri (English default)"),
                 ("arial", "Arial"), ("times_new_roman", "Times New Roman"),
                 ("cambria", "Cambria"), ("georgia", "Georgia")]
        items = [(lang_names.get(self._language, "Language: Auto"),
                  self._cycle_language)]
        for mode, label in fonts:
            mark = "✓ " if self._font_mode == mode else "   "
            items.append((f"{mark}Font: {label}",
                          lambda m=mode: self._choose_font(m)))
        items += [
            ("✓  বানান পরীক্ষা (বাংলা+English)",
             self.bn_check_requested.emit),
            ("⚙  Settings", self.settings_requested.emit),
            ("⤢  Open Talkvia", self.expand_requested.emit),
            ("🙈  Hide bubble (10 min)", self._snooze),
            ("Quit Talkvia", self.quit_requested.emit),
        ]
        for label, fn in items:
            btn = QPushButton(label)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _=False, f=fn: (panel.hide(), f()))
            lay.addWidget(btn)
        panel.adjustSize()
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        # Attached to the bubble circle itself (not the grown widget
        # box): panel edge 6px from the circle, on the side with space.
        cx = self.x() + self.width() // 2
        cy = self.y() + 30
        x = cx - 30 - panel.width()
        if geo is not None and x < geo.left() + 4:
            x = cx + 30
        y = cy - panel.height() // 2
        if geo is not None:
            y = max(geo.top() + 4, min(y, geo.bottom() - panel.height() - 4))
            x = max(geo.left() + 4, min(x, geo.right() - panel.width() - 4))
        panel.move(x, y)
        panel.show()
        self._options = panel
        # Click outside panel+bubble closes it (poll, no focus steal).
        self._outside_timer = QTimer(self)
        self._outside_timer.setInterval(120)
        def _check_outside():
            if not panel.isVisible():
                self._outside_timer.stop(); return
            try:
                import ctypes
                down = ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000
            except Exception:
                down = False
            if down:
                from PySide6.QtGui import QCursor
                pos = QCursor.pos()
                if not panel.frameGeometry().contains(pos) and \
                        not self.frameGeometry().contains(pos):
                    panel.hide(); self._outside_timer.stop()
        self._outside_timer.timeout.connect(_check_outside)
        QTimer.singleShot(350, self._outside_timer.start)

    def _cycle_language(self) -> None:
        order = ["auto", "bn", "en"]
        nxt = order[(order.index(self._language) + 1) % len(order)] \
            if self._language in order else "bn"
        self._language = nxt
        self.language_requested.emit(nxt)

    def _snooze(self) -> None:
        self.hide()
        QTimer.singleShot(10 * 60 * 1000, self.show)

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        self._show_menu(event.globalPosition().toPoint())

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
            if self._hold_talk:
                self._hold_talk = False
                self.toggle_requested.emit(False)
            elif self._dragging:
                screen = QGuiApplication.primaryScreen()
                geo = screen.availableGeometry() if screen else None
                if geo is not None and self.y() + self.height() >= geo.bottom() - 4:
                    self._snooze()  # drag to bottom edge = hide
                else:
                    self.moved.emit(self.x(), self.y())
            elif not self._long_pressed:
                self.toggle_requested.emit(not self._on)
            self._press_pos = None
            self._drag_offset = None
            self._dragging = False
        super().mouseReleaseEvent(event)
