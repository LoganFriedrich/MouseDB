"""Tracking-sheet status and import, with a memory of what was imported when.

WHY THIS EXISTS
---------------
Tracking spreadsheets are filled in "eventually" and the database is
only as current as the last import. Without a record of when a
sheet was last imported, a comparison with when the sheet was last
edited, and a report of imports that failed, a failed import would roll back in
silence. This module is the one place that knows,
per cohort:

  * which file IS the sheet (all candidates listed; a person can pin one),
  * when it was last edited,
  * when it was last imported, by what, with what result,
  * therefore whether it NEEDS importing, and whether the last try failed.

Every import goes through ``import_cohorts`` (or, for one named workbook,
``import_sheet_file``) and is appended to the ledger
(``<mousedb_root>/logs/sheet_imports.jsonl``) -- success or failure, with the
error text and the warnings -- so the GUI and the scheduled job read the same
history. These routes land here: this module's own command, the Tracking
Sheets tab, the scheduled snapshot refresh, ``mousedb import --all`` /
``--file`` and the "Update the database" button. Until 2026-10 the last
three went straight to the importer, so their errors and warnings were
thrown away, nothing was recorded, they did not wait for the cross-task
database lock, and the command reported success whatever happened.
The cohort-setup tab's buttons (mousedb.gui.app) come through here too:
Import is import_sheet_file with triggered_by "gui_cohort_setup"; Replace runs
its own delete-and-reimport (it must undo both together) and then
after_gui_replace, which copies the animal details and does the after-import
step below, and its ledger line carries "mode": "replace". Both used to
call the importer and write a ledger line only: the animal details,
the hand-scores file and the FIX THESE file stayed as the previous import
left them until the next scheduled one.

After every import that writes, whatever the route, ONE step (_after_import)
rewrites the hand-scores file the reaching pipeline reads and the FIX THESE
file beside the cohort sheets (all cohorts, one sheet). It runs after the ledger lines are written
(both read the ledger) and never raises: a failure is reported in the result.

One cohort's import is two steps on one workbook: the importer (the sheet's
tables: animals, weights, scores, surgeries ...), then animal_records (each
animal's details copied column for column, REPLACING the cohort's previous
copy of each tab it read -- see mousedb.animal_records for the tabs it leaves
as they were). The second runs only when the first SAVED. The importer saves a
workbook whole or not at all -- an import that records an error undoes the
whole workbook -- and until 2026-10 the animal details were replaced anyway,
so after a failed import they described a workbook the rest of the database
did not hold. Now that cohort's ledger line carries
"animal_records_left_unchanged" (why they were left as they were), and the
console prints it under the cohort's FAIL line. A dry run says what a real
run would do.

A dry run reads everything and writes nothing -- not the database and not
the ledger (the ledger is the history of what reached the database).

CLI (the GUI in MouseReach calls these with --json):
    mousedb-sheets status [--json]
    mousedb-sheets import [--cohort CNT_05 ...] [--dry-run] [--json]
        prints one line per cohort (OK/FAIL, what landed, how many warnings,
        the first few of them) and a closing summary line; exits 1 if any
        cohort failed or nothing could be imported at all
    mousedb-sheets pin PROJA_05 "<that cohort's workbook file name>"
        a file cohort_sheets will not accept as that cohort's sheet (another
        cohort's, a "Copy of ...", a name not in the folder), or another
        project's cohort id, is refused in one line, exit 1, nothing recorded
    mousedb-sheets unpin CNT_05
    mousedb-sheets set-dir "<folder>"      # where the tracking sheets live
        the folder may be the sheets' own or a PARENT: one folder below it
        holding sheets is used; several print a pick list (cohort count,
        newest edit) and exit 1 with nothing saved. Refused (exit 1, setting
        unchanged) for a folder that does not exist, holds no tracking sheet
        here or below, or is a snapshot/archive/trash folder; a folder typed
        relative to where you stand is recorded in full. --machine records it
        for every login on this computer instead of only yours

A workbook named directly (``mousedb import --file``, import_sheet_file) is
refused, not imported, when the folder route would never read it: a copy
inside a snapshot or archive folder, or a name the naming rule refuses (see
refuse_sheet_file for why).

ASCII-only console output (Windows cp1252 consoles cannot print Unicode).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import DEFAULT_LOG_PATH
from . import cohort_sheets as _cs
from .attention import FIX_THESE_FILE, failure_line
from .config import ConfigError
from .cohort_sheets import (
    CONFIG_PATH, available_cohorts, cohort_sheet_candidates, cohort_sheets_dir,
    find_cohort_sheet, is_stale_source, pin_cohort_sheet, pinned_sheet,
    set_cohort_sheets_dir,
)

# Override hook (tests point it at a temp file); None = the configured logs folder.
LEDGER = None

# Whether an import that wrote rewrites the hand-scores file afterwards
# (hand_scores_file). The test suite turns it off (tests/conftest.py): the
# file's location comes from this machine's configuration, which a unit test
# must never write into.
WRITE_HAND_SCORES = True

# Whether an import that wrote rewrites the FIX THESE file beside the cohort
# sheets (attention.write_all_fix_these). Off in the test suite for the same
# reason: the sheets folder is this machine's configuration.
WRITE_FIX_THESE = True

# Whether an import that wrote rewrites the list of hand-scored sessions with
# no video (missing_videos.write_list_quietly, under <mousedb_root>/exports/).
# Off in the test suite for the same reason as the two above.
WRITE_MISSING_VIDEOS = True

# Which projects' workbooks the tracking-sheet folder holds, and what each is
# called, is the lab's configuration (mousedb.sheet_projects). Every cohort
# found there has the id <PROJECT>_NN, read from its workbook's name. A cohort a
# person ASKS for is matched against those ids and never re-labelled into one:
# until 2026-10 every request was rewritten as one project's cohort from its
# last number, so asking for another project's cohort 01 -- or for an animal id
# such as PROJA_05_01 -- silently imported that project's cohort-01 sheet.

# A requested cohort: letters, an optional underscore, one or two digits
# (PROJA_05, proja05). Anything longer -- an animal id, a typo -- is refused by
# name rather than having its trailing number reinterpreted as a cohort.
_REQUESTED_COHORT_RE = re.compile(r"^([A-Za-z]+)_?(\d{1,2})$")

# Most warnings kept per cohort in the LEDGER (the returned result keeps them
# all). WHY a cap: the ledger gains a line per cohort on every run, forever,
# and one workbook can raise hundreds of warnings. The full count is stored
# beside the list (warning_count) and the cut is announced inside it, so a
# shortened list never reads as "that was all of them".
LEDGER_WARNINGS_KEPT = 50


def _ledger() -> Path:
    """The import ledger lives in the configured logs folder."""
    if LEDGER is not None:
        return Path(LEDGER)
    from .config import require
    return (DEFAULT_LOG_PATH or (require("mousedb_root") / "logs")) / "sheet_imports.jsonl"


# ---------------------------------------------------------------------------
# ledger
# ---------------------------------------------------------------------------

def _read_ledger() -> List[dict]:
    if not _ledger().is_file():
        return []
    out = []
    for line in _ledger().read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def _append_ledger(entry: dict) -> None:
    _ledger().parent.mkdir(parents=True, exist_ok=True)
    with _ledger().open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def _for_ledger(entry: dict) -> dict:
    """The copy of a cohort's outcome that goes in the ledger: warnings cut to
    LEDGER_WARNINGS_KEPT, closed by a line saying how many more there were and
    how to see them all (see LEDGER_WARNINGS_KEPT for why there is a cut)."""
    warnings = list(entry.get("warnings") or [])
    if len(warnings) <= LEDGER_WARNINGS_KEPT:
        return entry
    out = dict(entry)
    out["warnings"] = warnings[:LEDGER_WARNINGS_KEPT] + [
        "... and %d more warnings, not kept in this ledger (all of them: "
        "mousedb-sheets import --cohort %s --dry-run --json)"
        % (len(warnings) - LEDGER_WARNINGS_KEPT, entry.get("cohort_id") or "<cohort>")]
    return out


def last_import(cohort_id: str) -> Optional[dict]:
    """The most recent ledger entry for this cohort (success or failure)."""
    entries = [e for e in _read_ledger() if e.get("cohort_id") == cohort_id]
    return entries[-1] if entries else None


# ---------------------------------------------------------------------------
# status
# ---------------------------------------------------------------------------

def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds")


def _refused_files(sheets_dir) -> List[dict]:
    """Files in the sheets folder that look like a tracking sheet but are not
    read as one, each with the reason, from cohort_sheets. WHY shown by every
    status and import: a refused file is a decision, and if a cohort's real
    sheet were ever saved under a refused name the cohort would simply stop
    being imported -- this is what lets a person see why. Empty when
    cohort_sheets offers no such list."""
    lister = getattr(_cs, "refused_sheet_files", None)
    if lister is None or sheets_dir is None:
        return []
    try:
        return [{"file": name, "reason": why} for name, why in lister(sheets_dir)]
    except Exception as e:  # a listing problem must never stop an import
        return [{"file": "(could not list the sheets folder)", "reason": str(e)}]


def _broken_pin_notice(cohort_id: str, stored: str) -> str:
    """One sentence for a person about a pin that names none of the cohort's
    files: cohort_sheets.broken_pins' own wording when it offers it (it knows
    why the pin no longer resolves), else a plain fallback. Shown ONCE, under
    the cohort's row in the status listing -- not again in import output."""
    lister = getattr(_cs, "broken_pins", None)
    if lister is not None:
        try:
            for b in lister():
                if b.get("cohort_id") == cohort_id and b.get("why"):
                    return b["why"]
        except Exception:      # a notice must never stop a status listing
            pass
    return ("%s is pinned to %s, which is no longer one of its files, so its newest "
            "file is read instead; choose again with 'mousedb-sheets pin %s <file>' "
            "(or 'mousedb-sheets unpin %s')" % (cohort_id, stored, cohort_id, cohort_id))


