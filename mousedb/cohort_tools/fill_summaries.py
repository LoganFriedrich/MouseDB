"""Fill a tracking sheet's day summaries from its pellet scores.

THE PROBLEM
-----------
Pellet scores are typed into ``3b_Manual_Tray``, one row per animal per tray.
Two tabs summarise them for people:

  3c_Manual_Summary   one row per animal per day: trays, pellets presented,
                      missed / displaced / retrieved / contacted, as counts
                      and as percentages.
  3f_Summary_Values   the readable grid: animals down, days across, one block
                      per measure (Retrieved, Contacted, ...), holding plain
                      values.

Both used to be filled by copying calculated cells and pasting them as values,
by hand, day after day. That falls behind, and a pasted number goes stale when
a score is corrected afterwards. This command does the fill.

HOW IT WORKS
------------
Everything is worked out from the scores by ANIMAL AND DATE, never by where a
row sits. That is what makes the awkward cases plain: an animal that died or
left the study simply has no rows from then on; a day with two trays is a day
with two trays.

The rules:

1. An animal has a value for a day only if it has at least one scored tray
   that day. After its last day its cells stay empty and its row stays.
   Nothing is filled in for an animal that was not tested.
2. A percentage is the count over the pellets presented, and the pellets
   presented are 20 per scored tray. So a two-tray day is out of 40.
3. A pellet left blank inside a scored tray still counts as presented (the
   sheets' own formulas do the same), and is listed for a person. A score
   that is not 0, 1 or 2 is counted as nothing, and is listed for a person.
   Neither is corrected here: the scores are a person's.
4. A scored day with no column in the grid gets one. If the grid has columns
   prepared for later days that are still empty, the days are moved along so
   the new day sits in order (the scores decide which days exist, not a
   calendar typed in advance). If it has columns laid out ahead with labels
   but no dates (a new cohort's sheet: "Flat", "Pillar" ... under an empty
   Date row), the day takes the next of them whose tray type starts with the
   day's tray letter. Otherwise the column is added after the last one,
   leaving the gap the grid leaves between weeks.
5. A block is filled with the measure its title names. A block whose numbers
   are plainly another measure than its title (a block headed "Displaced"
   holding the contacted percentages) is treated as that measure and its title
   corrected.
6. All blocks of the grid share one calendar: the first block's dates are the
   reference, and a later block's date that disagrees is corrected to it.
7. Only cells at (animal row, date column), the summary rows of 3c and the
   header cells of a new or re-dated column are written. Everything a person
   added -- marks, averages and other formulas, notes, other tables on the
   tab -- is left alone. A cell holding a formula is never overwritten.
8. A value that differs from the one already there is replaced, and the old
   and new value are reported, so a corrected score never passes unnoticed.
9. A workbook someone has open, or that changed in the last half hour, is
   left for the next run.

Which workbooks: those whose scores include a scored day in the last
``--active-days`` days (default 21), i.e. cohorts still being tested. A
finished cohort is never touched unless named with ``--cohort``.

WRITING INTO A PERSON'S WORKBOOK
--------------------------------
The workbook is never opened and saved through a spreadsheet library (that
drops every formula's calculated result, which the sheet importer reads). The
cells are written into the workbook's XML (mousedb.xlsx_cells), every other
part of the file is carried over unchanged, and before the live file is
touched the new file is compared with the old one cell by cell: exactly the
planned cells may differ, and every formula must still carry its calculated
result. The version from before the fill is copied into the folder named by
the setting ``sheet_versions_dir`` first; without that setting nothing is
written. If the live file changed while the fill was being worked out, the
fill is dropped and tried again at the next run.

Formulas that read a filled cell (a row's average) keep their old calculated
result in the file until Excel recalculates, so the workbook is marked to
recalculate when it is next opened.

WHAT A PERSON IS TOLD
---------------------
Blank pellets, scores that are not 0/1/2, an unscored tray row on a scored
day, a value in the grid for a day with no scores, a formula sitting where a
value belongs, a workbook skipped two runs in a row: each becomes a line in
the FIX THESE file beside the sheets (mousedb.attention reads them from this
command's ledger).

ASCII-only console output (Windows cp1252).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import io
import json
import re
import sys
from collections import Counter, OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from ..xlsx_cells import Workbook as RawWorkbook, Write, col_letters, make_ref

ENTRY_TAB = "3b_Manual_Tray"
LONG_TAB = "3c_Manual_Summary"
GRID_TAB = "3f_Summary_Values"

PELLETS_PER_TRAY = 20
VALID_SCORES = (0, 1, 2)

# Override hook (tests point it at a temp file); None = the configured logs folder.
LEDGER = None

# A workbook that changed this recently is being worked on (or has just come
# down from the sync): leave it for the next run.
QUIET_MINUTES = 30

# How many versions from before a fill are kept per workbook. The sheets'
# own version history holds the rest.
VERSIONS_KEPT = 30

# The measures, and the words of a block's title that name each. Checked in
# order: "share" before plain "displaced".
_TITLE_WORDS = (
    ("retriev", "retrieved"),
    ("contact", "contacted"),
    ("miss", "missed"),
    ("share", "displaced_share"),
    ("displac", "displaced"),
)
_CANONICAL_TITLE = {"retrieved": "Retrieved", "contacted": "Contacted",
                    "missed": "Missed", "displaced": "Displaced",
                    "displaced_share": "Displaced (share of contacts)"}

# 3c's summary columns, by header, and what goes in each.
_LONG_COLUMNS = OrderedDict([
    ("Trays_Completed", "trays"), ("Total_Presented", "presented"),
    ("Total_Missed", "n_missed"), ("Total_Displaced", "n_displaced"),
    ("Total_Retrieved", "n_retrieved"), ("Total_Contacted", "n_contacted"),
    ("Miss_Pct", "missed"), ("Displaced_Pct", "displaced"),
    ("Retrieved_Pct", "retrieved"), ("Contacted_Pct", "contacted"),
])

_EXCEL_EPOCH = _dt.date(1899, 12, 30)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _as_date(v, serial_ok: bool = False) -> Optional[_dt.date]:
    """A cell's value as a date: a real date, or a date typed as text
    (10/07/2026, also with a stray leading zero in the year). ``serial_ok``:
    in a place that only ever holds dates (a Date column, a Date row), a bare
    day number is a date whose cell lost its date format."""
    if serial_ok and _is_number(v) and 20000 <= v <= 80000 and v == int(v):
        return _EXCEL_EPOCH + _dt.timedelta(days=int(v))
    if isinstance(v, _dt.datetime):
        return v.date()
    if isinstance(v, _dt.date):
        return v
    if isinstance(v, str):
        m = re.match(r"\s*(\d{1,2})/(\d{1,2})/0?(\d{4})\s*$", v)
        if m:
            try:
                return _dt.date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
            except ValueError:
                return None
    return None


def _serial(d: _dt.date) -> int:
    return (d - _EXCEL_EPOCH).days


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and v.strip() == "")


def _is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _same(a, b) -> bool:
    return _is_number(a) and _is_number(b) and abs(a - b) < 1e-6


def _clean(x: float):
    x = round(float(x), 10)
    return int(x) if x == int(x) else x


def _show(v) -> str:
    if v is None:
        return "empty"
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, float):
        return "%.4g" % v
    return str(v)


def title_measure(title) -> Optional[str]:
    low = str(title or "").lower()
    for word, measure in _TITLE_WORDS:
        if word in low:
            return measure
    return None


# ---------------------------------------------------------------------------
# the scores
# ---------------------------------------------------------------------------

@dataclass
class Day:
    """One animal's day in the entry tab."""
    animal: str
    date: _dt.date
    rows: int = 0                 # tray rows that day
    trays: int = 0                # of them, rows with at least one score
    n_missed: int = 0
    n_displaced: int = 0
    n_retrieved: int = 0
    phase: Optional[str] = None
    tray_letters: List[str] = field(default_factory=list)

    @property
    def scored(self) -> bool:
        return self.trays > 0

    @property
    def presented(self) -> int:
        return self.trays * PELLETS_PER_TRAY

    @property
    def n_contacted(self) -> int:
        return self.n_displaced + self.n_retrieved

    def measure(self, name: str):
        """A count or a percentage of this day, by name; None when unscored."""
        if not self.scored:
            return None
        if name in ("trays", "presented", "n_missed", "n_displaced", "n_retrieved", "n_contacted"):
            return getattr(self, name)
        p = float(self.presented)
        if name == "missed":
            return 100.0 * self.n_missed / p
        if name == "displaced":
            return 100.0 * self.n_displaced / p
        if name == "retrieved":
            return 100.0 * self.n_retrieved / p
        if name == "contacted":
            return 100.0 * self.n_contacted / p
        if name == "displaced_share":
            return 100.0 * self.n_displaced / self.n_contacted if self.n_contacted else 0.0
        raise KeyError(name)


