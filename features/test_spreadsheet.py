"""Tests for features/spreadsheet.py — spreadsheet voice commands.

Run:  ./venv/bin/python -m unittest features.test_spreadsheet -v
No real spreadsheet is needed: actions are asserted on a callback log.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from features.spreadsheet import (  # noqa: E402
    SpreadsheetMode,
    is_spreadsheet_foreground,
    keys_for_action,
    parse_spreadsheet_command,
)


class TestGoto(unittest.TestCase):
    def test_go_to(self):
        self.assertEqual(parse_spreadsheet_command("go to B4"),
                         [{"kind": "goto_cell", "cell": "B4"}])

    def test_go_to_cell(self):
        self.assertEqual(parse_spreadsheet_command("go to cell C12"),
                         [{"kind": "goto_cell", "cell": "C12"}])

    def test_bare_cell(self):
        self.assertEqual(parse_spreadsheet_command("B4"),
                         [{"kind": "goto_cell", "cell": "B4"}])

    def test_bengali_goto(self):
        self.assertEqual(parse_spreadsheet_command("B4-এ যাও"),
                         [{"kind": "goto_cell", "cell": "B4"}])
        self.assertEqual(parse_spreadsheet_command("সেল D7"),
                         [{"kind": "goto_cell", "cell": "D7"}])

    def test_lowercase_cell(self):
        self.assertEqual(parse_spreadsheet_command("go to aa10"),
                         [{"kind": "goto_cell", "cell": "AA10"}])

    def test_cell_mentioned_in_dictation_is_not_goto(self):
        self.assertEqual(parse_spreadsheet_command("price B4 is high"), [])


class TestMove(unittest.TestCase):
    def test_move_down_count(self):
        self.assertEqual(parse_spreadsheet_command("move down 3"),
                         [{"kind": "move", "direction": "down",
                           "count": 3}])

    def test_bare_direction_count(self):
        self.assertEqual(parse_spreadsheet_command("down 3"),
                         [{"kind": "move", "direction": "down",
                           "count": 3}])
        self.assertEqual(parse_spreadsheet_command("up 2"),
                         [{"kind": "move", "direction": "up",
                           "count": 2}])

    def test_direction_alone(self):
        self.assertEqual(parse_spreadsheet_command("left"),
                         [{"kind": "move", "direction": "left",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("move right"),
                         [{"kind": "move", "direction": "right",
                           "count": 1}])

    def test_bengali_move(self):
        self.assertEqual(parse_spreadsheet_command("নিচে ৩ ঘর"),
                         [{"kind": "move", "direction": "down",
                           "count": 3}])
        self.assertEqual(parse_spreadsheet_command("উপরে ২"),
                         [{"kind": "move", "direction": "up",
                           "count": 2}])
        self.assertEqual(parse_spreadsheet_command("ডানে"),
                         [{"kind": "move", "direction": "right",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("নিচে যাও"),
                         [{"kind": "move", "direction": "down",
                           "count": 1}])

    def test_next_previous_cell(self):
        self.assertEqual(parse_spreadsheet_command("next cell"),
                         [{"kind": "move", "direction": "right",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("পরের ঘর"),
                         [{"kind": "move", "direction": "right",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("previous cell"),
                         [{"kind": "move", "direction": "left",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("আগের ঘর"),
                         [{"kind": "move", "direction": "left",
                           "count": 1}])


class TestTypeNumber(unittest.TestCase):
    def test_bare_digits(self):
        self.assertEqual(parse_spreadsheet_command("45"),
                         [{"kind": "type_number", "value": "45"}])

    def test_bengali_digits(self):
        self.assertEqual(parse_spreadsheet_command("৪৫"),
                         [{"kind": "type_number", "value": "45"}])

    def test_number_words(self):
        self.assertEqual(parse_spreadsheet_command("one hundred point five"),
                         [{"kind": "type_number", "value": "100.5"}])
        self.assertEqual(parse_spreadsheet_command("পয়তাল্লিশ"),
                         [{"kind": "type_number", "value": "45"}])

    def test_number_then_direction(self):
        self.assertEqual(parse_spreadsheet_command("24 right"),
                         [{"kind": "type_number", "value": "24"},
                          {"kind": "move", "direction": "right",
                           "count": 1}])
        self.assertEqual(parse_spreadsheet_command("২৪ ডানে"),
                         [{"kind": "type_number", "value": "24"},
                          {"kind": "move", "direction": "right",
                           "count": 1}])
        self.assertEqual(
            parse_spreadsheet_command("one hundred point five down"),
            [{"kind": "type_number", "value": "100.5"},
             {"kind": "move", "direction": "down", "count": 1}])

    def test_plain_dictation_is_not_a_command(self):
        self.assertEqual(parse_spreadsheet_command("hello world"), [])
        self.assertEqual(parse_spreadsheet_command(""), [])
        self.assertEqual(parse_spreadsheet_command(
            "the price is forty five dollars"), [])


class TestDetectionAndMode(unittest.TestCase):
    def test_excel_exe(self):
        self.assertTrue(is_spreadsheet_foreground(exe="excel.exe"))
        self.assertTrue(is_spreadsheet_foreground(exe="EXCEL.EXE"))

    def test_calc_exe(self):
        self.assertTrue(is_spreadsheet_foreground(exe="scalc.exe"))

    def test_not_spreadsheet(self):
        self.assertFalse(is_spreadsheet_foreground(exe="notepad.exe"))
        self.assertFalse(is_spreadsheet_foreground(exe="winword.exe"))

    def test_google_sheets_in_browser(self):
        self.assertTrue(is_spreadsheet_foreground(
            exe="chrome.exe",
            window_title="Prices - Google Sheets"))
        self.assertFalse(is_spreadsheet_foreground(
            exe="chrome.exe",
            window_title="Inbox - Gmail"))

    def test_mode_emits_via_callback_only_in_spreadsheet(self):
        log: list = []
        mode = SpreadsheetMode(on_action=log.append)
        self.assertTrue(mode.handle("go to B4", exe="excel.exe"))
        self.assertEqual(log, [{"kind": "goto_cell", "cell": "B4"}])
        # Same transcript, wrong app: no action, fall through to dictation.
        log.clear()
        self.assertFalse(mode.handle("go to B4", exe="notepad.exe"))
        self.assertEqual(log, [])

    def test_mode_ignores_non_commands(self):
        log: list = []
        mode = SpreadsheetMode(on_action=log.append)
        self.assertFalse(mode.handle("hello world", exe="excel.exe"))
        self.assertEqual(log, [])

    def test_keys_for_action(self):
        self.assertEqual(keys_for_action({"kind": "goto_cell",
                                          "cell": "B4"}),
                         ["ctrl+g", "B", "4", "enter"])
        self.assertEqual(keys_for_action({"kind": "move",
                                          "direction": "down",
                                          "count": 3}),
                         ["down", "down", "down"])
        self.assertEqual(keys_for_action({"kind": "type_number",
                                          "value": "24"}),
                         ["2", "4"])


if __name__ == "__main__":
    unittest.main()
