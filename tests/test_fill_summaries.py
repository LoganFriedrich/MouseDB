"""The day-summary fill: what it writes into a tracking workbook, and what it
leaves for a person.

Every workbook here is invented (project PROJA) and lives in the test's own
temporary folder.
"""
import datetime as dt
import io
import zipfile

import openpyxl
import pytest

from mousedb import xlsx_cells
from mousedb.cohort_tools import fill_summaries as fs

MON = dt.date(2030, 1, 7)          # a Monday


def day(n):
    """The n-th weekday from MON (0 = Monday, 5 = the next Monday)."""
    return MON + dt.timedelta(days=n + 2 * (n // 5))


ANIMALS = ["PROJA_01_01", "PROJA_01_02", "PROJA_01_03", "PROJA_01_04"]
LONG_HEADER = ["Date", "Animal", "Test_Phase", "Dose", "Trays_Completed", "Total_Presented",
               "Total_Missed", "Total_Displaced", "Total_Retrieved", "Total_Contacted",
               "Miss_Pct", "Displaced_Pct", "Retrieved_Pct", "Contacted_Pct", "Notes"]


def tray(scores="2" * 10 + "1" * 5 + "0" * 5):
    return [int(ch) if ch.isdigit() else None for ch in scores]


def make_workbook(entry, grid_days, grid_values=None, second_title="Contacted",
                  prepared=(), long_rows=()):
    """entry: [(date, animal, phase, tray label, 20 scores)]. grid_days: the days
    that have a column. grid_values: {(block, animal, date): value} already in
    the grid. prepared: later days with an empty prepared column."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = fs.ENTRY_TAB
    ws.append(["Date", "Animal", "Sex", "Weight", "Weight %", "Test_Phase", "Tray Type/Number"]
              + list(range(1, 21)) + ["Notes"])
    for d, animal, phase, label, scores in entry:
        ws.append([dt.datetime(d.year, d.month, d.day), animal, "F", 20, None, phase, label] + scores)
    lg = wb.create_sheet(fs.LONG_TAB)
    lg.append(LONG_HEADER)
    for row in long_rows:
        lg.append(list(row))
    g = wb.create_sheet(fs.GRID_TAB)
    cols = {}
    c = 2
    all_days = list(grid_days) + list(prepared)
    for i, d in enumerate(all_days):
        if i and d.isocalendar()[1] != all_days[i - 1].isocalendar()[1]:
            c += 2                                    # two empty columns between weeks
        cols[d] = c
        c += 1
    row = 1
    for block, title in enumerate(("Retrieved", second_title)):
        g.cell(row, 1, title)
        g.cell(row + 2, 1, "Timepoint")
        g.cell(row + 3, 1, "Date")
        g.cell(row + 4, 1, "Tray Type")
        g.cell(row + 5, 1, "Subject")
        for d, c in cols.items():
            g.cell(row + 2, c, "Training")
            g.cell(row + 3, c, dt.datetime(d.year, d.month, d.day))
            g.cell(row + 4, c, "Pillar")
        for i, animal in enumerate(ANIMALS):
            g.cell(row + 6 + i, 1, animal)
            for d, c in cols.items():
                v = (grid_values or {}).get((block, animal, d))
                if v is not None:
                    g.cell(row + 6 + i, c, v)
        g.cell(row + 6 + len(ANIMALS), 1, "Average")
        g.cell(row + 6 + len(ANIMALS), 2, "=AVERAGE(B%d:B%d)" % (row + 6, row + 5 + len(ANIMALS)))
        row += 6 + len(ANIMALS) + 3
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), cols


def four_trays(d, animal, phase="Training", scores=None):
    return [(d, animal, phase, "P%d" % n, tray() if scores is None else scores) for n in (1, 2, 3, 4)]


def grid(data):
    return openpyxl.load_workbook(io.BytesIO(data))[fs.GRID_TAB]


def changes(plan, sheet):
    return {ch.ref: ch for ch in plan.changes if ch.sheet == sheet}


def test_a_day_is_worked_out_by_animal_and_date():
    entry = four_trays(day(0), ANIMALS[0]) + four_trays(day(0), ANIMALS[1], scores=tray("0" * 20))
    data, cols = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    g = changes(plan, fs.GRID_TAB)
    c = xlsx_cells.col_letters(cols[day(0)])
    assert g["%s7" % c].new == 50                 # retrieved: 10 of 20 per tray
    assert g["%s8" % c].new == 0
    assert g["%s20" % c].new == 75                # contacted, second block
    assert "%s9" % c not in g                     # an animal with no rows gets nothing
    assert plan.issues == []


def test_an_animal_gone_from_the_study_keeps_its_row_and_gets_no_values():
    entry = (four_trays(day(0), ANIMALS[0]) + four_trays(day(0), ANIMALS[1])
             + four_trays(day(1), ANIMALS[0]))                    # animal 02 is gone on day 1
    data, cols = make_workbook(entry, [day(0), day(1)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    assert fs.check(data, after, plan) == []
    g = grid(after)
    assert g.cell(8, cols[day(0)]).value == 50
    assert g.cell(8, cols[day(1)]).value is None
    assert g.cell(8, 1).value == ANIMALS[1]
    assert plan.issues == []


def test_a_two_tray_day_is_out_of_forty():
    entry = [(day(0), ANIMALS[0], "Post Injury 1", "P1", tray("2" * 20)),
             (day(0), ANIMALS[0], "Post Injury 1", "P2", tray("0" * 20))]
    data, cols = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    assert changes(plan, fs.GRID_TAB)["%s7" % xlsx_cells.col_letters(cols[day(0)])].new == 50
    long = {ch.why.split()[2].rstrip(":"): ch.new for ch in plan.changes if ch.sheet == fs.LONG_TAB
            and "Total_Presented" in ch.why or "Trays_Completed" in ch.why}
    assert long == {"Trays_Completed": 2, "Total_Presented": 40}


def test_a_blank_pellet_and_a_wrong_score_are_listed_not_corrected():
    scores = tray()
    scores[3] = None
    scores[4] = 12
    entry = [(day(0), ANIMALS[0], "Training", "P1", scores)] + [
        (day(0), ANIMALS[0], "Training", "P%d" % n, tray()) for n in (2, 3, 4)]
    data, cols = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    assert len(plan.issues) == 2
    assert "has no score" in plan.issues[0] and "K2" in plan.issues[0]
    assert "holds 12" in plan.issues[1] and "L2" in plan.issues[1]
    # 38 retrieved of 80 presented: both pellets still count as presented.
    assert changes(plan, fs.GRID_TAB)["%s7" % xlsx_cells.col_letters(cols[day(0)])].new == 47.5
    after = fs.build(data, plan)
    entry_after = openpyxl.load_workbook(io.BytesIO(after))[fs.ENTRY_TAB]
    assert entry_after["K2"].value is None and entry_after["L2"].value == 12


def test_an_unscored_tray_row_on_a_scored_day_is_listed():
    entry = four_trays(day(0), ANIMALS[0])[:3] + [(day(0), ANIMALS[0], "Training", "P4", [None] * 20)]
    data, _ = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    assert len(plan.issues) == 1 and "tray P4" in plan.issues[0] and "3 scored tray" in plan.issues[0]


def test_a_stale_value_is_replaced_and_the_old_one_reported():
    entry = four_trays(day(0), ANIMALS[0])
    data, cols = make_workbook(entry, [day(0)], {(0, ANIMALS[0], day(0)): 48.75,
                                                 (1, ANIMALS[0], day(0)): 75})
    plan = fs.plan_workbook(data)
    g = changes(plan, fs.GRID_TAB)
    assert list(g) == ["%s7" % xlsx_cells.col_letters(cols[day(0)])]     # the right one is left alone
    ch = list(g.values())[0]
    assert (ch.old, ch.new) == (48.75, 50) and "was 48.75" in ch.why


def test_a_value_for_a_day_without_scores_is_listed_and_kept():
    entry = four_trays(day(0), ANIMALS[0]) + [(day(1), ANIMALS[0], "Training", "P1", [None] * 20)]
    data, cols = make_workbook(entry, [day(0), day(1)], {(0, ANIMALS[0], day(1)): 33})
    plan = fs.plan_workbook(data)
    assert any("no scores that day" in i for i in plan.issues)
    assert grid(fs.build(data, plan)).cell(7, cols[day(1)]).value == 33


def test_a_formula_where_a_value_belongs_is_never_overwritten():
    entry = four_trays(day(0), ANIMALS[0])
    data, cols = make_workbook(entry, [day(0)], {(0, ANIMALS[0], day(0)): "=1+1"})
    plan = fs.plan_workbook(data)
    c = xlsx_cells.col_letters(cols[day(0)])
    assert "%s7" % c not in changes(plan, fs.GRID_TAB)
    assert any("holds a formula" in i and "%s7" % c in i for i in plan.issues)


def test_a_block_holding_another_measure_than_its_title_is_retitled():
    entry, values = [], {}
    for n in range(5):
        for a in ANIMALS:
            entry += four_trays(day(n), a)
            values[(0, a, day(n))] = 50
            values[(1, a, day(n))] = 75           # contacted, under a "Displaced" title
    data, cols = make_workbook(entry, [day(n) for n in range(5)], values, second_title="Displaced")
    plan = fs.plan_workbook(data)
    g = changes(plan, fs.GRID_TAB)
    assert {ref: ch.new for ref, ch in g.items()} == {"A14": "Contacted"}
    assert any("treated as contacted" in n for n in plan.notes)


def test_a_block_is_filled_with_the_measure_its_title_names():
    entry = four_trays(day(0), ANIMALS[0])
    data, cols = make_workbook(entry, [day(0)], second_title="Displaced")
    plan = fs.plan_workbook(data)
    assert changes(plan, fs.GRID_TAB)["%s20" % xlsx_cells.col_letters(cols[day(0)])].new == 25


def test_a_scored_day_without_a_column_gets_one_after_the_week_gap():
    entry = []
    for n in (0, 1, 5):
        entry += four_trays(day(n), ANIMALS[0])
    data, cols = make_workbook(entry, [day(0), day(1)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    assert fs.check(data, after, plan) == []
    g = grid(after)
    new = cols[day(1)] + 2                        # one empty column, as no earlier week gap exists
    assert g.cell(4, new).value.date() == day(5)
    assert g.cell(17, new).value.date() == day(5)             # the second block too
    assert g.cell(3, new).value == "Training" and g.cell(5, new).value == "Pillar"
    assert g.cell(7, new).value == 50 and g.cell(20, new).value == 75


def test_prepared_empty_columns_are_moved_along_to_make_room():
    # Scored: day 0, 1, 2. The grid has day 0, day 1, then prepared day 3 and day 4;
    # the entry tab plans day 3 but has no day 4.
    entry = []
    for n in (0, 1, 2):
        entry += four_trays(day(n), ANIMALS[0])
    entry += [(day(3), ANIMALS[0], "Training", "P1", [None] * 20)]
    data, cols = make_workbook(entry, [day(0), day(1)], prepared=[day(3), day(4)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    assert fs.check(data, after, plan) == []
    g = grid(after)
    assert [g.cell(4, cols[d]).value.date() for d in (day(3), day(4))] == [day(2), day(3)]
    assert [g.cell(17, cols[d]).value.date() for d in (day(3), day(4))] == [day(2), day(3)]
    assert g.cell(7, cols[day(3)]).value == 50
    assert any("dropped" in n for n in plan.notes)


def test_a_new_sheet_with_labels_but_no_dates_is_dated_by_the_scores():
    # A new cohort's grid: columns laid out as Ramps, Ramps, Flat, Pillar, no dates.
    entry = ([(day(0), ANIMALS[0], "Flat Training", "F%d" % n, tray()) for n in (1, 2, 3, 4)]
             + four_trays(day(1), ANIMALS[0], "Pillar Training"))
    data, _ = make_workbook(entry, [])
    wb = openpyxl.load_workbook(io.BytesIO(data))
    g = wb[fs.GRID_TAB]
    for top in (1, 14):
        for c, (tp, word) in enumerate([("Training 1", "Ramps"), ("Training 2", "Ramps"),
                                        ("Training 3", "Flat"), ("Training 4", "Pillar")], 2):
            g.cell(top + 2, c, tp)
            g.cell(top + 4, c, word)
    out = io.BytesIO()
    wb.save(out)
    plan = fs.plan_workbook(out.getvalue())
    after = fs.build(out.getvalue(), plan)
    assert fs.check(out.getvalue(), after, plan) == []
    g = grid(after)
    assert [fs._as_date(g.cell(4, c).value, serial_ok=True) for c in (2, 3, 4, 5)] == [
        None, None, day(0), day(1)]
    assert fs._as_date(g.cell(17, 5).value, serial_ok=True) == day(1)
    assert g.cell(7, 4).value == 50 and g.cell(7, 5).value == 50 and g.cell(20, 5).value == 75
    assert plan.issues == [] and fs.plan_workbook(after).changes == []


def test_a_grid_with_nowhere_to_put_the_first_day_says_so():
    data, _ = make_workbook(four_trays(day(0), ANIMALS[0]), [])
    plan = fs.plan_workbook(data)
    assert not changes(plan, fs.GRID_TAB)
    assert any("no dated column" in i for i in plan.issues)


def test_a_later_block_with_other_dates_is_brought_in_step_with_the_first():
    entry = []
    for n in (0, 1, 2):
        entry += four_trays(day(n), ANIMALS[0])
    data, cols = make_workbook(entry, [day(0), day(1), day(2)])
    wb = openpyxl.load_workbook(io.BytesIO(data))
    wrong = day(2) - dt.timedelta(days=30)
    wb[fs.GRID_TAB].cell(17, cols[day(2)], dt.datetime(wrong.year, wrong.month, wrong.day))
    out = io.BytesIO()
    wb.save(out)
    plan = fs.plan_workbook(out.getvalue())
    after = fs.build(out.getvalue(), plan)
    g = grid(after)
    assert g.cell(17, cols[day(2)]).value.date() == day(2)
    assert g.cell(20, cols[day(2)]).value == 75


def test_the_long_tab_is_filled_by_its_headers_and_gains_missing_rows():
    d0 = dt.datetime(day(0).year, day(0).month, day(0).day)
    entry = four_trays(day(0), ANIMALS[0]) + four_trays(day(1), ANIMALS[0])
    data, _ = make_workbook(entry, [day(0), day(1)],
                            long_rows=[(d0, ANIMALS[0], "Training", 0.2, 4, 80)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    assert fs.check(data, after, plan) == []
    lg = openpyxl.load_workbook(io.BytesIO(after))[fs.LONG_TAB]
    rows = [[c.value for c in r] for r in lg.iter_rows(min_row=2, max_row=3)]
    assert rows[0][3] == 0.2                                   # a column it does not know is kept
    assert rows[0][4:14] == [4, 80, 20, 20, 40, 60, 25, 25, 50, 75]
    assert rows[1][0].date() == day(1) and rows[1][1] == ANIMALS[0] and rows[1][2] == "Training"
    assert rows[1][3] is None and rows[1][4:14] == [4, 80, 20, 20, 40, 60, 25, 25, 50, 75]


def test_a_second_fill_writes_nothing():
    entry = []
    for n in (0, 1, 5):
        entry += four_trays(day(n), ANIMALS[0]) + four_trays(day(n), ANIMALS[2])
    data, _ = make_workbook(entry, [day(0), day(1)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    assert plan.changes and fs.plan_workbook(after).changes == []


def test_only_the_filled_sheets_parts_change_in_the_file():
    entry = four_trays(day(0), ANIMALS[0])
    data, _ = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    after = fs.build(data, plan)
    a, b = zipfile.ZipFile(io.BytesIO(data)), zipfile.ZipFile(io.BytesIO(after))
    assert a.namelist() == b.namelist()
    changed = sorted(n for n in a.namelist() if a.read(n) != b.read(n))
    # (workbook.xml changes too when it did not already ask for a recalculation)
    assert [n for n in changed if n != "xl/workbook.xml"] == [
        "xl/worksheets/sheet2.xml", "xl/worksheets/sheet3.xml"]
    assert 'fullCalcOnLoad="1"' in b.read("xl/workbook.xml").decode()
    # The average formula is still a formula.
    assert grid(after)["B11"].value == "=AVERAGE(B7:B10)"


def test_the_check_catches_a_cell_that_was_not_planned():
    entry = four_trays(day(0), ANIMALS[0])
    data, _ = make_workbook(entry, [day(0)])
    plan = fs.plan_workbook(data)
    raw = xlsx_cells.Workbook(fs.build(data, plan))
    raw.set_cells(fs.ENTRY_TAB, {"H2": xlsx_cells.Write(0)})
    wrong = fs.check(data, raw.to_bytes(), plan)
    assert wrong and "H2" in wrong[0] and "not planned" in wrong[0]


# -- one workbook, start to finish -------------------------------------------

@pytest.fixture
def live(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "LEDGER", tmp_path / "logs" / "summary_fills.jsonl")
    monkeypatch.setattr(fs, "_versions_dir", lambda: tmp_path / "versions")
    entry = four_trays(day(0), ANIMALS[0])
    entry[0][4][0] = None                                     # one blank pellet
    data, cols = make_workbook(entry, [day(0)])
    sheets = tmp_path / "sheets"
    sheets.mkdir()
    path = sheets / "ProjectA_01_Animal_Tracking.xlsx"
    path.write_bytes(data)
    return path, data


def quiet(*a):
    pass


def test_a_workbook_changed_a_moment_ago_is_left_for_the_next_run(live):
    path, data = live
    r = fs.fill_workbook(path, "PROJA_01", say=quiet)
    assert r["status"] == "skipped" and "minute" in r["reason"]
    assert path.read_bytes() == data
    assert fs.fill_workbook(path, "PROJA_01", say=quiet)["skipped_in_a_row"] == 2
    said = [i["says"] for i in fs.attention_items()]
    assert any("2 runs in a row" in s for s in said)
    assert any("has no score" in s for s in said)             # what was found is still listed


def test_a_fill_keeps_the_version_before_and_writes_the_workbook(live, tmp_path):
    path, data = live
    r = fs.fill_workbook(path, "PROJA_01", force=True, say=quiet)
    assert r["status"] == "filled" and r["written"] > 0
    kept = list((tmp_path / "versions").glob("ProjectA_01_Animal_Tracking__before_fill_*.xlsx"))
    assert len(kept) == 1 and kept[0].read_bytes() == data
    assert path.read_bytes() != data
    assert fs.fill_workbook(path, "PROJA_01", force=True, say=quiet)["status"] == "up to date"
    assert [i["says"] for i in fs.attention_items()] == [i for i in r["issues"]]
    assert len(r["issues"]) == 1


def test_without_a_place_for_the_old_version_nothing_is_written(live, monkeypatch):
    path, data = live
    monkeypatch.setattr(fs, "_versions_dir", lambda: None)
    r = fs.fill_workbook(path, "PROJA_01", force=True, say=quiet)
    assert r["status"] == "failed" and "sheet_versions_dir" in r["reason"]
    assert path.read_bytes() == data


def test_a_dry_run_and_a_copy_leave_the_workbook_and_the_ledger_alone(live, tmp_path):
    path, data = live
    assert fs.fill_workbook(path, "PROJA_01", dry_run=True, say=quiet)["status"] == "dry run"
    r = fs.fill_workbook(path, "PROJA_01", out_dir=tmp_path / "out", say=quiet)
    assert r["status"] == "copy written" and (tmp_path / "out" / path.name).is_file()
    assert path.read_bytes() == data and fs.read_ledger() == []


def test_a_cohort_with_no_recent_scores_is_left_alone(live):
    path, data = live
    now = dt.datetime(day(0).year, day(0).month, day(0).day) + dt.timedelta(days=60)
    r = fs.fill_workbook(path, "PROJA_01", force=True, active_days=21, now=now, say=quiet)
    assert r["status"] == "inactive" and path.read_bytes() == data and fs.read_ledger() == []


# -- the cell writer -----------------------------------------------------------

def test_the_cell_writer_refuses_a_formula_and_keeps_an_existing_style():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "S"
    ws["A1"] = 1
    ws["A1"].number_format = "0.00"
    ws["B1"] = "=A1*2"
    out = io.BytesIO()
    wb.save(out)
    raw = xlsx_cells.Workbook(out.getvalue())
    style = raw.cell_style("S", "A1")
    assert style
    refused = raw.set_cells("S", {"A1": xlsx_cells.Write(5), "B1": xlsx_cells.Write(7),
                                  "D3": xlsx_cells.Write("a < b & c "), "C1": xlsx_cells.Write(2.5)})
    assert refused == ["B1"]
    assert raw.cell_style("S", "A1") == style
    back = openpyxl.load_workbook(io.BytesIO(raw.to_bytes()))["S"]
    assert [back[r].value for r in ("A1", "B1", "C1", "D3")] == [5, "=A1*2", 2.5, "a < b & c "]
    assert back.dimensions == "A1:D3"