def read_entry(ws) -> Tuple[Dict[Tuple[str, _dt.date], Day], List[str]]:
    """The entry tab as {(animal, date): Day}, and the things a person should
    look at in it. ``ws``: the tab opened for values."""
    header = [c.value for c in ws[1]]

    def col(name):
        for i, h in enumerate(header):
            if isinstance(h, str) and h.strip().lower() == name.lower():
                return i
        return None

    c_date, c_animal = col("Date"), col("Animal")
    c_phase, c_tray = col("Test_Phase"), col("Tray Type/Number")
    pellet_cols = [i for i, h in enumerate(header)
                   if (isinstance(h, int) or (isinstance(h, str) and h.strip().isdigit()))
                   and 1 <= int(h) <= PELLETS_PER_TRAY]
    if c_date is None or c_animal is None or len(pellet_cols) != PELLETS_PER_TRAY:
        raise ValueError("'%s' does not have the Date, Animal and 1-%d pellet columns"
                         % (ws.title, PELLETS_PER_TRAY))
    days: Dict[Tuple[str, _dt.date], Day] = OrderedDict()
    issues: List[str] = []
    unscored_rows: List[Tuple[Day, int, str]] = []
    for r, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        d, animal = _as_date(row[c_date]), row[c_animal]
        if d is None or _blank(animal):
            continue
        animal = str(animal).strip()
        day = days.setdefault((animal, d), Day(animal, d))
        day.rows += 1
        if day.phase is None and c_phase is not None and not _blank(row[c_phase]):
            day.phase = str(row[c_phase]).strip()
        tray = str(row[c_tray]).strip() if c_tray is not None and not _blank(row[c_tray]) else ""
        scores = [row[i] for i in pellet_cols]
        if all(_blank(s) for s in scores):
            unscored_rows.append((day, r, tray))
            continue
        day.trays += 1
        if tray:
            day.tray_letters.append(tray[0].upper())
        for i, s in zip(pellet_cols, scores):
            where = "%s, %s tray %s, pellet %s (cell %s)" % (
                animal, d.strftime("%Y-%m-%d"), tray or "?", header[i], make_ref(r, i + 1))
            if _blank(s):
                issues.append("%s has no score; it is counted as presented and as "
                              "nothing else. Type its score in %s" % (where, ws.title))
            elif s == 0:
                day.n_missed += 1
            elif s == 1:
                day.n_displaced += 1
            elif s == 2:
                day.n_retrieved += 1
            else:
                issues.append("%s holds %r, which is not a score (0, 1 or 2); it is "
                              "counted as presented and as nothing else. Correct it in %s"
                              % (where, s, ws.title))
    for day, r, tray in unscored_rows:
        if day.scored:
            issues.append("%s, %s: tray %s (row %d of %s) has no scores though the animal's "
                          "other trays that day do; the day is summarised over its %d scored "
                          "tray(s). Type the scores, or delete the row if the tray was not run"
                          % (day.animal, day.date.strftime("%Y-%m-%d"), tray or "?", r,
                             ws.title, day.trays))
    return days, issues


