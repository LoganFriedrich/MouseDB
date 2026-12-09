"""One FIX THESE workbook for all cohorts, rewritten whole after each import.

WHY: a cohort's problems used to be written into one workbook per cohort, so a
person looking after several cohorts opened each in turn. Now one sheet holds
every cohort's lines, the Cohort column first, with a filter on the header.
Like the per-cohort files before it, the file is rewritten whole each time (a
fixed problem's line is simply not written again) and removed when no cohort
has anything left. The per-cohort files earlier versions wrote are removed, by
their exact names, once the new file is in place.

Every input is synthetic and every folder is under tmp_path: the writer is
never pointed at this computer's real sheets folder.
"""
from pathlib import Path

import openpyxl
import pytest

from mousedb import attention

NEW = "!! FIX THESE.xlsx"


def _item(cohort, says, source="sheet import"):
    return {"cohort_id": cohort, "says": says, "source": source}


@pytest.fixture
def sheets(tmp_path):
    d = tmp_path / "sheets"
    d.mkdir()
    return d


@pytest.fixture
def found(monkeypatch):
    """The items the next run gathers (attention.items), settable per run."""
    box = {"items": []}
    monkeypatch.setattr(attention, "items", lambda: list(box["items"]))
    return box


def _rows(path):
    ws = openpyxl.load_workbook(path).active
    return [tuple(r) for r in ws.iter_rows(min_row=attention.FIX_THESE_HEADER_ROW + 1,
                                           values_only=True)]


def test_several_cohorts_give_one_file_one_sheet_and_the_right_rows(sheets, found):
    found["items"] = [
        _item("PROJA_03", "c3 first", "missing videos"),
        _item("PROJA_01", "c1 first"),
        _item("PROJA_03", "c3 second"),
        _item("PROJA_01", "c1 second", "reaching pipeline"),
        _item("PROJA_02", "c2 only"),
    ]
    out = attention.write_all_fix_these(sheets, ["PROJA_03", "PROJA_01", "PROJA_02", "PROJA_04"])
    assert out == {"PROJA_01": "written (2)", "PROJA_02": "written (1)",
                   "PROJA_03": "written (2)", "PROJA_04": "none"}
    assert [p.name for p in sheets.iterdir()] == [NEW]            # no per-cohort file
    wb = openpyxl.load_workbook(sheets / NEW)
    assert wb.sheetnames == ["Fix these"]                         # one sheet
    # By cohort, then in the order the items were gathered; the cohort with
    # nothing to fix has no row.
    assert _rows(sheets / NEW) == [
        ("PROJA_01", "c1 first", "sheet import"),
        ("PROJA_01", "c1 second", "reaching pipeline"),
        ("PROJA_02", "c2 only", "sheet import"),
        ("PROJA_03", "c3 first", "missing videos"),
        ("PROJA_03", "c3 second", "sheet import"),
    ]


def test_the_header_is_named_frozen_and_filterable(sheets, found):
    found["items"] = [_item("PROJA_01", "a"), _item("PROJA_02", "b")]
    attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    ws = openpyxl.load_workbook(sheets / NEW).active
    assert ws["A1"].value == "2 thing(s) to fix in 2 cohort(s)"
    assert [c.value for c in ws[4]] == ["Cohort", "What needs fixing", "Found by"]
    assert ws.freeze_panes == "A5"                  # the title, note and header stay in view
    assert ws.auto_filter.ref == "A4:C6"            # the header and every row below it
    # The filter can be used on the Cohort column: nothing in the rows is merged.
    assert [str(r) for r in ws.merged_cells.ranges] == ["A2:C2"]


def test_a_fixed_problem_is_gone_on_the_next_run(sheets, found):
    found["items"] = [_item("PROJA_01", "one"), _item("PROJA_01", "two"),
                      _item("PROJA_02", "three")]
    attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    assert [r[1] for r in _rows(sheets / NEW)] == ["one", "two", "three"]

    found["items"] = [_item("PROJA_01", "two"), _item("PROJA_02", "three")]   # "one" fixed
    attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    assert [r[1] for r in _rows(sheets / NEW)] == ["two", "three"]

    found["items"] = [_item("PROJA_02", "three")]              # PROJA_01 is clean now
    out = attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    assert out == {"PROJA_01": "none", "PROJA_02": "written (1)"}
    assert _rows(sheets / NEW) == [("PROJA_02", "three", "sheet import")]


