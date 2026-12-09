"""What needs a person is gathered and shown, and written beside each sheet.

WHY: there needs to be a way to alert a human to an issue only a person
can fix -- a date the import read as a typo, a failed import, a video whose hand-score check cannot run. (A session
with no hand scores is not one: never scored, nothing to compare.) Shown in red on Where Is
My Data, and written into one "!! FIX THESE.xlsx" beside the sheets, where the
sheets are fixed (tests/test_one_fix_these_file.py covers the file itself).
"""
import json
import os

import openpyxl

# The suite's other Qt test does the same: no screen is needed, or available.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from mousedb import attention, sheet_sync


def _ledger(tmp_path, monkeypatch, entries):
    p = tmp_path / "ledger.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8")
    monkeypatch.setattr(sheet_sync, "LEDGER", p)


def test_the_pipelines_lists_and_the_last_import_are_gathered(tmp_path, monkeypatch):
    att = tmp_path / "pipe" / "attention"
    att.mkdir(parents=True)
    (att / "HOST_hand_scores.json").write_text(json.dumps({"items": [
        {"needs_person": True, "cohort_id": "CNT_02", "says": "20250909_CNT0216_P1 has none"},
        {"needs_person": False, "cohort_id": "CNT_02", "says": "only waiting"}]}))
    _ledger(tmp_path, monkeypatch, [
        {"cohort_id": "CNT_05", "success": True, "dry_run": False,
         "warnings": ["REPAIRED CNT_05 3b_Manual_Tray: date 2025-09-28 read as 2026-09-28 -- x",
                      "an ordinary warning"]},
        {"cohort_id": "CNT_06", "success": False, "dry_run": False, "error": "sheet locked"},
        {"cohort_id": "CNT_06", "success": False, "dry_run": True, "error": "a dry run"},
    ])
    mr = attention.mousereach_items(tmp_path / "pipe")
    assert [i["says"] for i in mr] == ["20250909_CNT0216_P1 has none"]
    sh = attention.sheet_items(["CNT_05", "CNT_06"])
    assert [i["cohort_id"] for i in sh] == ["CNT_05", "CNT_06"]
    assert sh[0]["says"].startswith("REPAIRED CNT_05")
    assert "failed: sheet locked" in sh[1]["says"]


def test_the_fix_these_file_is_written_and_removed_when_nothing_is_left(tmp_path):
    items = [{"cohort_id": "PROJA_05", "source": "sheet import", "says": "REPAIRED ..."}]
    p = attention.write_fix_these({"PROJA_05": items}, tmp_path)
    assert p.name == "!! FIX THESE.xlsx"
    ws = openpyxl.load_workbook(p).active
    assert ws["A1"].value == "1 thing(s) to fix in 1 cohort(s)"
    assert [c.value for c in ws[4]] == ["Cohort", "What needs fixing", "Found by"]
    assert [c.value for c in ws[5]] == ["PROJA_05", "REPAIRED ...", "sheet import"]
    # never mistaken for the cohort's sheet
    from mousedb.cohort_sheets import _sheet_cohort
    assert _sheet_cohort(p.name) is None
    assert attention.write_fix_these({}, tmp_path) is None
    assert attention.write_fix_these({"PROJA_05": []}, tmp_path) is None
    assert not p.exists()


def test_the_tab_shows_them_in_red_and_hides_when_none():
    from PyQt5.QtWidgets import QApplication, QLabel
    from types import SimpleNamespace
    app = QApplication.instance() or QApplication([])   # kept: a dropped app is collected
    from mousedb.gui.data_status_tab import DataStatusTab
    tab = SimpleNamespace(attention_label=QLabel(), ATTENTION_SHOWN=DataStatusTab.ATTENTION_SHOWN)
    DataStatusTab._show_attention(tab, [{"says": "fix the sheet"}])
    assert not tab.attention_label.isHidden()
    assert "Needs your attention (1)" in tab.attention_label.text()
    DataStatusTab._show_attention(tab, [])
    assert tab.attention_label.isHidden()
    del app
