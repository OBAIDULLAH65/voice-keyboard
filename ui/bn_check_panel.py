"""Talkvia বানান পরীক্ষা panel — Bengali + English spell check.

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
    QApplication, QComboBox, QDialog, QHBoxLayout, QLabel,
    QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
    QVBoxLayout, QWidget,
)


class BnCheckPanel(QDialog):
    apply_requested = Signal(str)
    learn_requested = Signal(str)

    def __init__(self, text: str, checker, parent=None,
                 tools_dir=None, fonts=None):
        super().__init__(parent)
        self.setWindowTitle("Talkvia — বানান পরীক্ষা (বাংলা + English)")
        self.setMinimumSize(460, 380)
        self.setWindowFlags(
            self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
        self._checker = checker
        self._text = text
        # Writing-tools storage (style guide / snippets / analytics
        # JSON beside config.json). Injectable for tests; resolved
        # lazily on first tool use so opening the panel stays light
        # and never touches disk by itself.
        self._tools_dir = tools_dir
        self._style_guide = None
        self._snippets = None
        self._analytics = None
        self._tool_dialogs: list = []
        self._history: list[str] = []      # undo stack (accepted fixes)
        self._ignore_once: list[tuple] = []  # signatures, one use each
        self._ignore_all: set[tuple] = set()  # session-only signatures

        # Design 2 Clean Blue (owner 2027-01-02): white panel,
        # blue score/tone strip. Panel is fallback only — writing
        # and correction happen in place where the user writes.
        from ui.theme import ACCENT_BG, BG, MUTED, PRIMARY, TEXT
        self.setStyleSheet(
            f"QDialog {{ background: {BG}; color: {TEXT}; }}")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "ভুল শব্দ লাল দাগে, সতর্কতা হলুদে দেখাচ্ছে। ঠিকটা বেছে "
            "নিলেই কেবল বদলাবে — নিজে থেকে কিছু বদলায় না।"))
        self.stats_label = QLabel("", self)
        self.stats_label.setStyleSheet(
            f"background: {ACCENT_BG}; color: {PRIMARY};"
            " font-weight: bold; border-radius: 8px; padding: 6px 10px;")
        layout.addWidget(self.stats_label)
        self.tone_label = QLabel("", self)
        self.tone_label.setStyleSheet(f"color: {MUTED}; padding: 0 10px;")
        layout.addWidget(self.tone_label)
        # Writing tools (offline engines in features/writing_tools.py).
        # Each opens its own small dialog; nothing here rewrites the
        # text — insert/replace happens only on an explicit click
        # inside the dialog (accept-only, undoable).
        tools_row = QHBoxLayout()
        self.style_btn = QPushButton("📏 স্টাইল গাইড", self)
        self.style_btn.clicked.connect(self._open_style_guide)
        self.snippets_btn = QPushButton("✂️ স্নিপেট", self)
        self.snippets_btn.clicked.connect(self._open_snippets)
        self.analytics_btn = QPushButton("📊 লেখার হিসাব", self)
        self.analytics_btn.clicked.connect(self._open_analytics)
        self.citation_btn = QPushButton("📚 উদ্ধৃতি", self)
        self.citation_btn.clicked.connect(self._open_citation)
        self.essay_btn = QPushButton("📝 রচনা পরীক্ষা", self)
        self.essay_btn.clicked.connect(self._open_essay)
        for btn in (self.style_btn, self.snippets_btn,
                    self.analytics_btn, self.citation_btn,
                    self.essay_btn):
            tools_row.addWidget(btn)
        tools_row.addStretch(1)
        layout.addLayout(tools_row)
        self.editor = QPlainTextEdit(self)
        self.editor.setPlainText(text)
        self.editor.setReadOnly(True)
        # Per-language font choice (settings "fonts"): panel text
        # is Unicode always; a Bijoy font name here would render
        # gibberish, so fall back to the bundled Unicode font.
        try:
            from PySide6.QtGui import QFont
            from features.fonts import (
                font_for, is_bijoy_font, register_bundled_fonts)
            register_bundled_fonts()
            family = font_for(fonts, "bn")
            if not family or is_bijoy_font(family):
                family = "Hind Siliguri"
            self.editor.setFont(QFont(family, 13))
        except Exception:
            pass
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
        self.undo_btn = QPushButton("↩ আগেরটা ফেরাও (undo)", self)
        self.undo_btn.clicked.connect(self._undo)
        row.addWidget(self.undo_btn)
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
    @staticmethod
    def _sig(issue) -> tuple:
        return (issue.kind, issue.word.strip().lower())

    def _visible_issues(self):
        once = list(self._ignore_once)
        out = []
        for issue in self._checker.check(self._text):
            sig = self._sig(issue)
            if sig in self._ignore_all:
                continue
            if sig in once:
                once.remove(sig)
                continue
            out.append(issue)
        return out

    def _refresh(self) -> None:
        issues = self._visible_issues()
        self.undo_btn.setEnabled(bool(self._history))
        try:
            st = self._checker.stats(self._text)
            self.stats_label.setText(
                f"শব্দ {st['words']} · বাক্য {st['sentences']} · "
                f"গড় বাক্য {st['avg_sentence_words']} শব্দ · "
                f"পড়ার সহজতা: {st['readability']}")
        except Exception:
            self.stats_label.setText("")
        try:
            from features.writing_tools import detect_tone
            tone = detect_tone(self._text)
            self.tone_label.setText(
                f"🎭 লেখার ভঙ্গি (tone): {tone.summary_bn()}")
        except Exception:
            self.tone_label.setText("")
        self.editor.setPlainText(self._text)
        # Wavy underline: red = error, amber = warning.
        doc = self.editor.document()
        for issue in issues:
            colour = "#d97706" if issue.severity == "warning" \
                else "#dc2626"
            fmt = QTextCharFormat()
            fmt.setUnderlineStyle(
                QTextCharFormat.UnderlineStyle.WaveUnderline)
            fmt.setUnderlineColor(QColor(colour))
            fmt.setForeground(QColor(colour))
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
        else:
            self.status.setText(
                f"{len(issues)}টি সম্ভাব্য ভুল পাওয়া গেছে।")
            for issue in issues:
                self.issues_layout.addWidget(self._issue_row(issue))
        # Optional word-choice (thesaurus) — info only, never errors.
        try:
            hits = self._checker.thesaurus_hits(self._text)
        except Exception:
            hits = []
        if hits:
            self.issues_layout.addWidget(QLabel(
                "💡 শব্দ বদল (ঐচ্ছিক, ভুল নয়):"))
            for hit in hits:
                self.issues_layout.addWidget(self._issue_row(hit))

    def _issue_row(self, issue) -> QWidget:
        box = QWidget(self)
        lay = QVBoxLayout(box)
        from features.bn_check import kind_label
        icon = {"warning": "⚠️", "info": "💡"}.get(
            issue.severity, "❌")
        shown = issue.word.strip()
        if len(shown) > 60:
            shown = shown[:57] + "…"
        lay.addWidget(QLabel(
            f"{icon} “{shown}” — {kind_label(issue.kind)}"))
        if issue.explanation:
            lay.addWidget(QLabel(issue.explanation))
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
        if issue.severity != "info":
            once = QPushButton("একবার এড়াও", box)
            once.clicked.connect(
                lambda _=False, i=issue: self._ignore(i, once=True))
            row.addWidget(once)
            always = QPushButton("সবসময় এড়াও", box)
            always.clicked.connect(
                lambda _=False, i=issue: self._ignore(i, once=False))
            row.addWidget(always)
        row.addStretch(1)
        lay.addLayout(row)
        return box

    def _accept(self, issue, choice: str) -> None:
        from features.bn_check import apply_fix
        self._history.append(self._text)
        self._text = apply_fix(self._text, issue, choice)
        self._refresh()

    def _undo(self) -> None:
        if self._history:
            self._text = self._history.pop()
            self._refresh()

    def _ignore(self, issue, once: bool) -> None:
        # Session-only: ignore-all does not persist (the persistent
        # path for spelling is "এই বানান ঠিক আছে" -> dictionary).
        if once:
            self._ignore_once.append(self._sig(issue))
        else:
            self._ignore_all.add(self._sig(issue))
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

    # -- writing tools --------------------------------------------------
    def _tools_path(self, name: str):
        from pathlib import Path
        if self._tools_dir is None:
            from ui.config import default_config_path
            self._tools_dir = default_config_path().parent
        return Path(self._tools_dir) / name

    def _save_tool(self, obj, name: str) -> None:
        path = self._tools_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        obj.save(path)

    def style_guide(self):
        if self._style_guide is None:
            from features.writing_tools import StyleGuide
            self._style_guide = StyleGuide.load(
                self._tools_path("style_guide.json"))
        return self._style_guide

    def snippets(self):
        if self._snippets is None:
            from features.writing_tools import Snippets
            self._snippets = Snippets.load(
                self._tools_path("snippets.json"))
        return self._snippets

    def analytics(self):
        if self._analytics is None:
            from features.writing_tools import WritingAnalytics
            self._analytics = WritingAnalytics.load(
                self._tools_path("analytics.json"))
        return self._analytics

    def insert_text(self, extra: str) -> None:
        """Append tool output — explicit click only, undoable."""
        if not extra:
            return
        self._history.append(self._text)
        sep = "" if not self._text or self._text.endswith(
            (" ", "\n")) else " "
        self._text = self._text + sep + extra
        self._refresh()

    def replace_span(self, start: int, end: int, choice: str) -> None:
        """Replace one span — explicit click only, undoable."""
        self._history.append(self._text)
        self._text = self._text[:start] + choice + self._text[end:]
        self._refresh()

    def _show_tool(self, dialog) -> None:
        self._tool_dialogs.append(dialog)
        dialog.show()
        dialog.raise_()

    def _open_style_guide(self) -> None:
        self._show_tool(_StyleGuideDialog(self))

    def _open_snippets(self) -> None:
        self._show_tool(_SnippetsDialog(self))

    def _open_analytics(self) -> None:
        self._show_tool(_AnalyticsDialog(self))

    def _open_citation(self) -> None:
        self._show_tool(_CitationDialog(self))

    def _open_essay(self) -> None:
        self._show_tool(_EssayDialog(self))


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class _StyleGuideDialog(QDialog):
    """Avoid→prefer rules; warnings only, replace on click."""

    def __init__(self, panel: BnCheckPanel):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Talkvia — স্টাইল গাইড (Style Guide)")
        self.setMinimumSize(420, 320)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "যে শব্দ এড়াতে চান আর তার বদলে কোনটা ব্যবহার করবেন, "
            "নিয়ম হিসেবে রাখুন। লেখা নিজে থেকে বদলাবে না — "
            "সতর্কতা দেখে ক্লিক করলেই কেবল বদলাবে।"))
        self.rules_label = QLabel("", self)
        self.rules_label.setWordWrap(True)
        layout.addWidget(self.rules_label)
        row = QHBoxLayout()
        self.avoid_edit = QLineEdit(self)
        self.avoid_edit.setPlaceholderText("এড়াবো (avoid)")
        self.prefer_edit = QLineEdit(self)
        self.prefer_edit.setPlaceholderText("বদলে ব্যবহার করবো (prefer)")
        self.add_btn = QPushButton("নিয়ম যোগ করো", self)
        self.add_btn.clicked.connect(self._add)
        row.addWidget(self.avoid_edit)
        row.addWidget(self.prefer_edit)
        row.addWidget(self.add_btn)
        layout.addLayout(row)
        self.check_btn = QPushButton("এই লেখা পরীক্ষা করো", self)
        self.check_btn.clicked.connect(self._check)
        layout.addWidget(self.check_btn)
        self.warnings_box = QWidget(self)
        self.warnings_layout = QVBoxLayout(self.warnings_box)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.warnings_box)
        layout.addWidget(scroll)
        self._show_rules()

    def _show_rules(self) -> None:
        rules = self.panel.style_guide().rules
        self.rules_label.setText(
            "নিয়ম: " + ("; ".join(
                f"‘{r.avoid}’ → ‘{r.prefer}’" if r.prefer
                else f"‘{r.avoid}’ এড়াও" for r in rules)
                or "এখনো কোনো নিয়ম নেই।"))

    def _add(self) -> None:
        avoid = self.avoid_edit.text().strip()
        if not avoid:
            return
        guide = self.panel.style_guide()
        guide.add(avoid, self.prefer_edit.text().strip())
        self.panel._save_tool(guide, "style_guide.json")
        self.avoid_edit.clear()
        self.prefer_edit.clear()
        self._show_rules()
        self._check()

    def _check(self) -> None:
        _clear_layout(self.warnings_layout)
        hits = self.panel.style_guide().check(
            self.panel.corrected_text())
        if not hits:
            self.warnings_layout.addWidget(QLabel(
                "✅ স্টাইল গাইড অনুযায়ী কোনো সতর্কতা নেই।"))
            return
        for hit in hits:
            box = QWidget(self)
            lay = QVBoxLayout(box)
            lay.addWidget(QLabel(
                f"⚠️ “{hit['word']}” — {hit['explanation']}"))
            if hit["suggestions"]:
                btn = QPushButton(
                    f"✓ {hit['suggestions'][0]} বসাও", box)
                btn.clicked.connect(
                    lambda _=False, h=hit: self._accept(h))
                lay.addWidget(btn)
            self.warnings_layout.addWidget(box)

    def _accept(self, hit: dict) -> None:
        # Re-verify the span still holds the warned word before
        # replacing (text may have changed since the check).
        text = self.panel.corrected_text()
        if text[hit["start"]:hit["end"]] != hit["word"]:
            self._check()
            return
        self.panel.replace_span(hit["start"], hit["end"],
                                hit["suggestions"][0])
        self._check()


class _SnippetsDialog(QDialog):
    """Saved shortcuts; insert only on explicit click."""

    def __init__(self, panel: BnCheckPanel):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Talkvia — স্নিপেট (Snippets)")
        self.setMinimumSize(420, 320)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "বারবার লেখা অংশ শর্টকাট নামে রাখুন। ‘লেখায় বসাও’ "
            "ক্লিক করলেই কেবল লেখায় যোগ হবে।"))
        row = QHBoxLayout()
        self.shortcut_edit = QLineEdit(self)
        self.shortcut_edit.setPlaceholderText("শর্টকাট (যেমন dhonnobad)")
        self.text_edit = QLineEdit(self)
        self.text_edit.setPlaceholderText("পুরো লেখাটা")
        self.add_btn = QPushButton("স্নিপেট যোগ করো", self)
        self.add_btn.clicked.connect(self._add)
        row.addWidget(self.shortcut_edit)
        row.addWidget(self.text_edit)
        row.addWidget(self.add_btn)
        layout.addLayout(row)
        self.items_box = QWidget(self)
        self.items_layout = QVBoxLayout(self.items_box)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.items_box)
        layout.addWidget(scroll)
        self._show_items()

    def _show_items(self) -> None:
        _clear_layout(self.items_layout)
        items = self.panel.snippets().items
        if not items:
            self.items_layout.addWidget(QLabel(
                "এখনো কোনো স্নিপেট নেই।"))
            return
        for shortcut, text in sorted(items.items()):
            box = QWidget(self)
            lay = QVBoxLayout(box)
            lay.addWidget(QLabel(f"/{shortcut} — {text}"))
            btn = QPushButton(f"লেখায় বসাও (/{shortcut})", box)
            btn.clicked.connect(
                lambda _=False, t=text: self.panel.insert_text(t))
            lay.addWidget(btn)
            self.items_layout.addWidget(box)

    def _add(self) -> None:
        shortcut = self.shortcut_edit.text().strip()
        text = self.text_edit.text().strip()
        if not shortcut or not text:
            return
        snips = self.panel.snippets()
        snips.add(shortcut, text)
        self.panel._save_tool(snips, "snippets.json")
        self.shortcut_edit.clear()
        self.text_edit.clear()
        self._show_items()


class _AnalyticsDialog(QDialog):
    """Local-only writing counts; record on explicit click."""

    def __init__(self, panel: BnCheckPanel):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Talkvia — লেখার হিসাব (Analytics)")
        self.setMinimumSize(380, 240)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "এই হিসাব শুধু আপনার কম্পিউটারেই থাকে, কোথাও পাঠানো "
            "হয় না।"))
        self.record_btn = QPushButton(
            "এই পরীক্ষাটা হিসাবে যোগ করো", self)
        self.record_btn.clicked.connect(self._record)
        layout.addWidget(self.record_btn)
        self.summary_label = QLabel("", self)
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)
        layout.addStretch(1)
        self._show_summary()

    def _record(self) -> None:
        from datetime import date
        analytics = self.panel.analytics()
        analytics.record(self.panel.corrected_text(),
                         self.panel._visible_issues(),
                         date.today().isoformat())
        self.panel._save_tool(analytics, "analytics.json")
        self._show_summary()

    def _show_summary(self) -> None:
        s = self.panel.analytics().summary()
        top = ", ".join(f"{k} ({n})" for k, n in s["top_kinds"]) \
            or "—"
        self.summary_label.setText(
            f"পরীক্ষা: {s['checks']} বার · দিন: {s['days']} · "
            f"মোট শব্দ: {s['words']} · মোট সমস্যা: {s['issues']}\n"
            f"প্রতি ১০০ শব্দে সমস্যা: {s['errors_per_100_words']}\n"
            f"বেশি পাওয়া ধরন: {top}")


class _CitationDialog(QDialog):
    """APA/MLA/Chicago citation; insert/copy on explicit click."""

    def __init__(self, panel: BnCheckPanel):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Talkvia — উদ্ধৃতি (Citation)")
        self.setMinimumSize(420, 420)
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.style_combo = QComboBox(self)
        self.style_combo.addItems(["APA", "MLA", "Chicago"])
        self.kind_combo = QComboBox(self)
        self.kind_combo.addItems(["বই (book)", "জার্নাল (journal)",
                                  "ওয়েব (web)"])
        row.addWidget(QLabel("ধরন (style):"))
        row.addWidget(self.style_combo)
        row.addWidget(QLabel("উৎস:"))
        row.addWidget(self.kind_combo)
        layout.addLayout(row)
        self.fields: dict[str, QLineEdit] = {}
        for key, label in (
                ("author", "লেখক (author)"),
                ("title", "শিরোনাম (title)"),
                ("year", "বছর (year)"),
                ("publisher", "প্রকাশক (publisher)"),
                ("journal", "জার্নাল (journal)"),
                ("volume", "খণ্ড (volume)"),
                ("pages", "পৃষ্ঠা (pages)"),
                ("url", "লিংক (URL)"),
                ("accessed", "দেখার তারিখ (accessed)")):
            edit = QLineEdit(self)
            edit.setPlaceholderText(label)
            self.fields[key] = edit
            layout.addWidget(edit)
        self.generate_btn = QPushButton("উদ্ধৃতি বানাও", self)
        self.generate_btn.clicked.connect(self._generate)
        layout.addWidget(self.generate_btn)
        self.result_label = QLabel("", self)
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        row2 = QHBoxLayout()
        self.insert_btn = QPushButton("লেখায় বসাও", self)
        self.insert_btn.setEnabled(False)
        self.insert_btn.clicked.connect(
            lambda: self.panel.insert_text(self.result_label.text()))
        self.copy_btn = QPushButton("কপি করো", self)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy)
        row2.addWidget(self.insert_btn)
        row2.addWidget(self.copy_btn)
        layout.addLayout(row2)

    def _generate(self) -> None:
        from features.writing_tools import citation
        kind = ("book", "journal", "web")[
            self.kind_combo.currentIndex()]
        values = {k: e.text().strip()
                  for k, e in self.fields.items()}
        try:
            result = citation(
                self.style_combo.currentText().lower(), kind,
                **values)
        except Exception as exc:  # never crash the panel
            self.result_label.setText(f"বানানো যায়নি: {exc}")
            return
        self.result_label.setText(result)
        self.insert_btn.setEnabled(bool(result))
        self.copy_btn.setEnabled(bool(result))

    def _copy(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self.result_label.text())


class _EssayDialog(QDialog):
    """Essay structure signals; report only, never rewrites."""

    def __init__(self, panel: BnCheckPanel):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Talkvia — রচনা পরীক্ষা (Essay)")
        self.setMinimumSize(400, 280)
        layout = QVBoxLayout(self)
        self.run_btn = QPushButton("রচনা পরীক্ষা করো", self)
        self.run_btn.clicked.connect(self._run)
        layout.addWidget(self.run_btn)
        self.report_label = QLabel("", self)
        self.report_label.setWordWrap(True)
        layout.addWidget(self.report_label)
        layout.addStretch(1)
        self._run()

    def _run(self) -> None:
        from features.writing_tools import essay_check
        r = essay_check(self.panel.corrected_text())
        transitions = ", ".join(r["transitions_found"]) or "—"
        warnings = "\n".join(f"⚠️ {w}" for w in r["warnings_bn"]) \
            or "✅ গঠন নিয়ে কোনো সতর্কতা নেই।"
        self.report_label.setText(
            f"অনুচ্ছেদ: {r['paragraphs']} · শব্দ: {r['words']} · "
            f"বাক্য: {r['sentences']} · "
            f"গড় অনুচ্ছেদ: {r['avg_paragraph_words']} শব্দ\n"
            f"ভূমিকার ইঙ্গিত: "
            f"{'আছে' if r['has_intro_signal'] else 'নেই'} · "
            f"উপসংহারের ইঙ্গিত: "
            f"{'আছে' if r['has_conclusion_signal'] else 'নেই'}\n"
            f"সংযোগকারী শব্দ: {transitions}\n{warnings}")