def cohort_status(cohort: str) -> dict:
    # A cohort id ('PROJA_05'); a bare number is read the way every sheet lookup
    # reads one (cohort_sheets._cohort_key: only while one project is set).
    cohort_id = _cs._cohort_key(cohort) or str(cohort)
    cands = cohort_sheet_candidates(cohort_id)
    chosen = find_cohort_sheet(cohort_id)
    # A pin is IN FORCE only while it names one of the cohort's files; once
    # that file is renamed, moved or deleted, find_cohort_sheet reads the
    # newest file instead. WHY decided here and not taken from pinned_sheet:
    # this listing would otherwise call such a cohort "pinned" and "not ambiguous"
    # while a file nobody chose was the one imported.
    stored = pinned_sheet(cohort_id)
    pin = stored if stored and any(c.name == stored for c in cands) else None
    broken = _broken_pin_notice(cohort_id, stored) if stored and not pin else None
    last = last_import(cohort_id)
    edited = _iso(chosen.stat().st_mtime) if chosen else None

    if chosen is None:
        state, why = "no_sheet", "no tracking sheet found for this cohort"
    elif last is None:
        state, why = "never_imported", "this sheet has never been imported"
    elif not last.get("success"):
        state, why = "last_import_failed", (last.get("error") or "unknown error")[:300]
    elif last.get("sheet_mtime") and edited and edited > last["sheet_mtime"]:
        state, why = "sheet_newer", "the sheet was edited after the last import"
    elif sync_refused(last):
        state, why = "not_synced", sync_refused(last)[0][:300]
    elif last.get("sheet_name") and chosen.name != last.get("sheet_name"):
        state, why = "sheet_newer", "a different file is now the sheet (%s -> %s)" % (
            last.get("sheet_name"), chosen.name)
    else:
        state, why = "up_to_date", "database matches the sheet's last edit"

    return {
        "cohort_id": cohort_id,
        "sheet": chosen.name if chosen else None,
        "sheet_path": str(chosen) if chosen else None,
        "sheet_edited": edited,
        "candidates": [{"name": c.name, "edited": _iso(c.stat().st_mtime),
                        "size": c.stat().st_size} for c in cands],
        "ambiguous": len(cands) > 1 and not pin,
        "pinned": pin,
        "broken_pin": broken,
        "last_import": last,
        "state": state,
        "why": why,
    }


def aspa_cohort_status(letter: str) -> dict:
    """ASPA is its own project with its own (frozen) workbook per cohort
    letter, in its own folder. Same verdicts as CNT; 'sheet_newer' can only
    happen if someone edits a frozen sheet, which is itself worth seeing."""
    from .cohort_sheets import aspa_cohort_number, find_aspa_sheet
    cohort_id = "ASPA_%s" % aspa_cohort_number(letter)
    sheet = find_aspa_sheet(letter)
    last = last_import(cohort_id)
    edited = _iso(sheet.stat().st_mtime) if sheet else None
    if sheet is None:
        state, why = "no_sheet", "no ASPA workbook for cohort %s" % letter
    elif last is None:
        state, why = "never_imported", "manual scores never imported (mousedb-import-aspa-scores)"
    elif not last.get("success"):
        state, why = "last_import_failed", (last.get("error") or "unknown error")[:300]
    elif last.get("sheet_mtime") and edited and edited > last["sheet_mtime"]:
        state, why = "sheet_newer", "the workbook was edited after the last import"
    else:
        state, why = "up_to_date", "database matches the workbook's last edit"
    return {"cohort_id": cohort_id, "project": "ASPA", "letter": letter,
            "sheet": sheet.name if sheet else None, "sheet_path": str(sheet) if sheet else None,
            "sheet_edited": edited, "candidates": [{"name": sheet.name, "edited": edited,
                                                    "size": sheet.stat().st_size}] if sheet else [],
            "ambiguous": False, "pinned": None, "last_import": last, "state": state, "why": why}


def _no_sheets_folder_problem(reason: str, raw) -> str:
    """The sentence status() and import_cohorts give when no tracking-sheet
    folder is in use, worded from cohort_sheets_dir_state's reason. A folder
    that is set but cannot be reached is said as such, with the value set and
    "the setting was not changed" -- the fix is to reconnect the drive, not
    to set the folder again."""
    from . import sheet_projects
    why = _cs.describe_dir_state(
        reason, raw, how_to_set="use 'Set sheets folder' / mousedb-sheets set-dir <folder>")
    if reason == _cs.DIR_NO_SHEET:
        why += " (sheet names: %s)" % sheet_projects.describe()
    return why[:1].upper() + why[1:]


def _ledger_or_none() -> Optional[str]:
    """The ledger's path for status(), or None when it cannot be worked out.

    WHY soft here: the ledger's folder comes from the settings, and when a
    settings file is damaged working it out raises. status() must still return
    -- its "problem" line is what tells the person WHICH file is damaged; a
    raise here would otherwise end ``mousedb-sheets status`` in a traceback instead."""
    try:
        return str(_ledger())
    except ConfigError:
        return None


def status() -> dict:
    """Everything the Tracking Sheets tab shows, as one JSON-able dict.

    Two folders: the tracking sheets (every project named in the lab
    settings, sheet_projects) and ASPA's frozen workbooks; both are listed."""
    from .cohort_sheets import aspa_data_dir_state, available_aspa_cohorts
    # The state, not only the folder. WHY: "no folder" would otherwise be reported as
    # "not configured" whatever the cause, so a folder set correctly on a
    # drive that was merely disconnected sent the person to set it again.
    d, d_reason, d_raw = _cs.cohort_sheets_dir_state()
    a, a_reason, a_raw = aspa_data_dir_state()
    out = {
        "config_path": str(CONFIG_PATH),
        "cnt_sheets_dir": str(d) if d else None,
        "aspa_sheets_dir": str(a) if a else None,
        "configured": d is not None,
        # Why there is no folder in use: ok / unset / unreachable / no_sheet /
        # damaged (cohort_sheets.cohort_sheets_dir_state), and the value as set.
        "sheets_dir_state": d_reason,
        "configured_raw": d_raw if d_reason != _cs.DIR_DAMAGED else None,
        "aspa_dir_state": a_reason,
        "aspa_configured_raw": a_raw if a_reason != _cs.DIR_DAMAGED else None,
        "ledger": _ledger_or_none(),
        "cohorts": [],
        "refused_files": _refused_files(d),
        "problem": None,
    }
    if d is None:
        out["problem"] = _no_sheets_folder_problem(d_reason, d_raw)
    else:
        for cohort_id in available_cohorts(d):
            project = cohort_id.rsplit("_", 1)[0]
            try:
                c = cohort_status(cohort_id)
                c["project"] = project
                out["cohorts"].append(c)
            except Exception as e:
                out["cohorts"].append({"cohort_id": cohort_id, "project": project,
                                       "state": "error", "why": "status failed: %s" % e})
    if a is not None:
        for L in available_aspa_cohorts(a):
            try:
                out["cohorts"].append(aspa_cohort_status(L))
            except Exception as e:
                out["cohorts"].append({"cohort_id": "ASPA_%s" % L, "project": "ASPA",
                                       "state": "error", "why": "status failed: %s" % e})
    return out


# ---------------------------------------------------------------------------
# import
# ---------------------------------------------------------------------------

# The animal-detail tabs that follow one of the importer's tables: when the
# importer refused to sync that table with the sheet (it read as broken), these
# tabs' animal details are left as they were too (animal_records: keep_tabs).
# WHY: the surgery tabs feed both the surgeries table and the animal details,
# and the tray tab feeds both the pellet scores and each animal's Sex record;
# a read the importer judged broken must not replace the same tab's copy.
_TABS_OF_REFUSED_TABLE = {
    "surgeries": ("4_Contusion_Injury_Details", "5_SC_Injection_Details"),
    "pellet_scores": ("3b_Manual_Tray",),
}


def _tabs_to_keep(r: dict) -> Dict[str, str]:
    """{animal-detail tab: why it is left as it was} for the importer result r."""
    keep = {}
    for table in ((r.get("sheet_sync") or {}).get("refused_tables") or []):
        for tab in _TABS_OF_REFUSED_TABLE.get(table, ()):
            keep.setdefault(tab, "the import refused to sync %s with the sheet (it read "
                                 "as broken; see that refusal), so the animal details "
                                 "from the same tab were left as they were too" % table)
    return keep


def _animal_records(imp, cohort_id, sheet, kind, dry_run, r=None,
                    allow_large_removal: bool = False):
    """Copy the sheet's animal-level tabs into animal_records (see mousedb.animal_records).
    None when the importer has no database (test doubles). Called only once
    the importer has saved the same workbook -- see _not_saved_reason. ``r``:
    the importer's result, whose refusals keep the matching tabs (see
    _TABS_OF_REFUSED_TABLE)."""
    db = getattr(imp, "db", None)
    if db is None:
        return None
    from .animal_records import sync_cohort
    return sync_cohort(db, cohort_id, sheet, kind, dry_run=dry_run,
                       allow_large_removal=allow_large_removal,
                       keep_tabs=_tabs_to_keep(r or {}))


def kept_tab_text(k: dict, frozen: bool = False) -> str:
    """The sentence for one animal-detail tab left as it was (an item of
    animal_records.sync_cohort's "kept"). ``frozen``: a letter cohort's
    workbook, which no route imports with allow_large_removal -- the workbook
    no longer changes, so a tab that stops reading is a fault to fix, never a
    deliberate removal."""
    if frozen:
        todo = ("This workbook is frozen, so check that it opens and that its '%s' tab "
                "still has its 'Animal ID' header row; the next import then syncs it" % k["tab"])
    elif k.get("unread"):
        todo = ("If the tab was renamed or moved, give it back its name; if it was removed "
                "on purpose, import this cohort alone with 'mousedb-sheets import --cohort "
                "<cohort> --allow-large-removal' and its stored details are removed")
    else:
        todo = ("If the sheet is wrong, fix it and the next import syncs; if the tab "
                "really holds nothing now, import this cohort alone with 'mousedb-sheets "
                "import --cohort <cohort> --allow-large-removal'")
    return _ascii("NOT SYNCED animal details '%s': %s. That tab's stored animal details "
                  "were left as they were. %s." % (k["tab"], k["why"], todo))