# ---------------------------------------------------------------------------
# the plan for one workbook
# ---------------------------------------------------------------------------

@dataclass
class Change:
    sheet: str
    ref: str
    old: object
    new: object               # number, text or date
    why: str
    style: Optional[str] = None
    restyle: bool = False     # an existing cell takes ``style`` too


@dataclass
class Plan:
    changes: List[Change] = field(default_factory=list)
    issues: List[str] = field(default_factory=list)      # for a person (FIX THESE)
    notes: List[str] = field(default_factory=list)       # for the log
    last_scored: Optional[_dt.date] = None
    widths: List[Tuple[str, int, int]] = field(default_factory=list)   # (sheet, column, like column)

    def add(self, sheet, ref, old, new, why, style=None, restyle=False):
        self.changes.append(Change(sheet, ref, old, new, why, style, restyle))


def _plan_long(ws_v, ws_f, raw: RawWorkbook, days, plan: Plan) -> None:
    """3c: one row per animal per day."""
    header = {}
    for c in range(1, ws_v.max_column + 1):
        h = ws_v.cell(1, c).value
        if isinstance(h, str) and h.strip() and h.strip() not in header:
            header[h.strip()] = c
    if "Date" not in header or "Animal" not in header:
        plan.notes.append("%s: no Date and Animal columns; left alone" % LONG_TAB)
        return
    targets = [(h, key, header[h]) for h, key in _LONG_COLUMNS.items() if h in header]
    rows: Dict[Tuple[str, _dt.date], int] = {}
    last_row = 1
    for r in range(2, ws_v.max_row + 1):
        d = _as_date(ws_v.cell(r, header["Date"]).value, serial_ok=True)
        a = ws_v.cell(r, header["Animal"]).value
        if d is None or _blank(a):
            continue
        last_row = r
        rows.setdefault((str(a).strip(), d), r)
    for (animal, d), day in days.items():
        if not day.scored:
            continue
        who = "%s %s" % (animal, d.strftime("%Y-%m-%d"))
        r = rows.get((animal, d))
        if r is None:
            last_row += 1
            r = last_row
            above = r - 1
            plan.add(LONG_TAB, make_ref(r, header["Date"]), None, d, "%s: new row" % who,
                     raw.cell_style(LONG_TAB, make_ref(above, header["Date"])))
            plan.add(LONG_TAB, make_ref(r, header["Animal"]), None, animal, "%s: new row" % who,
                     raw.cell_style(LONG_TAB, make_ref(above, header["Animal"])))
            if "Test_Phase" in header and day.phase:
                plan.add(LONG_TAB, make_ref(r, header["Test_Phase"]), None, day.phase,
                         "%s: new row" % who,
                         raw.cell_style(LONG_TAB, make_ref(above, header["Test_Phase"])))
            for h, key, c in targets:
                plan.add(LONG_TAB, make_ref(r, c), None, _clean(day.measure(key)),
                         "%s %s: new row" % (who, h),
                         raw.cell_style(LONG_TAB, make_ref(above, c)))
            continue
        for h, key, c in targets:
            want = _clean(day.measure(key))
            have = ws_v.cell(r, c).value
            ref = make_ref(r, c)
            if _same(have, want):
                continue
            f = ws_f.cell(r, c).value
            if isinstance(f, str) and f.startswith("="):
                plan.issues.append("%s!%s holds a formula where %s's %s belongs (%s from the "
                                   "scores); it was left as it is" % (LONG_TAB, ref, who, h, _show(want)))
                continue
            plan.add(LONG_TAB, ref, have, want,
                     "%s %s: %s" % (who, h, "filled" if _blank(have) else "was %s" % _show(have)))


@dataclass
class _Block:
    title: Optional[str]
    title_row: Optional[int]
    date_row: int
    tp_row: Optional[int] = None
    tray_row: Optional[int] = None
    animal_rows: Dict[str, int] = field(default_factory=OrderedDict)
    measure: Optional[str] = None
    scale: float = 1.0
    cols: Dict[int, _dt.date] = field(default_factory=OrderedDict)   # every date header cell


def _parse_grid(ws_v, animals) -> List[_Block]:
    blocks: List[_Block] = []
    title, title_row, tp_row = None, None, None
    open_block: Optional[_Block] = None
    closed = True
    for r in range(1, ws_v.max_row + 1):
        a = ws_v.cell(r, 1).value
        a = a.strip() if isinstance(a, str) else a
        if a == "Date":
            open_block = _Block(title, title_row, r, tp_row)
            for c in range(2, ws_v.max_column + 1):
                d = _as_date(ws_v.cell(r, c).value, serial_ok=True)
                if d is not None:
                    open_block.cols[c] = d
            blocks.append(open_block)
            closed = False
            title, title_row, tp_row = None, None, None
        elif a == "Timepoint":
            tp_row = r
        elif isinstance(a, str) and a.lower().startswith("tray type"):
            if open_block is not None and not open_block.animal_rows:
                open_block.tray_row = r
        elif a == "Subject" or _blank(a):
            continue
        elif a in animals:
            if open_block is not None and not closed and a not in open_block.animal_rows:
                open_block.animal_rows[a] = r
        else:
            # Any other text in column A: after a block's animals it ends the
            # block (an "Average" row, another table); otherwise it is the
            # title of the block that follows.
            if open_block is not None and open_block.animal_rows:
                closed = True
            if title_measure(a) is not None or closed:
                title, title_row = a, r
    return [b for b in blocks if b.animal_rows]


