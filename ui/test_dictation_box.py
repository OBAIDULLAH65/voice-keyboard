"""Headless test for ui/dictation_box.py — DictationBox signals.

Run:  QT_QPA_PLATFORM=offscreen ./venv/bin/python -m unittest \\
          ui.test_dictation_box -v
Follows ui/self_test.py's offscreen pattern. No window is shown.
The box only emits signals (like ReviewDialog); the test wires
transfer_requested to a monkeypatched vk_typing.paste_text, the same
wiring main.py will do.
"""

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

import vk_typing.typer as typer  # noqa: E402
from ui.dictation_box import DictationBox  # noqa: E402
from ui.review import ReviewDialog  # noqa: E402


class TestDictationBox(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication(sys.argv)

    @classmethod
    def tearDownClass(cls):
        cls._app.quit()

    def test_reuses_review_dialog(self):
        self.assertTrue(issubclass(DictationBox, ReviewDialog))

    def test_transfer_emits_text_and_pastes_via_wiring(self):
        pasted: list = []
        real_paste = typer.paste_text
        typer.paste_text = lambda text: pasted.append(text)  # monkeypatch
        try:
            box = DictationBox("hello stubborn field")
            # main.py wiring: transfer -> paste_text.
            box.transfer_requested.connect(typer.paste_text)
            seen: dict = {}
            box.transfer_requested.connect(
                lambda t: seen.update(text=t))
            box.editor.setPlainText("edited text here")
            box.transfer_btn.click()
            self.assertEqual(seen.get("text"), "edited text here")
            self.assertEqual(pasted, ["edited text here"])
        finally:
            typer.paste_text = real_paste

    def test_type_still_works(self):
        box = DictationBox("type me")
        seen: dict = {}
        box.type_requested.connect(lambda t: seen.update(text=t))
        box.type_btn.click()
        self.assertEqual(seen.get("text"), "type me")

    def test_discard_still_works(self):
        box = DictationBox("throw away")
        seen: dict = {}
        box.discard_requested.connect(lambda: seen.update(yes=True))
        box.discard_btn.click()
        self.assertTrue(seen.get("yes"))

    def test_set_text_and_title(self):
        box = DictationBox()
        box.set_text("fresh text")
        self.assertEqual(box.text(), "fresh text")
        self.assertIn("Dictation Box", box.windowTitle())

    def test_transfer_button_exists(self):
        box = DictationBox("x")
        self.assertIsNotNone(box.transfer_btn)
        self.assertEqual(box.transfer_btn.text(), "Transfer")


if __name__ == "__main__":
    unittest.main()