def _report_kept_tabs(entry: dict, rec: Optional[dict], frozen: bool = False) -> None:
    """Each animal-detail tab left as it was is reported WITH the refusals
    (sheet_sync.refused of the cohort's outcome): it is the same kind of
    event -- a part of the database deliberately not brought in step with the
    sheet -- and it fails the import the same way (import_succeeded). Every
    route that copies animal details calls this or reports "kept" itself
    (the letter cohorts' ODC pass: print_import_result), so no tab is kept
    in silence."""
    for k in (rec or {}).get("kept") or []:
        text = kept_tab_text(k, frozen)
        sync = entry.setdefault("sheet_sync", {})
        sync["refused"] = list(sync.get("refused") or []) + [text]


# The key, in a cohort's outcome and its ledger line, that says this import
# left the cohort's animal details as they were, and why (a sentence for a
# person). Absent when they were refreshed.
LEFT_UNCHANGED = "animal_records_left_unchanged"

# The key, in a cohort's outcome and its ledger line, that says whether this
# import SAVED the workbook's rows -- the pellet scores among them -- whatever
# happened after. WHY apart from "success": success is False for anything that
# went wrong, including steps after the save (copying the animal details, the
# phase re-derivation). The hand-scores file (hand_scores_file) tells the
# reaching pipeline when each cohort's scores were last imported; a video whose
# session has no score is filed without the comparison only once an import
# after it was ready has SAVED the cohort's scores. Counting only successful
# imports there made a failure in an accessory step (the animal details) hold
# those videos -- accessory information never holds up pellet scoring. Always
# False for a dry run, and False when the workbook was read on a guess (several
# files match the cohort and none is pinned, see _unpinned_choice), although its
# new rows were saved. WHY the guess does not count: once the cohort's scores
# count as imported, the reaching pipeline files a video whose session has no
# hand score WITHOUT the comparison, and filing is for good -- a draft or an old
# copy missing that session must not decide it. Those videos wait, listed,
# until a person pins the sheet and imports again. Absent from ledger lines written before it existed;
# hand_scores_file then falls back on "success".
SCORES_SAVED = "scores_saved"

_STOPPED_BEFORE_RECORDS = ("animal details left as they were: the import stopped on the "
                           "error before it reached them")


def _not_saved_reason(r: dict, dry_run: bool) -> Optional[str]:
    """Why the cohort's animal details must be left as they are after the
    importer returned ``r``, or None when it saved the workbook (or, in a dry
    run, would).

    WHY: animal_records.sync_cohort REPLACES a cohort's animal details with the
    workbook's. The importer saves a workbook whole or not at all: an import
    that records an error undoes everything it read (its result then holds
    the errors, success False and 'not_saved'). The animal details would otherwise be
    replaced even then, so for that run they described the new workbook while
    every other table still held the old one -- two parts of the database
    disagreeing about the same animals, with nothing saying which was right.
    Now both land, or neither. A dry run applies the same test to the
    importer's dry run, so its preview shows what a real run would do."""
    if r.get("success") and not r.get("errors") and "not_saved" not in r:
        return None
    if dry_run:
        return ("animal details would be left as they are: a real import of this workbook "
                "would save nothing (see the error), and replacing the animal details "
                "alone would make them disagree with the rest of the database")
    return ("animal details left as they were: nothing from this workbook was saved (see "
            "the error), and replacing the animal details alone would make them disagree "
            "with the rest of the database; the next import of this workbook that saves "
            "refreshes them")


def _blocked_reason(sync_blocked: Optional[str], dry_run: bool) -> Optional[str]:
    """The LEFT_UNCHANGED sentence when the workbook may not be the cohort's
    sheet (see _unpinned_choice), else None."""
    if not sync_blocked:
        return None
    return ("animal details %s: %s; pin the cohort's sheet ('mousedb-sheets pin "
            "<cohort> <file>') and import again" % (
                "would be left as they are" if dry_run else "left as they were",
                sync_blocked))


def _new_entry(cohort_id, sheet, triggered_by: str, dry_run: bool) -> dict:
    """The start of one cohort's outcome record (the ledger's line shape)."""
    return {"cohort_id": cohort_id, "sheet_name": sheet.name if sheet else None,
            "sheet_path": str(sheet) if sheet else None,
            "sheet_mtime": _iso(sheet.stat().st_mtime) if sheet else None,
            "started": datetime.now().isoformat(timespec="seconds"),
            "triggered_by": triggered_by, "dry_run": dry_run}


def _finish(entry: dict, results: dict, dry_run: bool, record: bool = True) -> None:
    """Close one cohort's outcome: stamp and count it, add it to the result,
    and -- unless this is a dry run, or there is no cohort to file it under --
    append it to the ledger."""
    entry["finished"] = datetime.now().isoformat(timespec="seconds")
    # Counted before the ledger copy is cut, so the number is the real one.
    entry["warning_count"] = len(entry.get("warnings") or [])
    results["cohorts"].append(entry)
    if record and not dry_run:
        _append_ledger(_for_ledger(entry))


def _unpinned_choice(cohort_id: str, sheet, sheets_dir) -> Optional[str]:
    """Why ``sheet`` may not be the cohort's sheet, or None.

    Not None when more than one file in the folder matches the cohort's sheet
    name and no pin names the one read (none is pinned, or the pin is broken),
    so find_cohort_sheet read the newest -- a guess. WHY it matters: an import
    brings the rows earlier imports wrote in step with the file it reads,
    changing and removing them (importers: "The sheet wins"), and on a guess
    that could follow a draft or an old copy. The import is then add-only for
    that cohort (importers.ExcelImporter.sync_blocked) and its animal details
    are left as they were, until a person pins the real sheet."""
    if sheet is None:
        return None
    cands = cohort_sheet_candidates(cohort_id, sheets_dir=sheets_dir)
    if len(cands) <= 1:
        return None
    pin = pinned_sheet(cohort_id)
    if pin and sheet.name == pin:
        return None
    return ("%d files match %s's sheet name (%s) and none is pinned, so the newest, %s, "
            "was read without anyone choosing it" % (
                len(cands), cohort_id, ", ".join(c.name for c in cands), sheet.name))


def _import_one(cohort_id: str, sheet, dry_run: bool, triggered_by: str, imp=None,
                allow_large_removal: bool = False, sync_blocked: Optional[str] = None) -> dict:
    """Import ONE workbook as ONE cohort -- the same steps for every route
    (the folder's cohorts, a named file): the sheet's tables, then its
    animal-level tabs, under the cross-task mutex when anything is written.
    The animal-level tabs are copied only when the importer saved the
    workbook (see _not_saved_reason); otherwise the outcome says, under
    LEFT_UNCHANGED, that they were left as they were and why.
    ``sync_blocked``: why the workbook may not be the cohort's sheet (see
    _unpinned_choice): the import is then add-only and the animal details are
    left as they were.
    Never raises: a crash becomes this cohort's failure, with the reason."""
    from .importers import ExcelImporter
    entry = _new_entry(cohort_id, sheet, triggered_by, dry_run)
    if sheet is None:
        entry.update(success=False, error="no sheet found")
        return entry
    # kept: why the animal details are left alone (None = copy them).
    # copying: set the moment animal_records is asked to replace anything, so a
    # crash before that moment is recorded as having left them alone too.
    # saved: the importer saved the workbook (its scores among it) -- see
    # SCORES_SAVED for why that is recorded apart from success.
    kept, copying, saved = None, False, False
    try:
        imp = imp or ExcelImporter()
        if allow_large_removal:
            # A person checked this cohort's sheet and said its removals are
            # real (see importers: "The sheet wins"). Recorded in the ledger.
            imp.allow_large_removal = True
            entry["allow_large_removal"] = True
        if sync_blocked:
            imp.sync_blocked = sync_blocked
            entry["sync_blocked"] = sync_blocked
        if dry_run:
            r = imp.import_cohort_file(sheet, dry_run=True)
            saved = False            # a dry run saves nothing
            kept = _not_saved_reason(r, True) or _blocked_reason(sync_blocked, True)
            copying = not kept
            rec = (_animal_records(imp, cohort_id, sheet, "cohort", True, r,
                                   allow_large_removal) if copying else None)
        else:
            # Under the cross-task mutex, one cohort at a time. WHY:
            # this import commits to connectome.db like the reach and
            # brain imports, but did not take the mutex they share, so
            # it could overlap a long import and cohorts failed
            # "database is locked". Per cohort, not
            # around the whole loop: reading the workbooks is slow and
            # must not keep the scheduled imports waiting.
            from .task_mutex import hold
            with hold(waiting_for="another database task"):
                r = imp.import_cohort_file(sheet, dry_run=False)
                # The animal details follow the importer's save; they never
                # replace the cohort's copy from a workbook it did not save.
                kept = _not_saved_reason(r, False)
                # Not when the file was a guess: see SCORES_SAVED.
                saved = kept is None and not sync_blocked
                kept = kept or _blocked_reason(sync_blocked, False)
                copying = not kept
                rec = (_animal_records(imp, cohort_id, sheet, "cohort", False, r,
                                       allow_large_removal) if copying else None)
        errors = list(r.get("errors", []))
        warnings = list(r.get("warnings", []))
        imported = dict(r.get("imported") or {})
        if rec is not None:
            imported["animal_records"] = rec["records"]
            warnings += rec["warnings"]
            if rec["error"]:
                errors.append("animal records not imported: %s" % rec["error"])
        # Every warning is kept in the RESULT (the console count and --json
        # show them all); only the ledger copy is cut -- see _for_ledger.
        entry.update(success=bool(r.get("success")) and not (rec and rec["error"]),
                     imported=imported,
                     warnings=warnings,
                     error="; ".join(errors) or None)
        if kept:
            entry[LEFT_UNCHANGED] = kept
        entry[SCORES_SAVED] = saved
        # What the sheet changed or removed among the rows earlier imports
        # wrote -- or why it refused to (importers: "The sheet wins"). Kept
        # whole in the ledger line: it is the record of what was taken out.
        if r.get("sheet_sync"):
            entry["sheet_sync"] = dict(r["sheet_sync"])
        _report_kept_tabs(entry, rec)
        phases = r.get("phases_rederived")
        if phases:
            entry["phases_rederived"] = phases
            # The rows are saved; their phase labels may now be stale.
            mark_failed_phase_refresh(entry, cohort_id)
    except Exception as e:
        entry.update(success=False,
                     error="%s: %s" % (type(e).__name__, e),
                     traceback=traceback.format_exc()[-2000:])
        if not copying:
            entry[LEFT_UNCHANGED] = kept or _STOPPED_BEFORE_RECORDS
        # The importer commits before the animal details are copied, so a
        # crash after it returned still leaves its rows saved.
        entry[SCORES_SAVED] = saved
    return entry