def _first_cols(block: _Block) -> Dict[_dt.date, int]:
    """date -> the leftmost column that carries it."""
    out: Dict[_dt.date, int] = {}
    for c in sorted(block.cols):
        out.setdefault(block.cols[c], c)
    return out


def _judge_block(block: _Block, ws_v, days) -> Counter:
    """Set the block's measure and scale from its title and its numbers."""
    hits: Counter = Counter()
    as_percent = as_fraction = compared = 0
    first = _first_cols(block)
    for animal, r in block.animal_rows.items():
        for d, c in first.items():
            day = days.get((animal, d))
            v = ws_v.cell(r, c).value
            if day is None or not day.scored or not _is_number(v):
                continue
            compared += 1
            for m in _CANONICAL_TITLE:
                t = day.measure(m)
                if abs(v - t) < 0.01 or abs(v * 100 - t) < 0.01:
                    hits[m] += 1
    titled = title_measure(block.title)
    block.measure = titled
    if hits:
        best, n_best = hits.most_common(1)[0]
        if (best != titled and compared >= 20 and n_best >= 0.8 * compared
                and hits.get(titled, 0) < 0.5 * compared):
            block.measure = best
    if block.measure:
        for animal, r in block.animal_rows.items():
            for d, c in first.items():
                day = days.get((animal, d))
                v = ws_v.cell(r, c).value
                if day is None or not day.scored or not _is_number(v):
                    continue
                t = day.measure(block.measure)
                if t == 0:
                    continue
                if abs(v - t) < 0.01:
                    as_percent += 1
                elif abs(v * 100 - t) < 0.01:
                    as_fraction += 1
        block.scale = 0.01 if as_fraction > as_percent else 1.0
    return hits


def _tray_words(block: _Block, ws_v, days) -> Dict[str, str]:
    """What the grid calls each tray letter ('P' -> 'Pillar'), learned from
    the columns it already has."""
    seen: Dict[str, Counter] = {}
    if block.tray_row is None:
        return {}
    for c, d in block.cols.items():
        word = ws_v.cell(block.tray_row, c).value
        if _blank(word):
            continue
        letters = Counter(l for (a, dd), day in days.items() if dd == d for l in day.tray_letters)
        if letters:
            seen.setdefault(letters.most_common(1)[0][0], Counter())[str(word).strip()] += 1
    return {letter: words.most_common(1)[0][0] for letter, words in seen.items()}


