"""In-place Grammarly-style underline + card (Qt overlay widgets).

One small transparent, always-on-top, non-activating window per
wrong word, sized exactly to the word's screen rect (from UIA, see
features/uia_focus.py), drawing only a wavy underline at its bottom
edge. The rest of the screen stays fully clickable/typeable — the
marks never steal focus (WA_ShowWithoutActivating) and never cover
text. Clicking a mark opens a card beside the word with the
Bengali explanation and suggestion buttons; text changes ONLY when
the user clicks a suggestion (accept-only, never auto-fix).

Marks hide on: foreground-window change, rect drift (scroll/move),
accept, dismiss, or a safety timeout. When UIA geometry is
unavailable the caller uses the existing panel instead — this
overlay never guesses a position.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from features.inplace import Mark, OverlayState, Rect, card_position


class UnderlineMark(QWidget):
    """Transparent click target drawing one wavy underline."""

    clicked = Signal(object)  # Mark

    def __init__(self, mark: Mark, rect: Rect):
        super().__init__(None)
        self._mark = mark
        self._colour = QColor(mark.colour)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Pad a few px below the word so the wave + click area sit
        # under the text, not over it.
        self.setGeometry(int(rect.x), int(rect.y),
                         max(8, int(rect.width)),
                         max(10, int(rect.height) + 4))
        self.setToolTip(
            f"“{mark.issue.word.strip()}” — ক্লিক করে ঠিক করুন")

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        pen = QPen(self._colour, 3)
        painter.setPen(pen)
        w, h = self.width(), self.height()
        y = h - 4
        step = 6
        x = 0
        up = True
        while x < w:
            nxt = min(w, x + step)
            painter.drawLine(x, y + (2 if up else -1),
                             nxt, y + (-1 if up else 2))
            x = nxt
            up = not up
        # Unmistakable marker dot at the word's right end: the owner
        # must see at a glance that this writing needs fixing.
        painter.setBrush(self._colour)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(w - 7, h - 9, 7, 7)
        painter.end()

    def mousePressEvent(self, _event) -> None:
        self.clicked.emit(self._mark)


class SuggestionCard(QDialog):
    """Card beside the word: explanation + accept-only suggestions."""

    accept_requested = Signal(object, str)   # issue, suggestion
    learn_requested = Signal(str)            # word is correct, teach it
    dismissed = Signal()

    def __init__(self, mark: Mark):
        super().__init__(None)
        issue = mark.issue
        self._issue = issue
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setStyleSheet(
            "QDialog{background:#ffffff;border:1px solid #d0d0d0;"
            "border-radius:10px} QLabel{color:#202124}")
        from features.bn_check import kind_label
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"“{issue.word.strip()}” — {kind_label(issue.kind)}"))
        if issue.explanation:
            layout.addWidget(QLabel(issue.explanation))
        row = QHBoxLayout()
        for sug in issue.suggestions[:5]:
            btn = QPushButton(f"✓ {sug}", self)
            btn.clicked.connect(
                lambda _=False, s=sug: self._accept(s))
            row.addWidget(btn)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        if issue.kind == "spelling":
            keep = QPushButton("এই বানান ঠিক আছে", self)
            keep.clicked.connect(self._learn)
            row2.addWidget(keep)
        dismiss = QPushButton("বাদ দাও", self)
        dismiss.clicked.connect(self._dismiss)
        row2.addWidget(dismiss)
        row2.addStretch(1)
        layout.addLayout(row2)
        self.adjustSize()
        self._place(mark.anchor)

    def _place(self, anchor: Rect) -> None:
        screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        screen_rect = Rect(geo.x(), geo.y(), geo.width(), geo.height()) \
            if geo else Rect(0, 0, 1920, 1080)
        x, y = card_position(anchor, self.width(), self.height(),
                             screen_rect)
        self.move(int(x), int(y))

    def _accept(self, suggestion: str) -> None:
        self.accept_requested.emit(self._issue, suggestion)
        self.close()

    def _learn(self) -> None:
        self.learn_requested.emit(self._issue.word)
        self.close()

    def _dismiss(self) -> None:
        self.dismissed.emit()
        self.close()


class InplaceOverlay(QWidget):
    """Owns all marks + card; hides them when they would go stale."""

    accept_requested = Signal(object, str)   # issue, suggestion
    learn_requested = Signal(str)
    hidden = Signal()

    # Safety: marks never linger forever over someone's document.
    TIMEOUT_MS = 120_000
    POLL_MS = 400

    def __init__(self, parent=None):
        super().__init__(parent)
        self.hide()  # manager itself is never visible
        self._state = OverlayState()
        self._marks: list[UnderlineMark] = []
        self._card: SuggestionCard | None = None
        self._focused = None       # FocusedText snapshot for drift check
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._check_stale)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self.hide_marks)

    def show_marks(self, hwnd: int, segment: str,
                   marks: list[Mark], focused=None) -> bool:
        self.hide_marks()
        if not marks:
            return False
        self._focused = focused
        self._state.show(hwnd, segment, marks)
        for mark in marks:
            for rect in mark.rects:
                widget = UnderlineMark(mark, rect)
                widget.clicked.connect(self._open_card)
                widget.show()
                self._marks.append(widget)
        self._poll.start(self.POLL_MS)
        self._timeout.start(self.TIMEOUT_MS)
        return True

    def hide_marks(self) -> None:
        was_visible = self._state.visible
        self._state.hide()
        self._poll.stop()
        self._timeout.stop()
        for widget in self._marks:
            widget.close()
            widget.deleteLater()
        self._marks = []
        if self._card is not None:
            self._card.close()
            self._card = None
        self._focused = None
        if was_visible:
            self.hidden.emit()

    @property
    def marks_visible(self) -> bool:
        return self._state.visible

    def _open_card(self, mark: Mark) -> None:
        if self._card is not None:
            self._card.close()
        card = SuggestionCard(mark)
        card.accept_requested.connect(self._on_accept)
        card.learn_requested.connect(self._on_learn)
        card.dismissed.connect(self.hide_marks)
        card.show()
        self._card = card

    def _on_accept(self, issue, suggestion: str) -> None:
        # Hide first: the text is about to change under the marks.
        self.hide_marks()
        self.accept_requested.emit(issue, suggestion)

    def _on_learn(self, word: str) -> None:
        self.hide_marks()
        self.learn_requested.emit(word)

    def _check_stale(self) -> None:
        from features.uia_focus import foreground_hwnd
        hwnd = foreground_hwnd()
        anchors_now = None
        if self._focused is not None and self._state.visible:
            # Re-read the first mark's rect; drift = scroll/move.
            first = self._marks[0] if self._marks else None
            if first is not None:
                issue = first._mark.issue
                rects = self._focused.rects_for_range(
                    issue.start, issue.end)
                # Compare only the anchor we re-read.
                if not rects or rects[0].moved_by(
                        first._mark.anchor):
                    self.hide_marks()
                    return
                if self._state.should_hide(hwnd):
                    self.hide_marks()
                return
        if self._state.should_hide(hwnd):
            self.hide_marks()