def mark_failed_phase_refresh(entry: dict, cohort_id: str) -> None:
    """Mark a sheet-import ledger entry failed when the phase re-derivation its
    commit caused failed, and say what happens next.

    WHY failed: the Tracking Sheets tab judges each cohort from this ledger;
    an entry saying "success" while the cohort's phase labels are stale would
    show the cohort as done.

    WHY the ending depends on ``queued_for_reach_import``: when the refresh
    fails, the database puts the cohort on the reach import's list of cohorts
    still to re-label (``Database._queue_for_reach_import``), and the next
    reach import re-derives it with nobody doing anything. Telling a person
    to run ``mousedb backfill-phases`` then sends them to do work that is
    already in hand; it is said only when the cohort could NOT be queued.

    ONE rule for every route a sheet import takes -- the scheduled import
    (``_import_one``) and the one started from the window -- so the same
    state never reads two different ways."""
    phases = entry.get("phases_rederived") or {}
    if not phases.get("error"):
        return
    entry["success"] = False
    entry["error"] = "; ".join(filter(None, [
        entry.get("error"),
        "the sheet's rows were saved, but re-deriving %s's phases failed (%s): its "
        "test-phase labels may be out of date until it is run again -- %s" % (
            cohort_id, phases["error"],
            "the next reach import re-labels it" if phases.get("queued_for_reach_import")
            else "run 'mousedb backfill-phases'")]))


def requested_cohort_id(text: str) -> Tuple[Optional[str], Optional[str]]:
    """The folder cohort a person typed, or why what they typed is not one --
    before asking whether the folder has a sheet for it.

    Returns ``(cohort_id, None)``, or ``(cohort_id or None, reason)`` with the
    reason worded for a person; the caller adds what was (not) done about it.
    'PROJA_05' and 'proja05' name PROJA's cohort 05. A bare number ('05', '5')
    names a cohort only while ONE project is configured; with more, it could be
    any of them and is refused with the choices. A project with no sheet name
    in the lab settings (sheet_projects) has no sheet here, and its cohorts are
    never given another project's. Anything else -- an animal id, a typo -- is
    not a cohort id. WHY one function for every command that takes a cohort
    (import, pin, unpin, ``mousedb cohort-sheets --cohort``): each would otherwise keep
    only the trailing number, so 'pin PROJAB_01' pinned PROJA_01's sheet and
    'import --cohort PROJA_05_01' imported PROJA_01's."""
    from . import sheet_projects
    t = str(text).strip()
    projects = sorted(sheet_projects.definitions())
    if re.fullmatch(r"\d{1,2}", t):
        if len(projects) == 1:
            return "%s_%02d" % (projects[0], int(t)), None
        return None, ("'%s' names no project, and the sheets folder holds more than one "
                      "project's sheets (%s): give the cohort id, e.g. %s_%02d"
                      % (t, ", ".join(projects) or "none set", (projects or ["PROJ"])[0], int(t)))
    m = _REQUESTED_COHORT_RE.match(t)
    example = (projects or ["PROJ"])[0]
    if not m:
        return None, "'%s' is not a cohort id (expected e.g. %s_05)" % (t, example)
    project = m.group(1).upper()
    cohort_id = "%s_%02d" % (project, int(m.group(2)))
    if project not in projects:
        return cohort_id, (
            "no tracking sheet for %s: no sheet name is set for project %s in the lab "
            "settings (projects with one: %s), and a cohort is never given another "
            "project's sheet. To add it: %s"
            % (cohort_id, project, ", ".join(projects) or "none", sheet_projects.SET_COMMAND))
    return cohort_id, None


def _resolve_requested(text: str, folder_ids) -> Tuple[Optional[str], Optional[str]]:
    """Which of the sheets folder's cohorts a person asked to IMPORT, or why
    none: requested_cohort_id, then whether the folder has a sheet for it.
    Returns ``(cohort_id, None)`` or ``(cohort_id or None, reason)``."""
    cohort_id, why = requested_cohort_id(text)
    if why is None and cohort_id not in folder_ids:
        why = ("no tracking sheet for %s in the sheets folder (cohorts with a sheet: %s)"
               % (cohort_id, ", ".join(sorted(folder_ids)) or "none"))
    if why:
        return cohort_id, why + "; nothing was imported for it"
    return cohort_id, None


def _import_aspa_one(text: str, dry_run: bool, triggered_by: str) -> dict:
    """One requested ASPA cohort, through its own importer (frozen wide-layout
    workbooks), under the same mutex as everything else that writes."""
    from .cohort_sheets import aspa_cohort_number, aspa_letter
    from .cohort_tools.import_aspa_scores import import_cohort as import_aspa

    letter = aspa_letter(text)
    if letter is None:
        # 'ASPA_J': the cohort named by its LETTER, which is how the ASPA sheets
        # name these cohorts and how status() labels a letter cohort whose status
        # failed. aspa_letter does not read that form, so it is read here --
        # only a single trailing letter, never a digit (see below).
        m = re.fullmatch(r"ASPA_?([A-Z])", text.strip().upper())
        letter = m.group(1) if m else None
    if letter is None:
        # Refused rather than guessed. This would otherwise fall back to the id's last
        # character, which the sheet lookup reads as a cohort NUMBER but the id
        # does not: 'ASPA_99' imported cohort I's workbook (9 -> I) under the
        # cohort id 'ASPA_None'.
        e = _new_entry(text, None, triggered_by, dry_run)
        e.update(success=False, warnings=[], warning_count=0,
                 error="'%s' is not an ASPA cohort id (expected e.g. ASPA_10, or "
                       "ASPA_J by its letter); nothing was imported for it" % text,
                 finished=datetime.now().isoformat(timespec="seconds"))
        return e
    try:
        if dry_run:
            e = import_aspa(letter, apply=False)
        else:
            # Under the cross-task mutex like the other cohorts: it commits
            # pellet scores and animal records to the same database, and
            # until 2026-10 it was the one sheet import that did not wait.
            from .task_mutex import hold
            with hold(waiting_for="another database task"):
                e = import_aspa(letter, apply=True)
    except Exception as ex:
        # The ASPA importer records its own failures in the ledger; this is
        # what it never got to record (the mutex never freeing, or a crash
        # before its own guard) -- recorded here so it is not lost.
        e = _new_entry("ASPA_%s" % aspa_cohort_number(letter), None, triggered_by, dry_run)
        e.update(success=False, warnings=[], error="%s: %s" % (type(ex).__name__, ex),
                 traceback=traceback.format_exc()[-2000:],
                 finished=datetime.now().isoformat(timespec="seconds"))
        if not dry_run:
            _append_ledger(e)
    e["triggered_by"] = triggered_by
    e["warning_count"] = len(e.get("warnings") or [])
    return e