def _plan_grid(ws_v, ws_f, raw: RawWorkbook, days, plan: Plan) -> None:
    animals = {a for a, _ in days}
    blocks = _parse_grid(ws_v, animals)
    if not blocks:
        plan.notes.append("%s: no block of animals under a Date row; left alone" % GRID_TAB)
        return
    ref_block = blocks[0]
    scored_dates = sorted({d for (a, d), day in days.items() if day.scored})
    entry_dates = {d for (a, d) in days}

    # Values that are planned for header cells, so later steps see them.
    planned: Dict[Tuple[int, int], object] = {}

    def val(r, c):
        return planned.get((r, c), ws_v.cell(r, c).value)

    def style(r, c):
        return raw.cell_style(GRID_TAB, make_ref(r, c))

    def is_formula(r, c):
        f = ws_f.cell(r, c).value
        return isinstance(f, str) and f.startswith("=")

    def put(r, c, new, why, style_from=None):
        old = ws_v.cell(r, c).value
        if is_formula(r, c):
            plan.issues.append("%s!%s holds a formula where %s belongs; it was left as it is"
                               % (GRID_TAB, make_ref(r, c), why))
            return
        planned[(r, c)] = new
        plan.add(GRID_TAB, make_ref(r, c), old, new, why,
                 style(r, style_from) if style_from else None)

    # Rule 6: one calendar. A later block whose dates mostly sit in the
    # reference block's columns is brought in step with it.
    synced = [ref_block]
    for b in blocks[1:]:
        agree = sum(1 for c, d in ref_block.cols.items() if b.cols.get(c) == d)
        if agree * 2 < len(ref_block.cols):
            plan.notes.append("%s: the block '%s' (row %d) does not share the first block's "
                              "columns; its dates were left as they are" % (GRID_TAB, b.title, b.date_row))
            continue
        synced.append(b)
        for c, d in ref_block.cols.items():
            if b.cols.get(c) != d:
                put(b.date_row, c, d, "the date of column %s in block '%s' (the first block has %s)"
                    % (col_letters(c), b.title, d.strftime("%Y-%m-%d")), style_from=None)
                # A column re-dated here takes the first block's labels too.
                for src, dst in ((ref_block.tp_row, b.tp_row), (ref_block.tray_row, b.tray_row)):
                    if src and dst and not _blank(ws_v.cell(src, c).value) \
                            and ws_v.cell(dst, c).value != ws_v.cell(src, c).value:
                        put(dst, c, ws_v.cell(src, c).value,
                            "the label of column %s in block '%s'" % (col_letters(c), b.title))
                b.cols[c] = d
        for c in [c for c in b.cols if c not in ref_block.cols]:
            del b.cols[c]

    # Measures and scales, before any column moves.
    for b in blocks:
        hits = _judge_block(b, ws_v, days)
        titled = title_measure(b.title)
        if b.measure is None:
            plan.notes.append("%s: the block titled %r (row %d) names no known measure; left alone"
                              % (GRID_TAB, b.title, b.date_row))
        elif b.measure != titled:
            new_title = _CANONICAL_TITLE[b.measure]
            plan.notes.append("%s: the block titled %r holds %s (%d of its numbers; %d are %s): "
                              "treated as %s and retitled" % (
                                  GRID_TAB, b.title, b.measure, hits[b.measure],
                                  hits.get(titled, 0), titled, b.measure))
            old_title = str(b.title).strip()
            for r in range(b.title_row or b.date_row, b.date_row + 1):
                for c in range(1, ws_v.max_column + 1):
                    v = ws_v.cell(r, c).value
                    if isinstance(v, str) and v.strip().lower() == old_title.lower():
                        new = new_title.upper() if v.strip().isupper() else new_title
                        put(r, c, new, "the title of the block that holds %s" % b.measure)

    # Rule 4: a scored day with no column.
    def column_is_empty(c):
        return all(_blank(ws_v.cell(r, c).value) for b in blocks for r in b.animal_rows.values())

    def column_is_free(c):
        for b in blocks:
            top = b.title_row or b.tp_row or b.date_row
            bottom = max(b.animal_rows.values())
            if any(not _blank(val(r, c)) for r in range(top, bottom + 1)):
                return False
        return True

    words = _tray_words(ref_block, ws_v, days)

    def labels_for(d):
        phases = Counter(day.phase for (a, dd), day in days.items() if dd == d and day.phase)
        letters = Counter(l for (a, dd), day in days.items() if dd == d for l in day.tray_letters)
        phase = phases.most_common(1)[0][0] if phases else None
        letter = letters.most_common(1)[0][0] if letters else None
        return phase, (words.get(letter, letter) if letter else None)

    def date_style(b, c):
        """The style for a date written into column c of a block's Date row:
        the cell's own, else that of the nearest styled cell of the row (a
        date without a date format shows as a bare number)."""
        own = style(b.date_row, c)
        if own:
            return own
        for step in range(1, ws_v.max_column + 1):
            for cc in (c - step, c + step):
                if cc >= 2 and style(b.date_row, cc):
                    return style(b.date_row, cc)
        return None

    def set_date(c, d, why, like_col=None):
        for b in synced:
            if is_formula(b.date_row, c):
                plan.issues.append("%s!%s holds a formula where %s belongs; it was left as it is"
                                   % (GRID_TAB, make_ref(b.date_row, c), why))
                continue
            planned[(b.date_row, c)] = d
            plan.add(GRID_TAB, make_ref(b.date_row, c), ws_v.cell(b.date_row, c).value, d, why,
                     date_style(b, c))
            b.cols[c] = d

    def prepared_undated_column(d):
        """A column laid out ahead of time for a day like d: right of the last
        dated column, labelled, without a date and without values."""
        letters = Counter(l for (a, dd), day in days.items() if dd == d for l in day.tray_letters)
        letter = letters.most_common(1)[0][0] if letters else None
        start = max(ref_block.cols) + 1 if ref_block.cols else 2
        for c in range(start, ws_v.max_column + 1):
            if not _blank(val(ref_block.date_row, c)) or not column_is_empty(c):
                continue
            tp = val(ref_block.tp_row, c) if ref_block.tp_row else None
            tray = val(ref_block.tray_row, c) if ref_block.tray_row else None
            if _blank(tp) and _blank(tray):
                continue
            if ref_block.tray_row and letter and not _blank(tray) \
                    and not str(tray).strip().upper().startswith(letter):
                continue
            return c
        return None

    def append_column(d):
        c = prepared_undated_column(d)
        if c is not None:
            set_date(c, d, "the date of the prepared column %s" % col_letters(c))
            plan.notes.append("%s: prepared column %s dated %s" % (
                GRID_TAB, col_letters(c), d.strftime("%Y-%m-%d")))
            return
        if not ref_block.cols:
            plan.issues.append("%s has no dated column and none laid out ahead for %s, so the "
                               "day's summaries have no place in the grid. Put the first date "
                               "in the Date row; later days follow by themselves"
                               % (GRID_TAB, d.strftime("%Y-%m-%d")))
            return
        last = max(ref_block.cols)
        gap = 1
        ordered = sorted(ref_block.cols)
        for left, right in zip(reversed(ordered[:-1]), reversed(ordered[1:])):
            if ref_block.cols[left].isocalendar()[:2] != ref_block.cols[right].isocalendar()[:2]:
                gap = right - left - 1
                break
        same_week = ref_block.cols[last].isocalendar()[:2] == d.isocalendar()[:2]
        c = last + 1 + (0 if same_week else gap)
        while not column_is_free(c):
            c += 1
        phase, tray_word = labels_for(d)
        why = "a new column for %s" % d.strftime("%Y-%m-%d")
        set_date(c, d, why, last)
        plan.widths.append((GRID_TAB, c, last))
        for b in synced:
            if b.tp_row and phase:
                put(b.tp_row, c, phase, why + " (timepoint)", style_from=last)
            if b.tray_row and tray_word:
                put(b.tray_row, c, tray_word, why + " (tray type)", style_from=last)
        plan.notes.append("%s: column %s added for %s" % (GRID_TAB, col_letters(c), d.strftime("%Y-%m-%d")))

    for d in scored_dates:
        if d in ref_block.cols.values():
            continue
        earlier = [c for c, dd in ref_block.cols.items() if dd < d]
        later_right = sorted(c for c, dd in ref_block.cols.items()
                             if earlier and c > max(earlier))
        if not earlier or not later_right:
            append_column(d)
            continue
        if not all(column_is_empty(c) for c in later_right[:1]):
            append_column(d)
            plan.issues.append("%s: %s was scored after later days were already in the grid, so "
                               "its column sits at the end, out of order. Move it by hand if the "
                               "order matters" % (GRID_TAB, d.strftime("%Y-%m-%d")))
            continue
        # Move the prepared, still empty days along, as far as they are days
        # the entry tab really has.
        carry: Optional[_dt.date] = d
        prev_col = max(earlier)
        for c in later_right:
            if not column_is_empty(c):
                break
            was = ref_block.cols[c]
            set_date(c, carry, "column %s re-dated from %s: %s was scored and had no column"
                     % (col_letters(c), was.strftime("%Y-%m-%d"), d.strftime("%Y-%m-%d")), prev_col)
            plan.notes.append("%s: column %s re-dated %s -> %s" % (
                GRID_TAB, col_letters(c), was.strftime("%Y-%m-%d"), carry.strftime("%Y-%m-%d")))
            prev_col = c
            if was in entry_dates and was not in ref_block.cols.values():
                carry = was
            else:
                if was not in entry_dates:
                    plan.notes.append("%s: %s was a prepared column for a day the entry tab does "
                                      "not have; dropped" % (GRID_TAB, was.strftime("%Y-%m-%d")))
                carry = None
                break
        if carry is not None:
            append_column(carry)

    # Rules 1, 5, 7, 8: the values.
    for b in blocks:
        if b.measure is None:
            continue
        first = _first_cols(b)
        for animal, r in b.animal_rows.items():
            for d, c in first.items():
                day = days.get((animal, d))
                have = ws_v.cell(r, c).value
                ref = make_ref(r, c)
                who = "%s %s %s" % (animal, d.strftime("%Y-%m-%d"), b.measure)
                if day is None or not day.scored:
                    if _is_number(have) and d in entry_dates:
                        plan.issues.append("%s!%s holds %s for %s on %s, but the animal has no "
                                           "scores that day in %s. Remove it, or enter the scores"
                                           % (GRID_TAB, ref, _show(have), animal,
                                              d.strftime("%Y-%m-%d"), ENTRY_TAB))
                    continue
                want = _clean(day.measure(b.measure) * b.scale)
                if _same(have, want):
                    continue
                if is_formula(r, c):
                    plan.issues.append("%s!%s holds a formula where %s belongs (%s from the "
                                       "scores); it was left as it is" % (GRID_TAB, ref, who, _show(want)))
                    continue
                # The look of the row's values so far. WHY: a column prepared
                # in advance can carry a leftover number format (a percent
                # format turns 31.25 into "3125.0%"); a pasted value never did,
                # so the cell takes the format of the nearest day already
                # filled in its row.
                filled_left = [cc for cc in b.cols if cc < c and _is_number(ws_v.cell(r, cc).value)]
                if filled_left:
                    plan.add(GRID_TAB, ref, have, want,
                             "%s: %s" % (who, "filled" if _blank(have) else "was %s" % _show(have)),
                             style(r, max(filled_left)), restyle=True)
                else:
                    plan.add(GRID_TAB, ref, have, want,
                             "%s: %s" % (who, "filled" if _blank(have) else "was %s" % _show(have)))


