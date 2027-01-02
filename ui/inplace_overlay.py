"""In-place Grammarly-style underline + card (Qt overlay widgets).

One small transparent, always-on-top, non-activating window per
wrong word, drawing only a wavy underline strip at the word's
bottom edge (the word itself stays clickable/typeable — only the
underline strip is Talkvia's). Clicking a mark opens a card beside
the word with the Bengali explanation and suggestion buttons; text
changes ONLY when the user clicks a suggestion (accept-only,
never auto-fix). Dismissing one mark leaves the others up.

Marks hide on: foreground-window change (Talkvia's own mark/card
windows excepted — clicking a mark must not hide its card), rect
drift of ANY mark (scroll/move/reflow), caret leaving the segment
end (typed more / clicked away — accept would otherwise
backspace from the wrong place), accept, or a safety timeout
(paused while the card is open). When UIA geometry is unavailable
or covers only some issues the caller uses the existing panel
instead — this overlay never guesses a position and never
silently drops an issue.

Coordinates: UIA rects are physical pixels, Qt geometry is
logical pixels; conversion happens here via
features.inplace.physical_to_logical_rect (display scaling).
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from features.inplace import (
    Mark, OverlayState, Rect, card_position, physical_to_logical_rect,
)

_NO_FOCUS_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.WindowStaysOnTopHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus)


class UnderlineMark(QWidget):
    """Transparent click target drawing one wavy underline strip.

    Only the strip under the word is Talkvia's window; the word
    itself remains clickable for normal editing/selection.
    ``rect`` is in Qt logical pixels.
    """

    clicked = Signal(object)  # Mark

    STRIP_H = 11

    def __init__(self, mark: Mark, rect: Rect):
        super().__init__(None)
        self._mark = mark
        self._colour = QColor(mark.colour)
        self.setWindowFlags(_NO_FOCUS_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        # Fixed size: Windows otherwise clamps tiny top-level
        # windows to a minimum track height, fattening the strip
        # back over the word.
        self.setFixedSize(max(8, int(rect.width)), self.STRIP_H)
        self.move(int(rect.x), int(rect.bottom) - 7)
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
    """Card beside the word: explanation + accept-only suggestions.

    ``anchor`` is the word rect in Qt logical pixels. The card
    never takes keyboard focus from the document (buttons still
    receive mouse clicks), wraps long Bengali explanations, and
    stays on the monitor the word is on.
    """

    accept_requested = Signal(object, str)   # issue, suggestion
    learn_requested = Signal(str)            # word is correct, teach it
    dismissed = Signal(object)               # issue dismissed
    closed = Signal()

    MAX_W = 380

    def __init__(self, mark: Mark, anchor: Rect | None = None):
        super().__init__(None)
        issue = mark.issue
        self._issue = issue
        self.setWindowFlags(_NO_FOCUS_FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMaximumWidth(self.MAX_W)
        from ui.theme import correction_card_qss
        self.setStyleSheet(correction_card_qss())
        from features.bn_check import kind_label
        layout = QVBoxLayout(self)
        title = QLabel(f"“{issue.word.strip()}” — {kind_label(issue.kind)}")
        title.setWordWrap(True)
        layout.addWidget(title)
        if issue.explanation:
            expl = QLabel(issue.explanation)
            expl.setWordWrap(True)
            layout.addWidget(expl)
        for sug in issue.suggestions[:5]:
            if len(sug) > 28:
                # QPushButton text does not wrap; a long phrase
                # suggestion would force the card off-screen.
                # A wrapping link label shows the full text the
                # user is about to accept.
                import html
                link = QLabel(
                    f'<a href="accept">✓ {html.escape(sug)}</a>', self)
                link.setWordWrap(True)
                from ui.theme import BORDER, PRIMARY
                link.setStyleSheet(
                    f"border:1px solid {BORDER};border-radius:6px;"
                    f"padding:6px;color:{PRIMARY};font-weight:bold;"
                    "background:#ffffff")
                link.linkActivated.connect(
                    lambda _href, s=sug: self._accept(s))
                layout.addWidget(link)
                continue
            btn = QPushButton(f"✓ {sug}", self)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            from ui.theme import suggestion_button_qss
            btn.setStyleSheet(suggestion_button_qss())
            btn.clicked.connect(
                lambda _=False, s=sug: self._accept(s))
            layout.addWidget(btn)
        row2 = QHBoxLayout()
        if issue.kind == "spelling":
            keep = QPushButton("এই বানান ঠিক আছে", self)
            keep.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            keep.clicked.connect(self._learn)
            row2.addWidget(keep)
        dismiss = QPushButton("বাদ দাও", self)
        dismiss.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        dismiss.clicked.connect(self._dismiss)
        row2.addWidget(dismiss)
        row2.addStretch(1)
        layout.addLayout(row2)
        self.adjustSize()
        if self.width() > self.MAX_W:
            self.resize(self.MAX_W, self.height())
        self._place(anchor if anchor is not None else mark.anchor)

    def _place(self, anchor: Rect) -> None:
        # The monitor the word is actually on, not always primary.
        screen = QGuiApplication.screenAt(
            QPoint(int(anchor.x), int(anchor.y)))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        geo = screen.availableGeometry() if screen else None
        screen_rect = Rect(geo.x(), geo.y(), geo.width(), geo.height()) \
            if geo else Rect(0, 0, 1920, 1080)
        if self.height() > screen_rect.height:
            self.resize(self.width(), int(screen_rect.height))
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
        self.dismissed.emit(self._issue)
        self.close()

    def closeEvent(self, event) -> None:
        self.closed.emit()
        super().closeEvent(event)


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
        self._mark_list: list[Mark] = []
        self._card: SuggestionCard | None = None
        self._focused = None       # FocusedText snapshot for drift check
        self._dpr = 1.0
        self._physical_origin = (0, 0)
        self._logical_origin = (0, 0)
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._check_stale)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(self.hide_marks)

    # -- coordinate conversion --------------------------------------
    def _refresh_display(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self._dpr = screen.devicePixelRatio() or 1.0
            geo = screen.geometry()
            self._logical_origin = (geo.x(), geo.y())
        try:
            from features.uia_focus import (
                primary_monitor_physical_origin)
            self._physical_origin = primary_monitor_physical_origin()
        except Exception:
            self._physical_origin = (0, 0)

    def _to_logical(self, rect: Rect) -> Rect:
        return physical_to_logical_rect(
            rect, self._dpr,
            physical_origin=self._physical_origin,
            logical_origin=self._logical_origin)

    # -- show / hide --------------------------------------------------
    def show_marks(self, hwnd: int, segment: str,
                   marks: list[Mark], focused=None) -> bool:
        self.hide_marks()
        if not marks:
            return False
        self._refresh_display()
        self._focused = focused
        segment_offset = getattr(focused, "segment_offset", None)
        self._state.show(hwnd, segment, marks,
                         segment_offset=segment_offset)
        self._mark_list = list(marks)
        for mark in marks:
            for rect in mark.rects:
                widget = UnderlineMark(mark, self._to_logical(rect))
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
        self._mark_list = []
        if self._card is not None:
            card, self._card = self._card, None
            card.close()
        self._focused = None
        if was_visible:
            self.hidden.emit()

    @property
    def marks_visible(self) -> bool:
        return self._state.visible

    # -- card ---------------------------------------------------------
    def _open_card(self, mark: Mark) -> None:
        if self._card is not None:
            self._card.close()
        card = SuggestionCard(mark, anchor=self._to_logical(mark.anchor))
        card.accept_requested.connect(self._on_accept)
        card.learn_requested.connect(self._on_learn)
        card.dismissed.connect(self._on_dismiss)
        card.closed.connect(lambda c=card: self._on_card_closed(c))
        self._card = card
        self._timeout.stop()   # reading the card must not time out
        card.show()

    def _on_card_closed(self, card: SuggestionCard) -> None:
        if self._card is card:
            self._card = None
            if self._state.visible:
                self._timeout.start(self.TIMEOUT_MS)

    def _on_accept(self, issue, suggestion: str) -> None:
        # Hide first: the text is about to change under the marks.
        self.hide_marks()
        self.accept_requested.emit(issue, suggestion)

    def _on_learn(self, word: str) -> None:
        self.hide_marks()
        self.learn_requested.emit(word)

    def _on_dismiss(self, issue) -> None:
        # Dismiss only this mark; the others stay up.
        mark = next((m for m in self._mark_list if m.issue is issue),
                    None)
        if mark is None:
            return
        remaining = self._state.remove_mark(mark)
        self._mark_list = [m for m in self._mark_list if m is not mark]
        keep = []
        for widget in self._marks:
            if widget._mark is mark:
                widget.close()
                widget.deleteLater()
            else:
                keep.append(widget)
        self._marks = keep
        if remaining == 0:
            self.hide_marks()

    # -- stale checks ---------------------------------------------------
    def _own_hwnds(self) -> set[int]:
        own = {int(w.winId()) for w in self._marks}
        if self._card is not None:
            own.add(int(self._card.winId()))
        return own

    def _check_stale(self) -> None:
        if not self._state.visible:
            return
        from features.uia_focus import foreground_hwnd
        hwnd = foreground_hwnd()
        own = self._own_hwnds()
        if self._state.should_hide(hwnd, own_hwnds=own):
            self.hide_marks()
            return
        if self._focused is None:
            return
        try:
            caret = self._focused.caret_offset()
        except Exception:
            caret = None
        if self._state.should_hide(hwnd, caret_offset=caret,
                                   own_hwnds=own):
            self.hide_marks()
            return
        # Every mark, not just the first: reflow can move later
        # words while the first stays put. rects_for_range also
        # verifies the underlying text, so edits hide marks too.
        for mark in list(self._mark_list):
            issue = mark.issue
            rects = self._focused.rects_for_range(issue.start, issue.end)
            if len(rects) != len(mark.rects) or any(
                    now.moved_by(old)
                    for now, old in zip(rects, mark.rects)):
                self.hide_marks()
                return