def import_cohorts(cohorts: Optional[List[str]] = None, dry_run: bool = False,
                   triggered_by: str = "manual", sheets_dir=None,
                   allow_large_removal: bool = False) -> dict:
    """Import the chosen sheet of each cohort (all cohorts if None).

    One cohort failing never stops the others, and NOTHING is swallowed:
    each cohort's outcome -- counts, warnings, or the full error -- is
    returned AND (unless dry_run) appended to the ledger. A requested
    cohort with no sheet is returned as a failure naming why (it would otherwise be
    skipped without a word); it is not written to the ledger, because no
    sheet was read and the ledger is the history of sheets reaching the
    database.

    ``sheets_dir`` reads a folder other than the configured one
    (``mousedb import --all --directory``); a snapshot or archive folder is
    refused whichever way it was named (see cohort_sheets.is_stale_source).

    ``allow_large_removal`` lets the named cohorts' imports remove or change
    more of what earlier imports wrote than the broken-read guard allows
    (importers: "The sheet wins"). Only for cohorts named one by one, after a
    person has checked their sheets: with no cohorts named it is refused."""
    # The folder's STATE, not cohort_sheets_dir(): that raises on a damaged
    # settings file, so the "why no folder" sentence below was never reached
    # and the import ended in a traceback instead of saying which file to fix.
    if sheets_dir:
        d, d_reason, d_raw = Path(sheets_dir), _cs.DIR_OK, None
    else:
        d, d_reason, d_raw = _cs.cohort_sheets_dir_state()
    results = {"triggered_by": triggered_by, "dry_run": dry_run,
               "sheets_dir": str(d) if d else None, "cohorts": []}
    if allow_large_removal and not cohorts:
        results["problem"] = ("REFUSED: --allow-large-removal is for cohorts named one by "
                              "one (--cohort <cohort>) after checking their sheets, never "
                              "for every cohort at once")
        return results
    if d is None or d_reason != _cs.DIR_OK:
        # Worded from WHY there is no folder (not set / unreachable / no sheet
        # in it / settings damaged) -- see _no_sheets_folder_problem.
        results["problem"] = _no_sheets_folder_problem(d_reason, d_raw)
        return results
    if not d.is_dir():
        results["problem"] = "the tracking-sheet folder does not exist: %s" % d
        return results
    if snapshot_folder_of(d):
        # WHY here and not only in one command: every route reads through this
        # function, and a snapshot folder's copies are out of date -- an import
        # from one writes stale rows that add-only importing never corrects.
        results["problem"] = ("REFUSED: %s is a snapshot or archive folder, not the live "
                              "sheets; its copies are out of date. Point the sheets folder "
                              "at the working copy (mousedb-sheets set-dir <folder>)" % d)
        return results
    results["refused_files"] = _refused_files(d)

    # The folder's cohorts, each id taken from its workbook's name.
    folder_ids = set(available_cohorts(d))
    if cohorts is None and not folder_ids:
        from . import sheet_projects
        results["problem"] = "no tracking sheet in %s (sheet names: %s)" % (
            d, sheet_projects.describe())
        return results

    # None = every cohort. A SET, possibly empty, = only these. WHY the
    # distinction matters: a request whose every cohort was refused leaves an
    # empty set, and an empty set read as "no filter" would import everything.
    wanted = None
    if cohorts:
        wanted = set()
        for c in cohorts:
            text = str(c).strip()
            if text.upper().startswith("ASPA"):
                results["cohorts"].append(_import_aspa_one(text, dry_run, triggered_by))
                continue
            cohort_id, why = _resolve_requested(text, folder_ids)
            if why:
                e = _new_entry(cohort_id or text, None, triggered_by, dry_run)
                e.update(success=False, error=why, warnings=[])
                _finish(e, results, dry_run, record=False)
            else:
                wanted.add(cohort_id)

    for cohort_id in available_cohorts(d):
        if wanted is not None and cohort_id not in wanted:
            continue
        sheet = find_cohort_sheet(cohort_id, sheets_dir=d)
        _finish(_import_one(cohort_id, sheet, dry_run, triggered_by,
                            allow_large_removal=allow_large_removal,
                            sync_blocked=_unpinned_choice(cohort_id, sheet, d)),
                results, dry_run)

    # A full import also refreshes each frozen letter cohort's ODC tab into
    # animal_records. WHY: that tab is where those animals' surgery, strain and
    # group are written, and the per-reach ODC export reads them from the
    # database; the scores themselves stay on their own importer. Not written to
    # the ledger (the ledger tracks score imports of those workbooks).
    if cohorts is None:
        results["aspa_animal_records"] = _aspa_animal_records(dry_run)
    if not dry_run:
        _after_import(results, d, folder_ids, full_run=cohorts is None)
    return results


def _after_import(results: dict, sheets_dir=None, folder_ids=None,
                  full_run: bool = False) -> None:
    """The step every import route that wrote ends with: rewrite the
    hand-scores file and the FIX THESE file, recording the outcome in
    ``results`` ("hand_scores" or "hand_scores_error", "fix_these"). Never
    raises. Call it AFTER the import's ledger lines are written: both files
    read the ledger. Not for a dry run (it writes).

    WHY one step for every route: the reaching pipeline compares each video
    with the hand scores in that file before filing it, and the FIX THESE
    files are how a person learns what in the sheet blocks the pipeline. Each
    would otherwise be rewritten only by the folder import, so after a button import
    or ``mousedb import --file`` the pipeline compared against the previous
    scores and the FIX THESE file were up to a day behind.

    ``sheets_dir`` / ``folder_ids``: the folder this import listed and the
    cohorts it found there; ``full_run``: it imported every sheet in it. Only
    an import of the CONFIGURED folder speaks for the sheets folder: a folder
    named by hand (--directory) or a single named workbook neither adds
    cohorts to the hand-scores file's sheets_seen nor counts as the import of
    every sheet that settles a cohort with no sheet (hand_scores_file:
    full_import_at). Routes that read no folder pass None, None, False.

    The FIX THESE file is written only into the configured sheets folder,
    with the lines of every cohort it holds -- never into the folder of a
    workbook named by hand, which may be a copy anywhere. With no configured
    folder there is nowhere to put it and nothing is written."""
    configured = sheets_dir is not None and _is_configured_folder(sheets_dir)
    if WRITE_HAND_SCORES:
        try:
            from .hand_scores_file import write as write_hand_scores
            results["hand_scores"] = write_hand_scores(
                log=lambda *_: None, full_run=bool(full_run and configured),
                sheets_seen=(sorted(folder_ids) if configured and folder_ids is not None
                             else None))
        except Exception as e:
            results["hand_scores_error"] = "%s: %s" % (type(e).__name__, e)
    if WRITE_FIX_THESE:
        # What a person must fix in each cohort's sheet, in a file beside it
        # (attention.py).
        try:
            target = cohort_sheets_dir()
            ids = sorted(available_cohorts(target)) if target is not None else []
            if ids:
                from .attention import write_all_fix_these
                results["fix_these"] = write_all_fix_these(target, ids)
        except Exception as e:
            results["fix_these"] = {"all cohorts": "FAILED: %s: %s" % (type(e).__name__, e)}
    if WRITE_MISSING_VIDEOS:
        # The hand scores just changed, so the list of hand-scored sessions
        # with no video may have too (missing_videos.py). Never raises.
        from .missing_videos import write_list_quietly
        results["missing_videos"] = write_list_quietly()


def _is_configured_folder(d) -> bool:
    """True when ``d`` is the configured tracking-sheet folder (the one
    cohort_sheets_dir names), compared as absolute, case-folded paths."""
    try:
        conf = cohort_sheets_dir()
    except Exception:
        return False
    if conf is None or d is None:
        return False
    norm = lambda p: os.path.normcase(os.path.abspath(str(p)))
    return norm(conf) == norm(d)


def snapshot_folder_of(path) -> Optional[str]:
    """The name of the snapshot or archive folder ``path`` sits in (or is),
    else None -- cohort_sheets.is_stale_source, judged on the ABSOLUTE path.

    WHY absolute: a path is judged by the folder names in it, and a bare file
    name typed while standing inside an archive folder carries none, so it
    would otherwise pass. WHY normalized (os.path.abspath, which folds '..'): a path
    that climbs OUT of such a folder ('archive/../live') is not inside it.
    Symlinks and mapped drives are left as typed, so the names judged are the
    ones the person sees."""
    p = Path(os.path.abspath(str(path)))
    if not is_stale_source(p):
        return None
    # The first folder, from the top, that makes the path a snapshot path --
    # named in the refusal so a person knows which folder to move out of.
    for i in range(1, len(p.parts) + 1):
        if is_stale_source(Path(*p.parts[:i])):
            return p.parts[i - 1]
    return p.name


def refuse_sheet_file(path) -> Optional[Tuple[str, str]]:
    """``(why, what to do instead)`` if this workbook must not be imported by
    naming it (``mousedb import --file``), else None. Both worded for a person.

    WHY: importing one named workbook REPLACES that cohort's animal records
    with the workbook's contents, and adds its rows to the database for good
    (the importer only adds). So a file the folder route would never read must
    not get in by being named:
      * a copy inside a snapshot or archive folder -- out of date, refused by
        the folder route for that reason (cohort_sheets.is_stale_source). Until
        2026-10 naming one only printed a warning and imported it anyway, so an
        old copy overwrote good records until the next scheduled import;
      * a file the naming rule refuses -- an Excel lock file, a "Copy of ...",
        an export a mousedb tool wrote FROM the sheet. An export has none of
        the sheet's animal tabs, so importing one would empty that cohort's
        animal records. The NAME is judged by cohort_sheets' own verdict (the
        one rule every sheet lookup uses), not by listing the file's folder:
        the folder could be anywhere, and that listing also carries notices
        about pins, which say nothing about this file.
    A name the rule neither accepts nor refuses (it does not look like a
    tracking sheet at all) is left to the importer, which refuses a name that
    says no cohort -- see import_sheet_file.
    """
    path = Path(path)
    folder = snapshot_folder_of(path)
    if folder:
        why = ("it sits inside a folder named '%s', which is where snapshot and archive "
               "copies are kept, not the live tracking sheets. A copy there is out of "
               "date, and importing it would replace that cohort's animal records with "
               "the old copy's contents" % folder)
    else:
        refused = _cs._sheet_verdict(path.name)[1]
        if not refused:
            return None
        why = "it is not read as a tracking sheet: %s" % refused
    return why, _import_instead(path)


def _import_instead(path: Path) -> str:
    """What to run in place of importing ``path``: the recorded import of that
    cohort's LIVE sheet, named when the sheets folder has one."""
    n = _cs._sheet_cohort(path.name)
    live = find_cohort_sheet(n) if n else None
    if live is not None and not snapshot_folder_of(live):
        return ("import %s's live sheet, %s, from the sheets folder: "
                "mousedb-sheets import --cohort %s" % (n, live.name, n))
    return ("'mousedb-sheets status' lists each cohort's live sheet; import one with "
            "'mousedb-sheets import --cohort <cohort>', or all of them with 'mousedb "
            "import --all'. If this file really is the newest record of its cohort, "
            "move it into the live sheets folder under the sheet's own name first")


def _importer_cohort_id(imp, path) -> Optional[str]:
    """The cohort the importer will file this workbook's rows under, asked of
    the importer itself (it reads it from the file name). WHY not worked out
    here: the ledger must name the cohort the rows actually land in, and a
    second copy of that rule could drift from the one that files them."""
    pick = getattr(imp, "_extract_cohort_from_filename", None)
    return pick(Path(path).name) if callable(pick) else None