def plan_workbook(data: bytes) -> Plan:
    """Work out every cell to write in one workbook. Changes nothing."""
    import openpyxl
    wb_v = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    wb_f = openpyxl.load_workbook(io.BytesIO(data), data_only=False)
    plan = Plan()
    if ENTRY_TAB not in wb_v.sheetnames:
        plan.notes.append("no %s tab: nothing to summarise" % ENTRY_TAB)
        return plan
    days, issues = read_entry(wb_v[ENTRY_TAB])
    plan.issues += issues
    scored = [d for (a, d), day in days.items() if day.scored]
    plan.last_scored = max(scored) if scored else None
    raw = RawWorkbook(data)
    if LONG_TAB in wb_v.sheetnames:
        _plan_long(wb_v[LONG_TAB], wb_f[LONG_TAB], raw, days, plan)
    if GRID_TAB in wb_v.sheetnames:
        _plan_grid(wb_v[GRID_TAB], wb_f[GRID_TAB], raw, days, plan)
    return plan


# ---------------------------------------------------------------------------
# building and checking the new file
# ---------------------------------------------------------------------------

def build(data: bytes, plan: Plan) -> bytes:
    """The workbook with the plan's cells written."""
    raw = RawWorkbook(data)
    by_sheet: Dict[str, Dict[str, Write]] = {}
    for ch in plan.changes:
        value = _serial(ch.new) if isinstance(ch.new, _dt.date) else ch.new
        by_sheet.setdefault(ch.sheet, {})[ch.ref] = Write(value, ch.style, ch.restyle)
    for sheet, writes in by_sheet.items():
        refused = raw.set_cells(sheet, writes)
        if refused:
            raise RuntimeError("cells holding a formula were about to be written: %s!%s"
                               % (sheet, ", ".join(refused)))
    for sheet, col, like in plan.widths:
        raw.match_column_width(sheet, col, like)
    raw.force_recalculation()
    return raw.to_bytes()


def _cells(data: bytes, data_only: bool) -> Dict[Tuple[str, str], object]:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=data_only)
    out = {}
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for c in row:
                if c.value is not None:
                    v = c.value
                    # An array or table formula comes back as an object: compare its text.
                    if hasattr(v, "text"):
                        v = (type(v).__name__, getattr(v, "ref", None), v.text)
                    out[(ws.title, c.coordinate)] = v
    return out


def _matches(got, want) -> bool:
    if isinstance(want, _dt.date):
        return _as_date(got, serial_ok=True) == want
    if _is_number(want):
        return _is_number(got) and abs(got - want) < 1e-9
    return got == want


