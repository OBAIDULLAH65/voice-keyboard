"""Settings window for Talkvia.

Fields (all bound to ui.config.Config):
  - model path      (file picker)
  - language mode   Bengali / English / Auto
  - font mode       Auto / SutonnyMJ / Unicode (legacy)
  - fonts           per-language font family (bn/en; any installed
                    font; Bengali default = bundled Hind Siliguri)
  - output encoding Unicode (default) / SutonnyMJ (Bijoy) -- Bijoy
                    converts only when inserting into the target
                    app; internal text stays Unicode
  - engine          Offline / Online
  - hotkey          configurable text, default Ctrl+Alt+V
  - VAD auto-stop   toggle
  - phone mic       toggle
  - translate mode  Off / Bengali→English / English→Bengali (Wave 4 #2)
  - dictation mode  Push-to-talk / Continuous (Wave 4 #6)
  - quiet mode      toggle (Wave 4 #3)
  - screen context  toggle, opt-in (Wave 4 #4)
  - microphone      device (empty = system default) (Milestone 1)
  - VAD threshold   speech probability 0..1 (Milestone 1)

Emits settings_saved(Config) on Save. Cancel discards edits.
"""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .config import (
    Config, DICTATION_MODES, ENGINES, FONT_MODES, LANGUAGES,
    TRANSLATE_MODES,
)

LANGUAGE_LABELS = {"bn": "Bengali", "en": "English", "auto": "Auto"}
TRANSLATE_LABELS = {
    "off": "Off",
    "bn-en": "Bengali → English",
    "en-bn": "English → Bengali",
}
DICTATION_LABELS = {
    "push_to_talk": "Push-to-talk (hold the hotkey)",
    "continuous": "Continuous (tap once, talk until you stop)",
}
FONT_LABELS = {
    "auto": "Auto", "sutonnymj": "SutonnyMJ (Bijoy)",
    "unicode": "Unicode (default)", "nikosh": "Nikosh",
    "solaimanlipi": "SolaimanLipi", "noto_sans_bengali": "Noto Sans Bengali",
    "sonar_bangla": "Sonar Bangla", "calibri": "Calibri (English default)",
    "arial": "Arial", "times_new_roman": "Times New Roman",
    "cambria": "Cambria", "georgia": "Georgia",
}
ENGINE_LABELS = {"offline": "Offline", "online": "Online"}


def _mic_device_value(text: str):
    """Settings text -> config mic_device: "" = default, digits = index,
    anything else = device-name substring."""
    if not text:
        return ""
    try:
        return int(text)
    except ValueError:
        return text