def import_sheet_file(path, dry_run: bool = False, triggered_by: str = "manual",
                      db=None) -> dict:
    """Import ONE named workbook (``mousedb import --file``, and the cohort-setup
    tab's Import button) exactly as a cohort of the sheets folder is imported:
    same mutex, same animal records, same ledger line, same after-import step
    (hand-scores file, FIX THESE file), same result shape as import_cohorts.
    WHY: this route would otherwise call the importer directly, so nothing recorded
    it, it did not wait for the database lock, and a failure still exited 0.
    A file the folder route would never read is refused, not imported -- see
    refuse_sheet_file. ``db``: the database to import into (the GUI passes
    its own); None = the configured one."""
    from .importers import ExcelImporter
    # Absolute, so the ledger line says where the workbook was: a name typed
    # relative to where the command ran would be recorded as "." otherwise.
    path = Path(os.path.abspath(str(path)))
    results = {"triggered_by": triggered_by, "dry_run": dry_run,
               "sheets_dir": str(path.parent), "cohorts": []}
    if not path.is_file():
        results["problem"] = "file not found: %s" % path
        return results
    refusal = refuse_sheet_file(path)
    if refusal:
        # Refused before the importer is built (it opens the database) and not
        # written to the ledger: no sheet was read, so no cohort's history
        # changed. The command that asked prints the reason.
        results["problem"] = "REFUSED: %s was not imported: %s. Instead, %s" % (
            path.name, refusal[0], refusal[1])
        return results
    try:
        imp = ExcelImporter(db) if db is not None else ExcelImporter()
        cohort_id = _importer_cohort_id(imp, path)
    except Exception as e:
        entry = _new_entry(path.name, path, triggered_by, dry_run)
        entry.update(success=False, warnings=[], error="%s: %s" % (type(e).__name__, e),
                     traceback=traceback.format_exc()[-2000:])
        # No cohort is known, so there is no cohort's history to file it under.
        _finish(entry, results, dry_run, record=False)
        return results
    if cohort_id is None:
        entry = _new_entry(path.name, path, triggered_by, dry_run)
        entry.update(success=False, warnings=[],
                     error="the file name %s does not say which cohort it is (expected "
                           "a project's sheet name -- %s); nothing was imported"
                           % (path.name, __import__("mousedb.sheet_projects",
                                                    fromlist=["describe"]).describe()))
        _finish(entry, results, dry_run, record=False)
        return results
    _finish(_import_one(cohort_id, path, dry_run, triggered_by, imp=imp), results, dry_run)
    if not dry_run:
        # A named workbook is not a listing of the sheets folder: it adds no
        # cohort to sheets_seen and is not an import of every sheet.
        _after_import(results, None, None, full_run=False)
    return results


def after_gui_replace(db, cohort_id: str, sheet, result: dict, entry: dict,
                      record=None, hold=None) -> dict:
    """Finish a cohort-setup Replace the way every other import finishes.

    A Replace (gui.app.replace_cohort_from_sheet) deletes what earlier imports
    of the sheet wrote and imports it again, as one transaction it commits or
    undoes itself, so it cannot go through _import_one. Once it has COMMITTED,
    this copies the sheet's animal details (under the cross-task lock, like
    every import; a Replace is a deliberate rebuild from the sheet, so a tab
    that was read and holds no animal is taken as empty -- allow_empty_tabs --
    while a tab not read at all (missing, renamed), or one whose table the
    importer refused, is still left as it was AND reported, so the Replace is
    not called complete; NOT allow_large_removal, which would remove an unread
    tab's details without a word), adds the outcome to ``entry`` (the Replace's ledger line), records
    the line with ``record`` (default: the ledger), and then -- after the lock
    is released and the line is written, both of which the files read -- runs
    _after_import as a route that read no folder. A Replace that was undone
    changed nothing: its line is recorded and nothing else runs.

    Never raises: on either path a line ``record`` could not write is
    returned as ``ledger_error`` for the window to show. Returns the after-import outcome ({"cohorts": [entry],
    "hand_scores" ..., "fix_these" ...}) for the window to report; WHY the
    lock is not held around _after_import: the hand-scores write takes the
    same lock itself, and that lock is not re-entrant."""
    record = record or (lambda e: _append_ledger(_for_ledger(e)))
    if hold is None:
        from .task_mutex import hold
    out = {"cohorts": [entry]}
    committed = bool((result.get("replace") or {}).get("committed"))
    entry[SCORES_SAVED] = committed
    if not committed:
        entry.setdefault(LEFT_UNCHANGED, _not_saved_reason({"success": False}, False))
        # Caught here too, not only on the committed path. WHY: the window
        # passes a record() that raises (so a lost history line is shown),
        # and this function runs inside a window button; an error escaping
        # it would abort the whole program before the "Replace undone" box
        # appears, losing every open tab. The undone Replace changed nothing,
        # so a lost line is reported and nothing else is affected.
        try:
            record(entry)
        except Exception as e:
            out["ledger_error"] = "%s: %s" % (type(e).__name__, e)
        return out
    from .animal_records import sync_cohort
    try:
        with hold(waiting_for="another database task"):
            rec = sync_cohort(db, cohort_id, Path(sheet), "cohort", dry_run=False,
                              allow_empty_tabs=True, keep_tabs=_tabs_to_keep(result))
    except Exception as e:
        rec = {"records": 0, "warnings": [], "kept": [],
               "error": "%s: %s" % (type(e).__name__, e)}
    imported = dict(entry.get("imported") or {})
    imported["animal_records"] = rec["records"]
    entry["imported"] = imported
    entry["warnings"] = list(entry.get("warnings") or []) + list(rec["warnings"])
    entry["warning_count"] = entry.get("warning_count", 0) + len(rec["warnings"])
    if rec["error"]:
        entry["success"] = False
        entry["error"] = "; ".join(filter(None, [
            entry.get("error"), "animal records not imported: %s" % rec["error"]]))
    _report_kept_tabs(entry, rec)
    # Finished once the animal details are in: the hand-scores file reads this
    # time as when the cohort's scores were last imported.
    entry["finished"] = datetime.now().isoformat(timespec="seconds")
    try:
        record(entry)
    except Exception as e:      # the files below must still be rewritten
        out["ledger_error"] = "%s: %s" % (type(e).__name__, e)
    _after_import(out, None, None, full_run=False)
    return out