def check(before: bytes, after: bytes, plan: Plan) -> List[str]:
    """Compare the two files cell by cell. Returns what is wrong (empty =
    exactly the planned cells changed, each to its planned value, and every
    formula still carries its calculated result)."""
    wrong: List[str] = []
    expected = {(ch.sheet, ch.ref): ch.new for ch in plan.changes}
    for data_only in (False, True):
        a, b = _cells(before, data_only), _cells(after, data_only)
        kind = "calculated values" if data_only else "contents"
        for key in set(a) | set(b):
            if key in expected:
                if not _matches(b.get(key), expected[key]):
                    wrong.append("%s!%s (%s): planned %s, the new file has %s"
                                 % (key[0], key[1], kind, _show(expected[key]), _show(b.get(key))))
            elif a.get(key) != b.get(key):
                wrong.append("%s!%s (%s) changed though it was not planned: %s -> %s"
                             % (key[0], key[1], kind, _show(a.get(key)), _show(b.get(key))))
            if len(wrong) > 20:
                return wrong
    return wrong


# ---------------------------------------------------------------------------
# the ledger
# ---------------------------------------------------------------------------

def _ledger() -> Path:
    if LEDGER is not None:
        return Path(LEDGER)
    from ..config import require
    return require("mousedb_root") / "logs" / "summary_fills.jsonl"


def read_ledger() -> List[dict]:
    p = _ledger()
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _record(entry: dict) -> None:
    p = _ledger()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=True) + "\n")


def last_results() -> Dict[str, dict]:
    """{cohort id: its newest ledger entry that was not a dry run}."""
    out: Dict[str, dict] = {}
    for e in read_ledger():
        if e.get("cohort_id") and not e.get("dry_run"):
            out[e["cohort_id"]] = e
    return out


def attention_items(cohort_ids: Optional[List[str]] = None) -> List[dict]:
    """What the last fill of each cohort wants a person to look at, as
    attention items ({cohort_id, source, says})."""
    out = []
    for cid, e in sorted(last_results().items()):
        if cohort_ids is not None and cid not in cohort_ids:
            continue
        for says in e.get("issues") or []:
            out.append({"cohort_id": cid, "source": "summary fill", "says": says})
        if e.get("status") == "failed":
            out.append({"cohort_id": cid, "source": "summary fill", "says": (
                "The day summaries of %s could not be filled (%s): %s"
                % (cid, e.get("when", "?"), e.get("reason") or "no reason recorded"))})
        if e.get("status") == "skipped" and (e.get("skipped_in_a_row") or 0) >= 2:
            out.append({"cohort_id": cid, "source": "summary fill", "says": (
                "The day summaries of %s have not been filled for %d runs in a row: %s. "
                "Close the workbook overnight so the fill can run"
                % (cid, e["skipped_in_a_row"], e.get("reason") or "the workbook was in use"))})
    return out


# ---------------------------------------------------------------------------
# one workbook, start to finish
# ---------------------------------------------------------------------------

def _versions_dir() -> Optional[Path]:
    from ..config import get
    v = get("sheet_versions_dir")
    return Path(v) if v else None