class SettingsWindow(QDialog):
    """Settings dialog. Construct with a Config; Save writes it to disk."""

    settings_saved = Signal(Config)

    def __init__(self, config: Config, parent: QWidget | None = None):
        super().__init__(parent)
        self._config = config
        self.setWindowTitle("Talkvia — Settings")
        self.setMinimumSize(460, 340)

        form = QFormLayout()

        # Model path + file picker
        self.model_edit = QLineEdit(self)
        self.model_edit.setPlaceholderText("Path to model file or folder (empty = default)")
        browse_btn = QPushButton("Browse…", self)
        browse_btn.clicked.connect(self._browse_model)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_edit)
        model_row.addWidget(browse_btn)
        model_widget = QWidget(self)
        model_widget.setLayout(model_row)
        form.addRow("Model path:", model_widget)

        # Language mode
        self.language_combo = QComboBox(self)
        for code in LANGUAGES:
            self.language_combo.addItem(LANGUAGE_LABELS[code], code)
        form.addRow("Language:", self.language_combo)

        # Font mode (legacy output-font choice)
        self.font_combo = QComboBox(self)
        for code in FONT_MODES:
            self.font_combo.addItem(FONT_LABELS[code], code)
        form.addRow("Font:", self.font_combo)

        # Per-language fonts (owner 2026-12-22): editable combos --
        # suggested choices first, then every font installed on
        # this PC. Enumerated here, on settings open, never at
        # startup (light app). Bundled Hind Siliguri registered
        # so Bengali preview renders even with no Bengali font.
        from features.fonts import (
            font_choices, installed_font_families,
            register_bundled_fonts)
        register_bundled_fonts()
        installed = installed_font_families()
        self.bn_font_combo = self._font_combo(
            font_choices("bn"), installed)
        form.addRow("বাংলা font:", self.bn_font_combo)
        self.en_font_combo = self._font_combo(
            font_choices("en"), installed)
        form.addRow("English font:", self.en_font_combo)
        self.encoding_combo = QComboBox(self)
        self.encoding_combo.addItem(
            "Unicode (default — সব app-এ চলবে)", "unicode")
        self.encoding_combo.addItem(
            "SutonnyMJ (Bijoy — পুরনো Word/office file-এর জন্য)",
            "bijoy")
        form.addRow("লেখা বসানোর encoding:", self.encoding_combo)
        form.addRow("", QLabel(
            "Bijoy বাছলে শুধু target app-এ বসানোর সময় convert হবে; "
            "ভেতরে লেখা ও বানান পরীক্ষা সবসময় Unicode। "
            "SutonnyMJ font PC-তে installed থাকতে হবে "
            "(app-এর সঙ্গে দেওয়া হয় না)।"))

        # Engine
        self.engine_combo = QComboBox(self)
        for code in ENGINES:
            self.engine_combo.addItem(ENGINE_LABELS[code], code)
        form.addRow("Engine:", self.engine_combo)

        # Hotkey
        self.hotkey_edit = QLineEdit(self)
        self.hotkey_edit.setPlaceholderText("e.g. Ctrl+Alt+V")
        form.addRow("Hotkey:", self.hotkey_edit)
        form.addRow("", QLabel("Press the hotkey anywhere to start/stop dictation."))

        # Toggles
        self.vad_check = QCheckBox("Stop automatically when I stop speaking (VAD)", self)
        form.addRow("VAD auto-stop:", self.vad_check)
        self.phone_check = QCheckBox("Use phone as microphone", self)
        form.addRow("Phone mic:", self.phone_check)

        # Milestone 1 — microphone + VAD tuning
        self.mic_edit = QLineEdit(self)
        self.mic_edit.setPlaceholderText(
            "Default microphone (empty = default; or device index / name)")
        form.addRow("Microphone:", self.mic_edit)
        self.vad_threshold_spin = QDoubleSpinBox(self)
        self.vad_threshold_spin.setRange(0.0, 1.0)
        self.vad_threshold_spin.setSingleStep(0.05)
        self.vad_threshold_spin.setDecimals(2)
        form.addRow("VAD threshold:", self.vad_threshold_spin)
        form.addRow("", QLabel("Lower hears softer speech (more false "
                               "starts); higher needs clearer speech."))

        # Wave 4 controls
        self.translate_combo = QComboBox(self)
        for code in TRANSLATE_MODES:
            self.translate_combo.addItem(TRANSLATE_LABELS[code], code)
        form.addRow("Translate:", self.translate_combo)
        self.dictation_combo = QComboBox(self)
        for code in DICTATION_MODES:
            self.dictation_combo.addItem(DICTATION_LABELS[code], code)
        form.addRow("Dictation:", self.dictation_combo)
        self.quiet_check = QCheckBox("Whisper / quiet mode (boost soft speech)", self)
        form.addRow("Quiet mode:", self.quiet_check)
        self.review_check = QCheckBox(
            "Review text before typing (off = types at cursor directly)",
            self)
        form.addRow("Review:", self.review_check)
        self.context_check = QCheckBox(
            "Read the foreground window's text to fix names (on this PC only)",
            self)
        form.addRow("Screen context:", self.context_check)
        self.bn_auto_check = QCheckBox(
            "বানান পরীক্ষা: dictation-এর পর ভুল থাকলে নিজে খুলবে",
            self)
        form.addRow("Auto spell check:", self.bn_auto_check)
        self.bn_inplace_check = QCheckBox(
            "যেখানে লিখছেন সেখানেই লাল দাগ + কার্ড "
            "(Word/Excel/browser; না পারলে panel)", self)
        form.addRow("In-place check:", self.bn_inplace_check)
        self.bn_idle_sleep_check = QCheckBox(
            "কাজ না থাকলে ঘুমাবে (dictionary RAM ছেড়ে দেবে); "
            "লেখার জায়গায় গেলেই নিজে জাগবে", self)
        form.addRow("Idle sleep:", self.bn_idle_sleep_check)
        self.bn_hotkey_edit = QLineEdit(self)
        self.bn_hotkey_edit.setPlaceholderText(
            "e.g. Ctrl+Alt+B (empty = off)")
        form.addRow("Spell-check hotkey:", self.bn_hotkey_edit)

        # Buttons
        btn_row = QHBoxLayout()
        self.save_btn = QPushButton("Save", self)
        self.save_btn.setDefault(True)
        self.save_btn.clicked.connect(self._on_save)
        self.cancel_btn = QPushButton("Cancel", self)
        self.cancel_btn.clicked.connect(self.reject)
        btn_row.addStretch(1)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.save_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch(1)
        layout.addLayout(btn_row)

        self._load_from_config()

    def _font_combo(self, choices, installed) -> QComboBox:
        combo = QComboBox(self)
        combo.setEditable(True)
        seen = set()
        for name in list(choices) + list(installed):
            label = name or "(system default)"
            if label in seen:
                continue
            seen.add(label)
            combo.addItem(label, name)
        return combo

    @staticmethod
    def _combo_font_value(combo: QComboBox) -> str:
        text = combo.currentText().strip()
        if text == "(system default)":
            return ""
        return text

    # -- config binding -------------------------------------------------
    def _load_from_config(self) -> None:
        cfg = self._config
        self.model_edit.setText(cfg.model_path)
        self._set_combo(self.language_combo, cfg.language)
        self._set_combo(self.font_combo, cfg.font_mode)
        self.bn_font_combo.setCurrentText(cfg.font_for("bn"))
        self.en_font_combo.setCurrentText(cfg.font_for("en"))
        self._set_combo(self.encoding_combo, cfg.output_encoding)
        self._set_combo(self.engine_combo, cfg.engine)
        self.hotkey_edit.setText(cfg.hotkey)
        self.vad_check.setChecked(cfg.vad_auto_stop)
        self.phone_check.setChecked(cfg.phone_mic_enabled)
        mic_value = cfg.mic_device
        self.mic_edit.setText("" if mic_value == "" else str(mic_value))
        self.vad_threshold_spin.setValue(cfg.vad_threshold)
        self._set_combo(self.translate_combo, cfg.translate_mode)
        self._set_combo(self.dictation_combo, cfg.dictation_mode)
        self.quiet_check.setChecked(cfg.quiet_mode)
        self.context_check.setChecked(cfg.screen_context_enabled)
        self.review_check.setChecked(cfg.review_before_type)
        self.bn_auto_check.setChecked(cfg.bn_check_auto)
        self.bn_inplace_check.setChecked(cfg.bn_check_inplace)
        self.bn_idle_sleep_check.setChecked(cfg.bn_check_idle_sleep)
        self.bn_hotkey_edit.setText(cfg.bn_check_hotkey)

    @staticmethod
    def _set_combo(combo: QComboBox, value: str) -> None:
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _collect(self) -> dict:
        return {
            "model_path": self.model_edit.text().strip(),
            "language": self.language_combo.currentData(),
            "font_mode": self.font_combo.currentData(),
            "fonts": {
                **self._config.fonts,
                "bn": self._combo_font_value(self.bn_font_combo),
                "en": self._combo_font_value(self.en_font_combo),
            },
            "output_encoding": self.encoding_combo.currentData(),
            "engine": self.engine_combo.currentData(),
            "hotkey": self.hotkey_edit.text().strip() or "Ctrl+Alt+V",
            "vad_auto_stop": self.vad_check.isChecked(),
            "phone_mic_enabled": self.phone_check.isChecked(),
            "mic_device": _mic_device_value(self.mic_edit.text().strip()),
            "vad_threshold": round(self.vad_threshold_spin.value(), 2),
            "translate_mode": self.translate_combo.currentData(),
            "dictation_mode": self.dictation_combo.currentData(),
            "quiet_mode": self.quiet_check.isChecked(),
            "screen_context_enabled": self.context_check.isChecked(),
            "review_before_type": self.review_check.isChecked(),
            "bn_check_auto": self.bn_auto_check.isChecked(),
            "bn_check_inplace": self.bn_inplace_check.isChecked(),
            "bn_check_idle_sleep": self.bn_idle_sleep_check.isChecked(),
            "bn_check_hotkey": self.bn_hotkey_edit.text().strip(),
        }

    # -- slots ----------------------------------------------------------
    def _browse_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose model file", self.model_edit.text() or "",
            "All files (*)",
        )
        if path:
            self.model_edit.setText(path)

    def _on_save(self) -> None:
        self._config.update(self._collect())
        self._config.save()
        self.settings_saved.emit(self._config)
        self.accept()