def _aspa_animal_records(dry_run: bool) -> List[dict]:
    from .cohort_sheets import available_aspa_cohorts, find_aspa_sheet, aspa_cohort_number
    from .animal_records import sync_cohort
    out = []
    letters = available_aspa_cohorts()
    if not letters:
        return out
    from .database import get_db
    from .task_mutex import hold
    try:
        db = get_db()
    except Exception as e:
        # Every letter cohort fails for the same reason; say so for each, so
        # the count of what did not land is right.
        return [{"cohort_id": "ASPA_%s" % aspa_cohort_number(L), "records": 0, "warnings": [],
                 "error": "database not opened: %s: %s" % (type(e).__name__, e)}
                for L in letters]
    for L in letters:
        cohort_id = "ASPA_%s" % aspa_cohort_number(L)
        sheet = find_aspa_sheet(L)
        if sheet is None:
            out.append({"cohort_id": cohort_id, "records": 0, "warnings": [],
                        "error": "no single workbook for this letter"})
            continue
        # One letter cohort failing (or the mutex never freeing) must not
        # stop the others, nor throw away the CNT results already in hand.
        try:
            if dry_run:
                r = sync_cohort(db, cohort_id, sheet, "odc", dry_run=True)
            else:
                with hold(waiting_for="another database task"):
                    r = sync_cohort(db, cohort_id, sheet, "odc", dry_run=False)
        except Exception as e:
            r = {"records": 0, "warnings": [], "error": "%s: %s" % (type(e).__name__, e)}
        out.append(dict(r, cohort_id=cohort_id, sheet_name=sheet.name))
    return out


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def _ascii(text) -> str:
    """Plain-ASCII form of any text for the console. WHY: a sheet's cells and
    an importer's messages can carry characters a Windows console or the
    scheduled jobs' redirected log cannot encode, and printing one would crash
    the command AFTER the import landed, reporting a failure that was not one.
    Non-ASCII becomes a visible escape, never silently dropped."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def import_succeeded(r: dict) -> bool:
    """True only when everything landed: no cohort failed, no letter cohort's
    animal records failed, and nothing stopped the import as a whole. WHY the
    last: an unconfigured or refused folder imports nothing, and "nothing
    failed" over zero cohorts would otherwise exit 0 -- the scheduled job and the
    update button reported success while no sheet was read."""
    if r.get("problem"):
        return False
    if not all(c.get("success") for c in r.get("cohorts", [])):
        return False
    if r.get("hand_scores_error"):
        # The reaching pipeline would go on reading old scores: videos whose
        # scores just landed would wait for nothing.
        return False
    if any(sync_refused(c) for c in r.get("cohorts", [])):
        # A sheet that read as broken left the database as it was (see
        # importers: "The sheet wins"); the job must not look like a success.
        return False
    # A letter cohort's ODC tab kept as it was (see _aspa_animal_records)
    # fails the run like any other refusal: nothing is kept in silence.
    return not any(a.get("error") or a.get("kept") for a in r.get("aspa_animal_records") or [])


def sync_refused(entry: dict) -> List[str]:
    """The refusals in one cohort's outcome: tables whose rows the import did
    NOT bring in step with the sheet because the sheet read as broken."""
    return list(((entry or {}).get("sheet_sync") or {}).get("refused") or [])


def sync_summary(entry: dict) -> Optional[str]:
    """One line saying what the sheet changed or removed in the database for
    this cohort, or None when it changed nothing."""
    sync = (entry or {}).get("sheet_sync") or {}
    parts = []
    for table, what in sorted(sync.items()):
        if not isinstance(what, dict):
            continue
        bits = []
        if what.get("changed"):
            bits.append("%d value%s changed" % (len(what["changed"]),
                                                 "" if len(what["changed"]) == 1 else "s"))
        trays = what.get("removed_trays") or []
        if trays:
            bits.append("%d row%s removed in %d tray%s no longer in the sheet" % (
                sum(t.get("pellets", 0) for t in trays),
                "" if sum(t.get("pellets", 0) for t in trays) == 1 else "s",
                len(trays), "" if len(trays) == 1 else "s"))
        for key, label in (("removed_cells", "emptied cell"), ("removed", "row")):
            n = len(what.get(key) or [])
            if n:
                bits.append("%d %s%s removed" % (n, label, "" if n == 1 else "s"))
        if what.get("dates_removed"):
            bits.append("session date%s no longer in the sheet: %s" % (
                "" if len(what["dates_removed"]) == 1 else "s",
                ", ".join(what["dates_removed"])))
        if what.get("filled"):
            bits.append("%d empty fact%s filled from the sheet" % (
                len(what["filled"]), "" if len(what["filled"]) == 1 else "s"))
        if what.get("differs"):
            bits.append("%d fact%s differ from the sheet (database kept; see warnings)" % (
                len(what["differs"]), "" if len(what["differs"]) == 1 else "s"))
        if what.get("not_in_sheet"):
            bits.append("%d animal%s not in the sheet and holding no data (kept; see warnings)" % (
                len(what["not_in_sheet"]), "" if len(what["not_in_sheet"]) == 1 else "s"))
        if what.get("death_undone"):
            bits.append("%d death%s undone (recorded only by a removed contusion row)" % (
                len(what["death_undone"]), "" if len(what["death_undone"]) == 1 else "s"))
        if what.get("notes_cleared"):
            bits.append("%d placeholder note%s replaced" % (
                len(what["notes_cleared"]), "" if len(what["notes_cleared"]) == 1 else "s"))
        if bits:
            parts.append("%s: %s" % (table, "; ".join(bits)))
    if not parts:
        return None
    return "%s from the sheet%s -- %s" % (
        "would change" if entry.get("dry_run") else "changed",
        " (NOT SAVED)" if sync.get("not_saved") else "", " | ".join(parts))


def print_import_result(r: dict, show_warnings: int = 3, log=print) -> bool:
    """Print an import result for a person and return import_succeeded(r).

    One line per cohort: OK/FAIL, the cohort, its sheet, what landed (or, on
    FAIL, why not), and how many warnings it raised -- followed by the first
    ``show_warnings`` of them. Then any file refused as a sheet, any problem,
    and ONE closing summary line. WHY the closing line: the "Update the
    database" button shows each step's last line as what that step did, so
    the last line has to be the verdict, not whichever cohort came last."""
    cohorts = r.get("cohorts", [])
    for c in cohorts:
        n_warn = c.get("warning_count", len(c.get("warnings") or []))
        # On FAIL the reason, never the counts: a failed cohort's counts are
        # what it WOULD have written, and printed alone they read as success.
        detail = c.get("imported") if c.get("success") else (c.get("error") or "failed (no reason recorded)")
        log(_ascii("%s %s %s %s  [%d warning%s]" % (
            "OK  " if c.get("success") else "FAIL", c.get("cohort_id"),
            c.get("sheet_name") or "-", detail, n_warn, "" if n_warn == 1 else "s")))
        if c.get(LEFT_UNCHANGED):
            # Right under the FAIL line: what this failure did NOT change.
            log(_ascii("       [!] %s" % c[LEFT_UNCHANGED]))
        # The sheet wins: what it changed or removed in the database, every
        # time, and loudly when it refused to (see importers).
        said = sync_summary(c)
        if said:
            log(_ascii("       %s" % said))
        for refusal in sync_refused(c):
            log(_ascii("       [!] %s" % refusal))
        ph = c.get("phases_rederived")
        if ph and not ph.get("error"):
            log(_ascii("       phases re-derived for %s: %d pellet and %d reach rows relabelled"
                       % (ph.get("cohort_id"), ph.get("pellet_rows_relabelled", 0),
                          ph.get("reach_rows_relabelled", 0))))
        # The refusals are warnings too, already printed above: not twice.
        refusals = sync_refused(c)
        shown = [w for w in (c.get("warnings") or []) if w not in refusals]
        shown = shown[:max(show_warnings, 0)]
        for w in shown:
            log(_ascii("       - %s" % w))
        # Count only the refusals that ARE warnings. A kept animal-details
        # tab is reported with the refusals without being a warning
        # (_report_kept_tabs); subtracting it too made "... and N more" too
        # small by one per kept tab, or left the line out.
        printed_above = sum(1 for w in (c.get("warnings") or []) if w in refusals)
        hidden = n_warn - printed_above - len(shown)
        if hidden > 0:
            log(_ascii("       ... and %d more (all of them: mousedb-sheets import --cohort %s "
                       "--dry-run --json)" % (hidden, c.get("cohort_id"))))
    records = r.get("aspa_animal_records") or []
    for a in records:
        log(_ascii("%s %s %s animal_records %s" % (
            "FAIL" if a.get("error") else "OK  ", a.get("cohort_id"),
            a.get("sheet_name") or "-", a.get("error") or a.get("records"))))
        for k in a.get("kept") or []:
            log("       [!] %s" % kept_tab_text(k, frozen=True))
    for f in r.get("refused_files") or []:
        log(_ascii("[!] not read as a sheet: %s -- %s" % (f.get("file"), f.get("reason"))))
    for cid, what in sorted((r.get("fix_these") or {}).items()):
        if what.startswith("FAILED"):
            log(_ascii(failure_line(cid, what)))
        elif what != "none":
            log(_ascii("[!] %s: things to fix in the sheet -- see '%s' beside it, "
                       "Cohort column (%s)" % (cid, FIX_THESE_FILE, what)))
    if r.get("hand_scores_error"):
        log(_ascii("FAIL hand scores for the reaching pipeline NOT rewritten: %s"
                   % r["hand_scores_error"]))
    elif r.get("hand_scores"):
        log(_ascii("OK   hand scores for the reaching pipeline: %d pellets of %d sessions"
                   % (r["hand_scores"]["rows"], r["hand_scores"]["videos"])))

    ok = import_succeeded(r)
    if r.get("problem"):
        # The problem is said ONCE, in the closing line. WHY: it would otherwise be
        # printed on a "[!]" line and then again, word for word, in this line,
        # and the closing line is the one that must carry it (it is the verdict
        # the update dialog shows).
        log(_ascii("Sheets: NOTHING IMPORTED -- %s" % r["problem"]))
        return ok
    failed = [str(c.get("cohort_id")) for c in cohorts if not c.get("success")]
    # A cohort read on a guess (several files match, none pinned) is named
    # apart: its fix is to pin a file, and "it read as broken" sent a person
    # looking for a fault in a sheet that has none.
    unpinned = [str(c.get("cohort_id")) for c in cohorts if c.get("sync_blocked")]
    refused = [str(c.get("cohort_id")) for c in cohorts
               if sync_refused(c) and not c.get("sync_blocked")]
    total_warn = sum(c.get("warning_count", len(c.get("warnings") or [])) for c in cohorts)
    line = "Sheets%s: %d of %d cohort%s %s, %s, %d warning%s" % (
        " (dry run, nothing written)" if r.get("dry_run") else "",
        len(cohorts) - len(failed), len(cohorts), "" if len(cohorts) == 1 else "s",
        "checked" if r.get("dry_run") else "imported",
        ("%d FAILED (%s)" % (len(failed), ", ".join(failed))) if failed else "0 failed",
        total_warn, "" if total_warn == 1 else "s")
    if unpinned:
        line += ("; %d NOT SYNCED with the sheet -- several files match, pin one with "
                 "'mousedb-sheets pin <cohort> <file>' (%s)" % (len(unpinned), ", ".join(unpinned)))
    if refused:
        line += "; %d NOT SYNCED with the sheet -- it read as broken (%s)" % (
            len(refused), ", ".join(refused))
    if records:
        bad = [str(a.get("cohort_id")) for a in records if a.get("error")]
        held = [str(a.get("cohort_id")) for a in records
                if a.get("kept") and not a.get("error")]
        line += "; letter-cohort animal records: %d of %d refreshed%s%s" % (
            len(records) - len(bad) - len(held), len(records),
            (", %d FAILED (%s)" % (len(bad), ", ".join(bad))) if bad else "",
            (", %d NOT SYNCED (%s)" % (len(held), ", ".join(held))) if held else "")
    log(_ascii(line))
    return ok


def _print_status(st: dict) -> None:
    # Every line through _ascii, the folder line included: the folder's path is
    # whatever the synced drive calls it, and one non-ASCII letter in it would
    # crash the listing on a Windows console before a single row was shown.
    # A damaged settings file is not "not configured" (the folder may well be
    # set in it); the problem line below names the file.
    if st["cnt_sheets_dir"]:
        folder = st["cnt_sheets_dir"]
    elif st.get("sheets_dir_state") == _cs.DIR_DAMAGED:
        folder = "(NOT IN USE: a settings file is damaged -- see below)"
    elif st.get("configured_raw"):
        folder = "(NOT IN USE: %s)" % st["configured_raw"]
    else:
        folder = "(NOT CONFIGURED)"
    print(_ascii("Tracking sheets folder: %s" % folder))
    if st.get("problem"):
        print(_ascii("  [!] %s" % st["problem"]))
        return
    print("%-8s %-14s %-19s %-19s %s" % ("cohort", "state", "sheet edited", "last import", "sheet"))
    for c in st["cohorts"]:
        li = c.get("last_import") or {}
        print(_ascii("%-8s %-14s %-19s %-19s %s%s" % (
            c["cohort_id"], c["state"], c.get("sheet_edited") or "-",
            li.get("finished") or "never", c.get("sheet") or "-",
            "   [%d files match -- pin one]" % len(c["candidates"]) if c.get("ambiguous") else "")))
        if c.get("broken_pin"):
            print(_ascii("         [!] %s" % c["broken_pin"]))
        if c["state"] in ("last_import_failed", "error"):
            print(_ascii("         %s" % c["why"]))
    for f in st.get("refused_files") or []:
        print(_ascii("[!] not read as a sheet: %s -- %s" % (f.get("file"), f.get("reason"))))


def _pin_command(cohort: str, filename: Optional[str]) -> int:
    """``mousedb-sheets pin`` (filename given) and ``unpin`` (None).

    Every refusal is ONE plain line and exit 1, never a traceback. WHY: the
    pin guard in cohort_sheets.pin_cohort_sheet raises ValueError for a file
    that cannot be the cohort's sheet (another cohort's, a "Copy of ...", a
    name not in the folder), and that would otherwise reach the person as a Python
    traceback. Which files may be pinned is decided there, once; this only
    reports it. The cohort is read by requested_cohort_id first, because the
    guard keeps only a request's trailing number: 'pin PROJAB_01 ...' would
    otherwise pin PROJA_01's sheet."""
    cohort_id, why = requested_cohort_id(cohort)
    try:
        if why:
            raise ValueError(why)
        if filename is None:
            # Says what holds now, never "nothing changed": unpinning also
            # clears a pin whose file has gone, which is a change worth making.
            was = pinned_sheet(cohort_id)
            pin_cohort_sheet(cohort_id, None)
            print(_ascii("unpinned %s%s; the newest of its files is read from now on"
                         % (cohort_id, " (was %s)" % was if was else "")))
            return 0
        cfg = pin_cohort_sheet(cohort_id, filename)
    except (ValueError, ConfigError) as e:
        # ConfigError: a damaged settings file (config.SettingsFileDamaged) --
        # refused, never written over; its message names the file and the copy.
        print(_ascii("[FAIL] %s -- nothing was %s" % (e, "pinned" if filename else "unpinned")))
        return 1
    # The name as recorded (the guard stores a file's real spelling when only
    # the letter case was typed differently), so what is printed is what holds.
    print(_ascii("pinned %s -> %s (in %s)" % (cohort_id, pinned_sheet(cohort_id) or
                                             Path(filename).name, cfg)))
    return 0