def _busy_reason(path: Path, now: _dt.datetime) -> Optional[str]:
    lock = path.with_name("~$" + path.name)
    if lock.exists():
        from ..file_holders import holders
        who = holders(path)
        return "it is open in Excel on this computer%s" % (" (%s)" % ", ".join(who) if who else "")
    age = now - _dt.datetime.fromtimestamp(path.stat().st_mtime)
    if age < _dt.timedelta(minutes=QUIET_MINUTES):
        return "it was changed %d minute(s) ago, so someone may be working in it" % (
            age.total_seconds() // 60)
    return None


def _keep_version(path: Path, data: bytes, versions: Path, now: _dt.datetime) -> Path:
    versions.mkdir(parents=True, exist_ok=True)
    kept = versions / ("%s__before_fill_%s%s" % (path.stem, now.strftime("%Y%m%d_%H%M%S"), path.suffix))
    kept.write_bytes(data)
    if kept.read_bytes() != data:
        raise IOError("the copy of the version before the fill did not read back the same: %s" % kept)
    mine = sorted(versions.glob("%s__before_fill_*%s" % (path.stem, path.suffix)))
    for old in mine[:-VERSIONS_KEPT]:
        old.unlink()
    return kept


def fill_workbook(path: Path, cohort_id: str, dry_run: bool = False, force: bool = False,
                  out_dir: Optional[Path] = None, now: Optional[_dt.datetime] = None,
                  active_days: Optional[int] = None, say=print) -> dict:
    """Fill one workbook. Returns the ledger entry (also written, unless a dry
    run). ``out_dir``: write the filled workbook there and leave the live
    one alone. ``force``: do not skip a workbook that changed recently."""
    from ..file_holders import readable_workbook
    now = now or _dt.datetime.now()
    path = Path(path)
    entry = {"cohort_id": cohort_id, "file": path.name, "when": now.strftime("%Y-%m-%d %H:%M"),
             "dry_run": bool(dry_run or out_dir), "status": None, "reason": None,
             "written": 0, "issues": [], "notes": []}

    def done(status, reason=None):
        entry["status"], entry["reason"] = status, reason
        if status == "skipped":
            prev = last_results().get(cohort_id) or {}
            entry["skipped_in_a_row"] = (prev.get("skipped_in_a_row") or 0) + 1 \
                if prev.get("status") == "skipped" else 1
        if not entry["dry_run"]:
            _record(entry)
        return entry

    try:
        src = readable_workbook(path)
        before = src.getvalue() if isinstance(src, io.BytesIO) else Path(src).read_bytes()
        plan = plan_workbook(before)
    except Exception as e:
        say("  [FAIL] %s: could not be read: %s: %s" % (path.name, type(e).__name__, e))
        return done("failed", "%s: %s" % (type(e).__name__, e))
    entry["issues"], entry["notes"] = plan.issues, plan.notes
    if active_days is not None and (plan.last_scored is None or
                                    (now.date() - plan.last_scored).days > active_days):
        entry["issues"] = []
        say("  %s: no scored day in the last %d days (last: %s) -- not an active cohort, left alone"
            % (path.name, active_days, plan.last_scored or "none"))
        entry["dry_run"] = True          # nothing to record for a cohort that is not in play
        return done("inactive")
    for n in plan.notes:
        say("  note: %s" % n)
    for ch in plan.changes:
        say("  %s!%-6s %-8s -> %-10s %s" % (ch.sheet, ch.ref, _show(ch.old), _show(ch.new), ch.why))
    for i in plan.issues:
        say("  for a person: %s" % i)
    if not plan.changes:
        say("  %s: up to date, nothing to write" % path.name)
        return done("up to date")
    entry["written"] = len(plan.changes)
    try:
        after = build(before, plan)
        wrong = check(before, after, plan)
    except Exception as e:
        say("  [FAIL] %s: the filled workbook could not be built: %s: %s" % (path.name, type(e).__name__, e))
        return done("failed", "%s: %s" % (type(e).__name__, e))
    if wrong:
        say("  [FAIL] %s: the filled workbook did not pass its check, nothing written:" % path.name)
        for w in wrong:
            say("         %s" % w)
        return done("failed", "check failed: %s" % wrong[0])
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / path.name).write_bytes(after)
        say("  %s: %d cell(s); filled copy written to %s" % (path.name, len(plan.changes), out_dir))
        return done("copy written")
    if dry_run:
        say("  %s: %d cell(s) would be written (dry run)" % (path.name, len(plan.changes)))
        return done("dry run")
    if not force:
        busy = _busy_reason(path, _dt.datetime.now())
        if busy:
            say("  %s: left for the next run: %s" % (path.name, busy))
            return done("skipped", busy)
    versions = _versions_dir()
    if versions is None:
        why = ("the setting sheet_versions_dir is not set, so the version from before the fill "
               "has nowhere to go; nothing was written")
        say("  [FAIL] %s: %s" % (path.name, why))
        return done("failed", why)
    try:
        if path.read_bytes() != before:
            why = "it changed while the fill was being worked out"
            say("  %s: left for the next run: %s" % (path.name, why))
            return done("skipped", why)
        kept = _keep_version(path, before, versions, now)
        try:
            path.write_bytes(after)
            if path.read_bytes() != after:
                raise IOError("the workbook did not read back as written")
        except Exception:
            path.write_bytes(before)             # put the old version back
            raise
    except PermissionError as e:
        why = "it could not be written (in use): %s" % e
        say("  %s: left for the next run: %s" % (path.name, why))
        return done("skipped", why)
    except Exception as e:
        say("  [FAIL] %s: %s: %s" % (path.name, type(e).__name__, e))
        return done("failed", "%s: %s" % (type(e).__name__, e))
    entry["version_kept"] = str(kept)
    say("  %s: %d cell(s) written; the version before is %s" % (path.name, len(plan.changes), kept.name))
    return done("filled")


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="mousedb-fill-summaries",
        description="Fill each active tracking sheet's day summaries (3c_Manual_Summary and "
                    "3f_Summary_Values) from its pellet scores (3b_Manual_Tray).")
    ap.add_argument("--cohort", action="append", metavar="ID",
                    help="only this cohort (may be given more than once); a named cohort is "
                         "filled even if it has no recent scores")
    ap.add_argument("--file", metavar="XLSX",
                    help="fill this one workbook, wherever it is (use with --out or --dry-run "
                         "to try a copy)")
    ap.add_argument("--dry-run", action="store_true",
                    help="list every cell that would be written and change nothing")
    ap.add_argument("--out", metavar="FOLDER",
                    help="write the filled workbooks into this folder and leave the live ones alone")
    ap.add_argument("--active-days", type=int, default=21, metavar="N",
                    help="a cohort is active if it has a scored day in the last N days (default 21)")
    ap.add_argument("--force", action="store_true",
                    help="do not skip a workbook that changed in the last %d minutes" % QUIET_MINUTES)
    args = ap.parse_args(argv)

    from ..cohort_sheets import available_cohorts, cohort_sheets_dir, find_cohort_sheet
    jobs: List[Tuple[str, Path, Optional[int]]] = []
    if args.file:
        p = Path(args.file)
        if not p.is_file():
            print("[FAIL] no such file: %s" % p)
            return 1
        from ..cohort_sheets import _sheet_cohort
        jobs.append((_sheet_cohort(p.name) or p.stem, p, None))
    else:
        if cohort_sheets_dir() is None:
            print("[FAIL] the tracking-sheet folder is not set (mousedb cohort-sheets --set)")
            return 1
        wanted = args.cohort or available_cohorts()
        for cid in wanted:
            p = find_cohort_sheet(cid)
            if p is None:
                print("[FAIL] %s: no tracking sheet found" % cid)
                return 1
            jobs.append((cid, p, None if args.cohort else args.active_days))

    results = []
    for cid, p, active in jobs:
        print("%s (%s)" % (cid, p.name))
        results.append(fill_workbook(p, cid, dry_run=args.dry_run, force=args.force,
                                     out_dir=Path(args.out) if args.out else None,
                                     active_days=active))
    counts = Counter(r["status"] for r in results)
    print("Summaries: %s" % ", ".join("%d %s" % (n, s) for s, n in sorted(counts.items())))

    if not (args.dry_run or args.out or args.file):
        # The FIX THESE file lists what this run found for a person.
        try:
            from ..attention import failure_line, write_all_fix_these
            for key, what in write_all_fix_these(cohort_sheets_dir(), available_cohorts()).items():
                if str(what).startswith("FAILED"):
                    print(failure_line(key, what))
        except Exception as e:
            print("[!] the FIX THESE file was not brought up to date: %s: %s" % (type(e).__name__, e))
    return 1 if counts.get("failed") else 0


if __name__ == "__main__":
    sys.exit(main())