def test_with_nothing_left_for_any_cohort_the_file_is_removed(sheets, found):
    found["items"] = [_item("PROJA_01", "one")]
    attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert (sheets / NEW).exists()
    found["items"] = []
    out = attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert out == {"PROJA_01": "none"}
    assert not (sheets / NEW).exists()
    # ... and a run that never had anything to say writes no file at all.
    attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert list(sheets.iterdir()) == []


def test_lines_of_no_cohort_or_of_a_cohort_outside_the_folder_are_not_written(sheets, found):
    """As before: a line is written only under a cohort of the folder."""
    found["items"] = [_item(None, "no cohort"), _item("PROJZ_09", "not in the folder"),
                      _item("PROJA_01", "mine")]
    attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert [r[1] for r in _rows(sheets / NEW)] == ["mine"]


def test_the_per_cohort_files_of_earlier_versions_are_removed(sheets, found):
    old1, old2 = sheets / "!! PROJA_01 - FIX THESE.xlsx", sheets / "!! PROJA_02 - FIX THESE.xlsx"
    elsewhere = sheets / "!! PROJA_09 - FIX THESE.xlsx"        # a cohort not in this folder
    sheet = sheets / "Tracking_PROJA_01.xlsx"
    note = sheets / "!! some note of a person.xlsx"
    for p in (old1, old2, elsewhere, sheet, note):
        p.write_bytes(b"x")
    found["items"] = [_item("PROJA_01", "one")]
    out = attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    assert out == {"PROJA_01": "written (1)", "PROJA_02": "none"}
    assert sorted(p.name for p in sheets.iterdir()) == sorted(
        [NEW, elsewhere.name, sheet.name, note.name])           # exact names only


def test_the_old_files_go_even_when_no_cohort_has_a_problem(sheets, found):
    old = sheets / "!! PROJA_01 - FIX THESE.xlsx"
    old.write_bytes(b"x")
    found["items"] = []
    attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert list(sheets.iterdir()) == []


def test_the_old_files_stay_when_the_new_file_cannot_be_written(sheets, found):
    """People keep some list rather than none: a failed write (the file open in
    Excel, here a folder in its place) leaves the old files, and says so once."""
    old = sheets / "!! PROJA_01 - FIX THESE.xlsx"
    old.write_bytes(b"x")
    (sheets / NEW).mkdir()                                       # cannot be written over
    found["items"] = [_item("PROJA_01", "one")]
    out = attention.write_all_fix_these(sheets, ["PROJA_01"])
    assert list(out) == ["all cohorts"] and out["all cohorts"].startswith("FAILED")
    assert old.exists()


def test_an_old_file_that_cannot_be_removed_is_reported_not_raised(sheets, found, monkeypatch):
    old = sheets / "!! PROJA_01 - FIX THESE.xlsx"
    old.write_bytes(b"x")
    real_unlink = Path.unlink

    def locked(self, *a, **k):
        if self.name == old.name:
            raise PermissionError("open in another program")
        return real_unlink(self, *a, **k)

    monkeypatch.setattr(Path, "unlink", locked)
    found["items"] = [_item("PROJA_01", "one"), _item("PROJA_02", "two")]
    out = attention.write_all_fix_these(sheets, ["PROJA_01", "PROJA_02"])
    assert out["PROJA_01"] == "written (1)" and out["PROJA_02"] == "written (1)"
    assert out[old.name].startswith("FAILED") and "next import removes it" in out[old.name]
    assert [r[1] for r in _rows(sheets / NEW)] == ["one", "two"]   # the new file is there anyway
    line = attention.failure_line(old.name, out[old.name])
    assert "not brought up to date" not in line and "still there" in line and line.isascii()


def test_the_console_line_names_the_one_file(sheets):
    line = attention.failure_line("all cohorts", "FAILED: PermissionError: x")
    assert NEW in line and line.startswith("[!] all cohorts:") and "not brought up to date" in line
    assert line.isascii()


def test_the_import_output_points_at_the_one_file():
    from mousedb import sheet_sync
    lines = []
    sheet_sync.print_import_result(
        {"cohorts": [], "fix_these": {"PROJA_01": "written (3)", "PROJA_02": "none",
                                      "PROJA_03": "FAILED: PermissionError: open in Excel"}},
        log=lines.append)
    text = "\n".join(lines)
    assert "PROJA_01: things to fix in the sheet -- see '!! FIX THESE.xlsx' beside it" in text
    assert "(written (3))" in text
    assert "PROJA_02" not in text                                # nothing to fix: no line
    assert "[!] PROJA_03: the !! FIX THESE.xlsx file was not brought up to date" in text
    assert "- FIX THESE.xlsx" not in text.replace("!! FIX THESE.xlsx", "")  # no per-cohort name