def resolve_sheets_folder(folder) -> Tuple[Optional[Path], list, Optional[str]]:
    """What "set the sheets folder to ``folder``" means when ``folder`` may be a
    PARENT of the sheets: ``(folder to record, pick list, why not)``. The tests
    ``mousedb cohort-sheets --set``, ``set-dir`` and the Set sheets folder
    button all apply. WHY tests at all: recording any text was possible once; a
    folder that does not exist, holds no tracking sheet, or is a snapshot was
    saved, and every later status and import then said "no tracking-sheet
    folder is configured" with no hint that the setting itself was the problem.

    * the folder itself holds sheets            -> it is recorded, as before;
    * it holds none but exactly one folder below it does -> that one;
    * it holds none and several folders below do -> no folder yet, and the
      pick list (cohort_sheets.SheetFolder, newest edit first) for a person
      to choose from;
    * nothing holds sheets, the folder is not there, or it is a snapshot or
      archive folder -> no folder, no list, and ``why`` worded for a person.
    The search below is cohort_sheets' own bounded walk: depth-limited, and
    snapshot, archive, backup and trash folders are not entered. The folder is
    judged as an ABSOLUTE path (see the set-dir command)."""
    d = Path(os.path.abspath(str(folder)))
    if not d.is_dir():
        return None, [], "%s is not a folder" % d
    snap = snapshot_folder_of(d)
    if snap:
        return None, [], ("%s is inside the snapshot or archive folder '%s', not the live "
                          "sheets; its copies are out of date" % (d, snap))
    if available_cohorts(d):
        return d, [], None
    below = _cs.sheet_folders_below(d)
    if len(below) == 1:
        return below[0].path, [], None
    if below:
        return None, below, ("%s holds no tracking sheet itself, but %d folders below it do"
                             % (d, len(below)))
    from . import sheet_projects
    return None, [], ("%s holds no tracking sheet, here or in any folder below it "
                      "(sheet names: %s)" % (d, sheet_projects.describe()))


def record_sheets_folder(folder, machine: bool = False) -> Path:
    """Record ``folder`` as the sheets folder: in this person's own settings
    file, or with ``machine=True`` in the file every login on this computer
    shares (the one ``mousedb config --machine`` writes). Returns the file
    written. Raises ConfigError for a damaged file and PermissionError when the
    machine file's folder is writable only by an administrator."""
    if machine:
        from . import config
        return config.set_value("cohort_sheets_dir", str(Path(folder)), machine=True)
    return set_cohort_sheets_dir(folder)


def machine_setting_is_hidden(folder) -> Optional[str]:
    """After a computer-wide setting: the person's own settings file may hold
    a different sheets folder, and that one wins on this login. Returns a
    sentence saying so, else None."""
    try:
        own = _cs._own_config().get("cohort_sheets_dir")
    except ConfigError:
        return None
    if own and os.path.normcase(os.path.abspath(str(own))) != os.path.normcase(
            os.path.abspath(str(folder))):
        return ("[!] your own settings file (%s) names a different sheets folder, %s, and "
                "that one wins on this login; remove it with 'mousedb config --unset "
                "cohort_sheets_dir' to use the computer-wide one" % (CONFIG_PATH, own))
    return None


def print_folder_choices(choices, how_to_set: str) -> None:
    """The pick list printed for a person: one numbered line per folder with
    its cohort count and newest edit, then how to choose one."""
    print("Sheets were found in more than one folder -- choose one:")
    for i, f in enumerate(choices, 1):
        print(_ascii("  [%d] %s" % (i, _cs.describe_sheet_folder(f))))
    print(_ascii("Then run again with that folder: %s" % how_to_set))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="mousedb-sheets", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("status", help="Per-cohort: which file, edited when, imported when, needs import?")
    s.add_argument("--json", action="store_true")
    i = sub.add_parser("import", help="Import the sheets (all cohorts, or --cohort ...)")
    i.add_argument("--cohort", action="append", help="e.g. CNT_05; repeatable")
    i.add_argument("--dry-run", action="store_true")
    i.add_argument("--json", action="store_true")
    i.add_argument("--triggered-by", default="manual")
    i.add_argument("--allow-large-removal", action="store_true",
                   help="with --cohort only: let the import remove or change more of what "
                        "earlier imports wrote than the broken-read guard allows, after "
                        "you have checked the sheet really lost those rows")
    p = sub.add_parser("pin", help="Say which file IS a cohort's sheet")
    p.add_argument("cohort")
    p.add_argument("filename")
    u = sub.add_parser("unpin", help="Forget a pin (newest file wins again)")
    u.add_argument("cohort")
    sd = sub.add_parser("set-dir", help="Where the tracking sheets live (a parent folder "
                                        "is searched below)")
    sd.add_argument("folder", help="the folder holding the sheets, or a folder above it")
    sd.add_argument("--machine", action="store_true",
                    help="record it for every login on this computer, not only yours "
                         "(may need an administrator PowerShell)")
    args = ap.parse_args(argv)
    try:
        return _run(args)
    except ConfigError as e:
        # WHY: a location that is not set, or a settings file that is damaged,
        # comes with a message naming the exact fix; a traceback buried it.
        # One line and exit 1, as `mousedb` itself does (cli.main).
        print(_ascii("[FAIL] %s" % e))
        return 1


def _run(args) -> int:
    """One mousedb-sheets subcommand (main parses and catches ConfigError)."""
    if args.cmd == "status":
        st = status()
        print(json.dumps(st, indent=1, default=str)) if args.json else _print_status(st)
        return 0
    if args.cmd == "import":
        r = import_cohorts(args.cohort, dry_run=args.dry_run, triggered_by=args.triggered_by,
                           allow_large_removal=args.allow_large_removal)
        if args.json:
            print(json.dumps(r, indent=1, default=str))
        else:
            print_import_result(r)
        return 0 if import_succeeded(r) else 1
    if args.cmd in ("pin", "unpin"):
        return _pin_command(args.cohort, args.filename if args.cmd == "pin" else None)
    if args.cmd == "set-dir":
        # Judged and recorded as an ABSOLUTE path. WHY: a folder typed relative
        # to where the command was run passed the tests below and was saved as
        # typed, and the scheduled job and the GUI -- run from elsewhere -- then
        # found no such folder and said "not configured", the very failure these
        # tests exist to stop. os.path.abspath, not resolve(): a mapped drive
        # letter is kept as the person sees it.
        typed = Path(os.path.abspath(args.folder))
        # The folder may be a PARENT of the sheets (resolve_sheets_folder): one
        # folder below holding sheets is used, several make a pick list.
        folder, choices, why = resolve_sheets_folder(typed)
        if choices:
            print(_ascii("[FAIL] %s; the sheets folder setting was not changed" % why))
            print_folder_choices(choices, "mousedb-sheets set-dir%s <folder>"
                                 % (" --machine" if args.machine else ""))
            return 1
        if why:
            print(_ascii("[FAIL] %s; the sheets folder setting was not changed" % why))
            for f in _refused_files(typed) if typed.is_dir() else []:
                print(_ascii("[!] not read as a sheet: %s -- %s" % (f.get("file"), f.get("reason"))))
            return 1
        if folder != typed:
            print(_ascii("found the sheets in %s (below %s)" % (folder, typed)))
        try:
            written = record_sheets_folder(folder, machine=args.machine)
        except ConfigError as e:
            # A damaged settings file is refused, never written over.
            print(_ascii("[FAIL] %s" % e))
            return 1
        except PermissionError as e:
            # The machine file's folder may be writable only by an administrator.
            print(_ascii("[FAIL] could not write the computer-wide settings file: %s -- run "
                         "this from an administrator PowerShell, or leave out --machine to "
                         "set it for yourself only" % e))
            return 1
        print(_ascii("sheets folder %s recorded in %s%s" % (
            folder, written, " (for every login on this computer)" if args.machine else "")))
        if args.machine:
            hidden = machine_setting_is_hidden(folder)
            if hidden:
                print(_ascii(hidden))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
