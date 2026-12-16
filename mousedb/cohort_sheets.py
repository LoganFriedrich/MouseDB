"""Where the lab's source-of-record spreadsheets live, and how to read them.

Two folders, both on a synced share, both READ-ONLY, and neither path in source:

  Cohort tracking sheets -- one workbook per cohort, named by its project's
      pattern (sheet_projects: e.g. ProjectA_NN_Animal_Tracking.xlsx), kept current.
  ASPA animal sheets -- one workbook per cohort letter ("J.xlsx", or the
      letter followed by a description, "K - <description>.xlsx").

Reading either to keep the database current is expected. The rules are that it is
read-only, and that the PATH is configuration rather than code.


Each cohort has one Excel tracking sheet, named by its project's pattern
(mousedb.sheet_projects) -- and it is the source of record for that cohort's animals: subject list, weights,
manual tray and ramp scoring, injury and injection details. ``mousedb import`` reads
them to populate the database.

The location is NOT in this file, and must not be. Two reasons:

  1. It is lab-specific. Another lab running this code keeps its sheets
     somewhere else entirely, and should not have to edit source to say so.
  2. This repository is public. A synced-folder path carries a username, a
     drive letter, and an organization's internal folder names.

So the path lives in local configuration that is never committed. The FILE NAMES
are configuration too (mousedb.sheet_projects, in the lab's settings file on the
shared storage): each project says what its sheets are called, and this module
asks there, so a second project's sheets are recognized too.

Resolution order, first hit wins:

  1. ``MOUSEDB_COHORT_SHEETS`` environment variable.
  2. ``cohort_sheets_dir`` in the settings in force: this person's own
     ``~/.mousedb/config.json`` laid over the machine settings file every
     login on the computer shares (mousedb.config; set it there with
     ``mousedb config --machine --set cohort_sheets_dir <path>``). The pins
     and ``aspa_data_dir`` are read the same way. Writes (set-dir, pins) go
     to the person's own file only.
  3. Nothing -- and callers say so loudly, with instructions, and WHY:
     cohort_sheets_dir_state tells "not set" from "set but unreachable"
     (drive not connected) from "reachable but no sheet in it" from "a
     settings file is damaged".

A damaged settings file is never read as empty and never written over
(mousedb.config.SettingsFileDamaged): losing it would otherwise lose every pin.

There is deliberately no built-in fallback path. The previous arrangement was a
hardcoded default on the ``import`` command pointing at a directory that had since
been moved. The command found no files and reported that as though there were
none to import, and anyone going looking found old snapshot copies of the sheets
in an archive folder instead -- which are stale. A snapshot copy can be a
fraction of the live sheet's size, with an empty subject table and none of the
scoring, weights or surgery details recorded since it was taken; read as the
source, it says a cohort has no data when it has plenty. A wrong default that
silently resolves is worse than no default, because it produces a confident
wrong answer.

WHICH FILES COUNT AS A SHEET. A file is a cohort's sheet only if its name
STARTS with a configured project's sheet name up to ``.xlsx`` (the cohort id is
then that project's code and the number in the name); anything may
sit between ("...Tracking1.xlsx", "...Tracking (2).xlsx"), and when a cohort has
more than one such file a person pins the right one (pin_cohort_sheet). Not
sheets, however named: Excel lock files (``~$...``), anything that merely
CONTAINS the name ("Copy of ...", a note or another program's file beside the
sheets), and the derived files mousedb's own tools write named after a sheet
(``_ODC``, ``_summary_matrix``, ``_updated``, ``_fixed`` anywhere after the
sheet's name). Refused files are not hidden: refused_sheet_files lists them with
the reason, ``mousedb cohort-sheets`` prints that list, and a refused name cannot
be pinned.

PINS. When a cohort has more than one candidate file, a person says which one
IS the sheet (pin_cohort_sheet; the Tracking Sheets tab's "This is the sheet"
button). A pin must name one of that cohort's files when it is made. If the
pinned file later goes (renamed, moved, deleted), the pin is BROKEN: the cohort
falls back to its newest file exactly as if it were unpinned. That fallback
must never be silent: a silent fallback lets the status say "pinned" while a
file nobody had chosen is imported. broken_pins names each broken pin and the
file being read instead; ``mousedb cohort-sheets`` prints it, and any status
display must neither call a broken pin "pinned" nor leave it unsaid.
pinned_sheet returns the RECORD as stored, broken or not, so a display can
tell the two apart.

READ-ONLY. The configured folder is a synced share holding the records people
edit. Nothing in this module writes into it -- not the sheets, not a sibling
file, not a lock file. Everything here reads; fetch_cohort_sheet exists
precisely so that a tool which might open a workbook for writing gets a copy in
its own working directory instead.

Three things in mousedb are BUILT to write into the folder. The first is the
FIX THESE file: after every import that writes, every cohort with something a
person must fix in its sheet (attention.py: a date read as a typo, a failed
import, a video the reaching pipeline cannot check against the hand scores) gets
its lines in the one workbook "!! FIX THESE.xlsx" beside the sheets (a Cohort
column to filter on), and with nothing left for any cohort the file is removed.
WHY there: that folder is where the sheet is opened and
fixed. It never touches the sheet, and its name can never be read as one
(a sheet name must START with a project's pattern, and "!! " starts none). The
second is the Tracking
Sheets tab's "New cohort sheet..." button (gui.sheets_tab.new_sheet). When a
person clicks it and types a new cohort's name and start date, it runs
``cohort_tools.make_sheets --new --output-dir <the configured folder>``, which
creates that cohort's empty workbook there -- the folder is where the new sheet
will be kept, so that is where it is made. That
write never replaces or sits beside an existing workbook of the cohort, and
never closes Excel (cohort_tools.make_sheets, "A NEW SHEET NEVER REPLACES A
FILE"). The third is the day-summary fill (cohort_tools.fill_summaries,
``mousedb-fill-summaries``): for a cohort still being tested it writes the
day summaries worked out from the pellet scores into that cohort's own
workbook -- the summary rows of 3c_Manual_Summary and the animal-by-day cells
of 3f_Summary_Values, nothing else. WHY in the sheet itself: those two tabs
are where people look at the days, and filling them by pasting fell behind
and went stale. It writes single cells into the file without re-saving the
workbook, keeps the version from before under the setting
``sheet_versions_dir`` (outside this folder), and leaves alone a workbook
that is open or was changed in the last half hour. Nothing else may write
there.

Other tools write wherever they are pointed or run from, so pointed at the
live folder, or run from inside it, they would write there too -- which is
why they must never be. odc_builder and summary_matrix write NEXT TO their
``--source``; ``make_sheets --fix --output-dir`` writes under the input's own
name (into the live folder, that replaces the sheet), and without
``--output-dir`` make_sheets writes into a "generated" folder under the
current directory; update_sheets writes into a "processed" folder under the
current directory (or ``--output-dir``); ``mousedb-reorganize --dir`` writes its CSV
next to the workbooks it read (default: the current directory). Run them on a
fetched copy, from a working directory of their own, never in the sheets
folder. (A derived workbook that lands in the folder anyway is refused as a
sheet -- see above.)

Setup:
    mousedb cohort-sheets --discover        # find it and save it
    mousedb cohort-sheets --set "<path>"    # or say where it is
    mousedb cohort-sheets                   # show what is configured

Usage:
    from mousedb.cohort_sheets import cohort_sheets_dir, find_cohort_sheet

    d = cohort_sheets_dir()                          # None if unconfigured
    p = find_cohort_sheet("PROJA_05")                  # the live sheet
    fresh = fetch_cohort_sheet("PROJA_05", work_dir)   # a working copy to read
"""

from __future__ import annotations

import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, NamedTuple, Optional, Tuple

CONFIG_PATH = Path.home() / ".mousedb" / "config.json"
ENV_VAR = "MOUSEDB_COHORT_SHEETS"

# WHICH NAMES ARE SHEETS comes from sheet_projects (the lab's settings). Each
# project's pattern is anchored at the START of the name. WHY: matching would otherwise
# be an unanchored search, so ANY file whose name merely CONTAINED the pattern
# became a candidate -- "Copy of <sheet>", an Excel lock file "~$<sheet>", the
# "._<sheet>" shadow file a Mac leaves on a network share, a note another tool
# drops beside the sheets -- and with no pin the NEWEST candidate is the one
# imported, so the newest stray file silently became the cohort's sheet.
#
# The tail after the pattern stays open on purpose: real, in-use sheets carry
# suffixes ("..._Animal_Tracking1.xlsx", "..._Animal_Tracking(<a note of where
# or when it was edited>).xlsx", a "(2)" copy), and those must stay visible as
# candidates so a person can pin the right one rather than lose one unseen.
from . import sheet_projects as _projects

# Files this package's OWN tools write next to a sheet, named after it:
# cohort_tools.odc_builder "<sheet>_ODC.xlsx", cohort_tools.summary_matrix
# "<sheet>_summary_matrix.xlsx", cohort_tools.update_sheets "<sheet>_updated.xlsx",
# and older cohort_tools.make_sheets "<sheet>_fixed.xlsx". WHY refuse them: they
# start with the sheet's own name, so anchoring alone does not exclude them, and
# being written AFTER the sheet they are the newest candidate -- exactly the one
# an unpinned import would read. They are derived outputs, never the record.
#
# Looked for ANYWHERE in the tail, not only at its start. WHY: each tool appends
# its marker to the source's full stem, so for a sheet that already carries a
# suffix ("..._Animal_Tracking1.xlsx") the output is "..._Animal_Tracking1_ODC.xlsx"
# -- the marker sits after the "1" -- and a download or sync copy can add more
# after the marker ("_ODC(1)"). Checking only the start let those through.
_DERIVED_TAILS = ("_odc", "_summary_matrix", "_updated", "_fixed")


def _sheet_verdict(name: str) -> Tuple[Optional[str], Optional[str]]:
    """Decide what a file name is, in one place for every caller.

    Returns ``(cohort_id, None)`` for a tracking sheet ("PROJA_05"),
    ``(None, reason)`` for a file that looks like one but is refused (the
    reason is worded for a person), and ``(None, None)`` for anything else.
    """
    cohort_id, tail, clash = _projects.match(name)
    if clash:
        return None, clash
    if cohort_id:
        if any(mark in tail.lower() for mark in _DERIVED_TAILS):
            return None, ("written by a mousedb tool FROM the sheet (an export or a "
                          "fixed/updated copy), not the sheet itself")
        return cohort_id, None
    if not _projects.resembles(name):
        return None, None
    if name.startswith("~"):
        # Excel creates "~$<name>" while a workbook is open and deletes it on
        # close. It is a few bytes of owner name, never a workbook.
        return None, "Excel lock file -- someone has the workbook open; not a workbook"
    return None, ("the name does not START with its project's sheet name "
                  "(a copy, a note, or another program's file); if it really is "
                  "the cohort's sheet, rename it so it does")


def _sheet_cohort(name: str) -> Optional[str]:
    """The cohort id ("PROJA_05") if ``name`` is a tracking sheet, else None."""
    return _sheet_verdict(name)[0]


# Never read a tracking sheet from a folder like these. A snapshot that looks
# like a source is worse than no copy at all -- see the module docstring.
_NOT_A_SOURCE = ("_archive", "old_cohort_scripts", "generated", "archive", "backup")

# Words that make a folder a dump rather than a source, wherever they sit in
# its name ("... trash", "Recycle.Bin", "trash_2024"). A word, not a substring,
# so a folder that merely contains the letters is still searched.
_NOT_A_SOURCE_WORDS = ("trash", "recycle", "recycled", "recyclebin")


def _is_not_a_source(name: str) -> bool:
    """True for a folder NAME that is a snapshot, archive, backup or trash."""
    low = name.lower()
    if low in _NOT_A_SOURCE:
        return True
    return any(w in _NOT_A_SOURCE_WORDS for w in re.split(r"[^a-z0-9]+", low) if w)


# How deep to look under a search root when discovering. The sheets sit a few
# folders down in a synced drive; this is not a whole-disk crawl.
_DISCOVER_MAX_DEPTH = 6


# ---------------------------------------------------------------------------
# configuration
# ---------------------------------------------------------------------------

def _own_config() -> dict:
    """This person's own settings file (CONFIG_PATH) only -- what the writers
    below change. Raises config.SettingsFileDamaged when it is damaged."""
    from . import config as _config
    return _config.read_settings_file(CONFIG_PATH)


def _read_config() -> dict:
    """The settings in force: the machine settings file shared by every login
    on this computer, with this person's own file laid over it key by key --
    the SAME merge mousedb.config uses for every other setting.

    WHY merged: this would otherwise read the person's own file only, while the rest of
    mousedb read both. A sheets folder (or pin, or ASPA folder) set once for
    the whole computer with ``mousedb config --machine --set`` was therefore
    invisible here: every other login -- and the scheduled jobs, if they run
    as one -- had "no sheets folder" while the Setup tab showed one set.

    Raises config.SettingsFileDamaged when either file is damaged, never
    reading it as "nothing set" (see that class for what that would otherwise cost).
    """
    from . import config as _config
    return _config.merge_settings(_config.read_machine_config(), _own_config())


def _update_own_config(change) -> Path:
    """Change this person's own settings file through mousedb.config's one
    writer: a damaged file is refused (and copied aside), never overwritten;
    the write is a temporary file swapped in. Only the person's own file is
    read and written, so the machine file's values are never copied into it."""
    from . import config as _config
    return _config.update_settings_file(CONFIG_PATH, change)


def set_cohort_sheets_dir(path) -> Path:
    """Record where this machine's cohort sheets are, in this person's own
    settings file. Returns the config path."""
    value = str(Path(path))
    return _update_own_config(lambda cfg: cfg.__setitem__("cohort_sheets_dir", value))


# Why a configured folder is not in use, as cohort_sheets_dir_state reports it.
DIR_OK = "ok"                    # set, reachable, holds a sheet
DIR_UNSET = "unset"              # nothing set anywhere
DIR_UNREACHABLE = "unreachable"  # set, but that folder cannot be reached
DIR_NO_SHEET = "no_sheet"        # set and reachable, but holds no sheet
DIR_DAMAGED = "damaged"          # a settings file that would say is damaged


def _folder_state(env_var: str, key: str, is_sheet) -> Tuple[Optional[Path], str, Optional[str]]:
    """(folder or None, reason, the value as set) for a sheets-type folder.

    The environment variable is tried first, then the merged settings, and the
    first one that names a usable folder wins (as before). When none does, the
    reason is the FIRST one set -- the one a person would expect in force --
    unless a settings file is damaged, which is said first."""
    try:
        cfg_value = _read_config().get(key)
    except Exception as e:  # config.SettingsFileDamaged; its message names the file
        cfg_value, damaged = None, str(e)
    else:
        damaged = None
    first = None
    for raw in (os.environ.get(env_var), cfg_value):
        if not raw:
            continue
        d = Path(raw)
        try:
            if not d.is_dir():
                reason = DIR_UNREACHABLE
            elif any(is_sheet(f.name) for f in d.iterdir()):
                return d, DIR_OK, str(raw)
            else:
                reason = DIR_NO_SHEET
        except OSError:
            reason = DIR_UNREACHABLE
        if first is None:
            first = (None, reason, str(raw))
    if damaged:
        # Said before any other reason: the damaged file may well hold the
        # folder that is wanted, so "unreachable" or "not set" would mislead.
        return None, DIR_DAMAGED, damaged
    if first is not None:
        return first
    return None, DIR_UNSET, None


def cohort_sheets_dir_state() -> Tuple[Optional[Path], str, Optional[str]]:
    """(folder or None, reason, raw) for the tracking-sheet folder.

    reason is DIR_OK (folder returned), DIR_UNSET, DIR_UNREACHABLE (set, but
    the folder is not there or cannot be read -- an unmapped drive, a share
    that is down, a renamed folder), DIR_NO_SHEET (reachable, but nothing in it
    is named as a sheet) or DIR_DAMAGED (a settings file is damaged; raw is
    then the message naming it). raw is the value as set (or that message).

    WHY this exists: cohort_sheets_dir answers only "a folder, or None", and
    every caller turned None into "no folder is configured". A folder that was
    set correctly but sat on a drive that was not connected was reported as
    never set -- sending the person to set again what was already right,
    instead of to reconnect the drive. Status and import messages are worded
    from this reason instead.
    """
    return _folder_state(ENV_VAR, "cohort_sheets_dir", _sheet_cohort)


def cohort_sheets_dir() -> Optional[Path]:
    """The configured directory of live cohort tracking sheets, or None.

    Returns a directory only if it exists AND actually contains a tracking
    sheet: an empty directory of the right name is not the right directory.
    For WHY there is none, ask cohort_sheets_dir_state(). A damaged settings
    file raises config.SettingsFileDamaged rather than reading as None.
    """
    d, reason, raw = cohort_sheets_dir_state()
    if reason == DIR_DAMAGED:
        _raise_damaged()
    return d


def _raise_damaged():
    """Re-read the settings so the damaged file raises its own exception
    (with the file named and the fix) for a caller that expects a folder."""
    _read_config()


def describe_dir_state(reason: str, raw: Optional[str], what: str = "tracking-sheet folder",
                       how_to_set: str = "mousedb-sheets set-dir <folder>") -> Optional[str]:
    """One sentence for a person saying why there is no usable ``what``, worded
    from cohort_sheets_dir_state's reason; None when it is in use."""
    if reason == DIR_OK:
        return None
    if reason == DIR_UNSET:
        return "no %s is set (%s)" % (what, how_to_set)
    if reason == DIR_UNREACHABLE:
        return ("the %s is set to %s, but that folder cannot be reached -- is the drive "
                "or network share connected, and is the folder still there? (The "
                "setting itself was not changed.)" % (what, raw))
    if reason == DIR_NO_SHEET:
        return ("the %s is set to %s and can be reached, but nothing in it is named as a "
                "sheet" % (what, raw))
    if reason == DIR_DAMAGED:
        return "the %s cannot be read from the settings: %s" % (what, raw)
    return "the %s is not in use (%s)" % (what, reason)


# ---------------------------------------------------------------------------
# discovery -- convenience for first run, no lab-specific paths
# ---------------------------------------------------------------------------

def _search_roots() -> List[Path]:
    """Generic places a synced lab folder tends to live on this machine."""
    roots = []
    for var in ("OneDrive", "OneDriveCommercial", "OneDriveConsumer", "USERPROFILE", "HOME"):
        v = os.environ.get(var)
        if v:
            roots.append(Path(v))
    seen, out = set(), []
    for r in roots:
        if r.exists() and str(r).lower() not in seen:
            seen.add(str(r).lower())
            out.append(r)
    return out


def _walk_sheet_folders(roots):
    """Yield ``(folder, [sheet file names])`` for every folder at or below the
    roots that holds a tracking sheet. The ONE bounded walk behind discover
    and sheet_folders_below: snapshot, archive, backup and trash folders and
    hidden ones are not entered, and it goes at most _DISCOVER_MAX_DEPTH
    folders down from each root."""
    seen = set()
    for root in roots:
        root = Path(root)
        base_depth = len(root.parts)
        for dirpath, dirnames, filenames in os.walk(root):
            d = Path(dirpath)
            if len(d.parts) - base_depth >= _DISCOVER_MAX_DEPTH:
                dirnames[:] = []
                continue
            dirnames[:] = [n for n in dirnames
                           if not n.startswith(".") and not _is_not_a_source(n)]
            sheets = [n for n in filenames if _sheet_cohort(n)]
            if sheets and str(d).lower() not in seen:
                seen.add(str(d).lower())
                yield d, sheets


def discover(extra_roots=()) -> List[Path]:
    """Directories on this machine that hold cohort tracking sheets.

    Bounded-depth walk of the search roots (those given, then the generic
    places a synced folder tends to live). Snapshot and trash folders are
    excluded.
    """
    roots = [Path(r) for r in extra_roots] + _search_roots()
    return [d for d, _ in _walk_sheet_folders(roots)]


class SheetFolder(NamedTuple):
    """One folder that holds tracking sheets, as shown in a pick list."""
    path: Path
    cohorts: List[str]       # cohort ids with a sheet here, sorted
    newest: Optional[float]  # modification time of the most recently edited sheet


def sheet_folders_below(root) -> List[SheetFolder]:
    """Every folder at or below ``root`` that holds tracking sheets, the one
    edited most recently first. Same walk, same exclusions as discover."""
    return sheet_folders_in([root])


def sheet_folders_in(roots=None) -> List[SheetFolder]:
    """sheet_folders_below for several roots; None means the generic places a
    synced folder tends to live on this machine (the ones discover searches)."""
    out = []
    for d, names in _walk_sheet_folders(_search_roots() if roots is None else roots):
        cohorts = sorted({_sheet_cohort(n) for n in names})
        mtimes = []
        for n in names:
            try:
                mtimes.append((d / n).stat().st_mtime)
            except OSError:
                pass
        out.append(SheetFolder(d, cohorts, max(mtimes) if mtimes else None))
    return sorted(out, key=lambda f: f.newest or 0.0, reverse=True)


def describe_sheet_folder(f: SheetFolder) -> str:
    """One line for a pick list: the folder, how many cohorts it holds a sheet
    for, and when the newest of them was last edited. ASCII only."""
    when = ("never" if f.newest is None else
            datetime.fromtimestamp(f.newest).strftime("%Y-%m-%d %H:%M"))
    n = len(f.cohorts)
    return _ascii("%s  (%d cohort%s, newest edit %s)" % (f.path, n, "" if n == 1 else "s", when))


# ---------------------------------------------------------------------------
# lookups
# ---------------------------------------------------------------------------

def is_stale_source(path) -> bool:
    """True if this path is a snapshot folder rather than the live sheets."""
    return any(_is_not_a_source(p) for p in Path(path).parts)


def _cohort_key(cohort: str) -> Optional[str]:
    """The cohort id a request names: 'PROJA_05' / 'proja05' -> 'PROJA_05'.

    A bare number ('5', '05') names a cohort only while exactly one project is
    configured: with two, '05' could be either project's cohort 05, and a guess
    would import the wrong animals. WHY not "the trailing number" as before:
    that read 'PROJAB_02' as cohort 02 of ANY project, so a second project's
    cohort would have been given the first project's cohort-02 sheet."""
    t = str(cohort).strip()
    m = re.fullmatch(r"([A-Za-z]+)_?(\d{1,2})", t)
    if m:
        return "%s_%02d" % (m.group(1).upper(), int(m.group(2)))
    if re.fullmatch(r"\d{1,2}", t):
        projects = list(_projects.definitions())
        return "%s_%02d" % (projects[0], int(t)) if len(projects) == 1 else None
    return None


def cohort_sheet_candidates(cohort: str, sheets_dir=None) -> List[Path]:
    """EVERY file in the folder whose name STARTS with this cohort's sheet name
    (a ``(2).xlsx``, a dated copy, a draft...), newest first. Excel lock files
    (``~$...``), copies named "Copy of ...", and files mousedb's own tools write
    beside a sheet are not candidates -- refused_sheet_files lists them.
    More than one candidate is a question for a person -- see pin_cohort_sheet."""
    d = Path(sheets_dir) if sheets_dir else cohort_sheets_dir()
    if d is None:
        return []
    n = _cohort_key(cohort)
    if n is None:
        return []
    hits = []
    try:
        for f in d.iterdir():
            if _sheet_cohort(f.name) == n:
                hits.append(f)
    except OSError:
        return []
    return sorted(hits, key=lambda p: p.stat().st_mtime, reverse=True)


def _ascii(text) -> str:
    """``text`` with anything outside ASCII escaped (an en dash becomes
    ``\\u2013``). WHY: file names come from disk and may hold any character,
    and messages built from them are printed to Windows consoles that crash on
    non-ASCII -- escaped, a name is still recognisable and never a crash."""
    return str(text).encode("ascii", "backslashreplace").decode("ascii")


def _stored_pin(cohort_id: str) -> Optional[str]:
    """The file name recorded for cohort ``cohort_id`` ("PROJA_05") in local config."""
    return (_read_config().get("pinned_sheets") or {}).get(cohort_id)


def pinned_sheet(cohort: str) -> Optional[str]:
    """The filename a person pinned for this cohort ("it's this one"), or None.

    This is the RECORD, whether or not that file is still there -- a status
    display compares it with the cohort's files to tell a pin in force from a
    broken one (see broken_pins)."""
    n = _cohort_key(cohort)
    return _stored_pin(n) if n else None


def pin_cohort_sheet(cohort: str, filename: Optional[str], sheets_dir=None) -> Path:
    """Record which of several matching files IS the cohort's sheet.

    WHY: when a cohort matches more than one file, silently taking the newest
    was a guess nobody could see. The person who knows which file is real
    says so once; it is remembered in local config (never in source, never on
    the share) and shown in every status listing. ``filename=None`` unpins.

    A name that is not this cohort's sheet name (a typo, another cohort's
    sheet, a file refused by the naming rule such as "Copy of ...") raises
    ValueError and nothing is recorded. So does a correctly shaped name that
    is not in the sheets folder (a typo of a real variant, a file since
    renamed), whenever the folder can be read; the message lists the files
    the cohort does have. WHY: find_cohort_sheet only honors a pin that names
    one of the cohort's candidates, so such a pin would be broken from the
    moment it was made -- stored, then ignored, with the newest file imported.
    A name that differs from a real file only in letter case is stored as the
    file's real name, so it matches exactly afterwards.
    Returns the config path."""
    n = _cohort_key(cohort)
    if n is None:
        raise ValueError("not a cohort: %r" % cohort)
    name = Path(filename).name if filename else None
    if name and _sheet_cohort(name) != n:
        proj = _projects.project_of(n)
        why = _sheet_verdict(name)[1] or (
            "it is not named as cohort %s's sheet (%s)"
            % (n, proj.file_name(n.rsplit("_", 1)[1]).replace(".xlsx", "...xlsx")
               if proj else "no sheet name is set for project %s" % n.rsplit("_", 1)[0]))
        raise ValueError(_ascii("cannot pin %r as the sheet for cohort %s: %s" % (name, n, why)))
    if name:
        d = Path(sheets_dir) if sheets_dir else cohort_sheets_dir()
        if d is not None:
            have = [c.name for c in cohort_sheet_candidates(n, sheets_dir=d)]
            if name not in have:
                same = [h for h in have if h.lower() == name.lower()]
                if len(same) != 1:
                    raise ValueError(_ascii(
                        "cannot pin %r as the sheet for cohort %s: no file of that name "
                        "is in the sheets folder. The files for cohort %s are: %s"
                        % (name, n, n, ", ".join(have) if have else "(none)")))
                name = same[0]
    def change(cfg):
        # This person's own file only (never the merged view, which would copy
        # the machine file's settings into it). An unpin that leaves no pin
        # drops the key, so an empty set of pins never hides the machine
        # file's pins (a person's own key wins over the machine's whole).
        pins = cfg.setdefault("pinned_sheets", {})
        if name:
            pins[n] = name
        else:
            pins.pop(n, None)
        if not pins:
            cfg.pop("pinned_sheets", None)
    return _update_own_config(change)


def find_cohort_sheet(cohort: str, sheets_dir=None) -> Optional[Path]:
    """The live tracking sheet for a cohort, or None.

    A pinned file wins if it is still one of the cohort's files. Otherwise --
    no pin, or a BROKEN pin (the pinned file renamed, moved or deleted) --
    where a cohort has more than one file (``..._Animal_Tracking1.xlsx``,
    dated variants), the most recently modified is used. Neither case may
    pass silently: callers that show status list every candidate
    (``cohort_sheet_candidates``) and say when a pin is broken
    (``broken_pins`` names the pinned file and the file read instead).
    """
    hits = cohort_sheet_candidates(cohort, sheets_dir=sheets_dir)
    if not hits:
        return None
    pin = pinned_sheet(cohort)
    if pin:
        for h in hits:
            if h.name == pin:
                return h
        # The pin names no candidate any more: fall back to the newest, as if
        # unpinned. broken_pins reports exactly this case, so it is not silent.
    return hits[0]


def fetch_cohort_sheet(cohort: str, dest_dir, sheets_dir=None) -> Optional[Path]:
    """Copy a cohort's live sheet into ``dest_dir`` and return the copy.

    A copy, because these live in a synced folder: reading in place competes
    with the sync, and opening one for writing can block a colleague. Returns
    None if the sheet cannot be found.
    """
    src = find_cohort_sheet(cohort, sheets_dir=sheets_dir)
    if src is None:
        return None
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    shutil.copy2(src, dest)
    return dest


def available_cohorts(sheets_dir=None) -> List[str]:
    """Cohort ids that have a live tracking sheet, e.g. ['PROJA_00', 'PROJA_01',
    'PROJAB_02'] -- ids, not numbers, since two projects may each have a 02."""
    d = Path(sheets_dir) if sheets_dir else cohort_sheets_dir()
    if d is None:
        return []
    found = set()
    try:
        for f in d.iterdir():
            n = _sheet_cohort(f.name)
            if n:
                found.add(n)
    except OSError:
        return []
    return sorted(found)


def refused_sheet_files(sheets_dir=None) -> List[Tuple[str, str]]:
    """Files in the sheets folder that LOOK like a tracking sheet but are not
    read, each as ``(file name, reason)``, sorted by name.

    WHY this exists: refusing a file is a decision, and a decision nobody can
    see is a silent drop. If a cohort's real sheet were ever saved under a name
    that is refused (say "Copy of ..."), the cohort would simply stop being
    imported; this list is what lets a status display say why.

    Only files the NAMING RULE refuses belong here: callers treat a name in
    this list as "never import this file". A broken pin is a different fact
    about a different thing (a pin, not a file) and is reported by
    broken_pins.
    """
    d = Path(sheets_dir) if sheets_dir else cohort_sheets_dir()
    if d is None:
        return []
    out = []
    try:
        for f in d.iterdir():
            reason = _sheet_verdict(f.name)[1]
            if reason:
                out.append((f.name, reason))
    except OSError:
        return []
    return sorted(out)


def broken_pins(sheets_dir=None) -> List[dict]:
    """Every BROKEN pin: a file a person pinned as a cohort's sheet that is no
    longer one of that cohort's files in the sheets folder. Sorted by cohort.

    Each is ``{"cohort_id", "pinned", "reading", "why"}``: the pinned file
    name; the file the cohort is reading instead (its newest file, exactly as
    if nothing were pinned -- or None when it has no file at all); and one
    sentence for a person saying what happened and what to do.

    WHY this exists: find_cohort_sheet honors a pin only while it names one
    of the cohort's files, and when the pinned file was renamed, moved or
    deleted it fell back to the newest file WITHOUT notice -- the status went
    on saying the cohort was pinned while a file nobody had chosen was the one
    imported. This is the notice. A pin recorded before the naming rule
    refused its file, or on another cohort's sheet, is broken the same way.
    """
    d = Path(sheets_dir) if sheets_dir else cohort_sheets_dir()
    if d is None:
        return []
    try:
        present = {f.name for f in d.iterdir()}
    except OSError:
        return []
    out = []
    pins = _read_config().get("pinned_sheets") or {}
    for key in sorted(pins):
        pin, n = pins.get(key), _cohort_key(key)
        if not pin or n is None:
            continue
        cands = cohort_sheet_candidates(n, sheets_dir=d)
        if any(c.name == pin for c in cands):
            continue          # in force: nothing to say
        cid = n
        refusal = _sheet_verdict(pin)[1]
        if pin not in present:
            cause = "is no longer in the sheets folder (renamed, moved or deleted)"
        elif refusal:
            cause = "is in the folder but is not read as a sheet: %s" % refusal
        else:
            cause = "is not named as cohort %s's sheet" % n
        reading = cands[0].name if cands else None
        if reading:
            now = ("so %s is reading %s instead (its newest file, as if nothing "
                   "were pinned)" % (cid, reading))
            fix = ("in the Tracking Sheets tab select %s and press 'This is the "
                   "sheet', or run 'mousedb-sheets pin %s <file>' (or "
                   "'mousedb-sheets unpin %s')" % (cid, cid, cid))
        else:
            # WHY a different instruction: a cohort with no file has no row in
            # the Tracking Sheets tab to select, and a pin can only name a file
            # that is there -- so the only moves are to put the workbook back
            # or to drop the pin.
            now = "and %s has no other file, so it has no sheet to read" % cid
            fix = ("put the workbook back in the sheets folder (under the pinned "
                   "name the pin holds again; under another, pin that file), or, "
                   "if the cohort is gone for good, run 'mousedb-sheets unpin %s'"
                   % cid)
        out.append({
            "cohort_id": cid, "pinned": pin, "reading": reading,
            "why": "%s is pinned to %s, which %s; %s. To fix: %s." % (
                cid, pin, cause, now, fix),
        })
    return out


# ---------------------------------------------------------------------------
# ASPA animal sheets
# ---------------------------------------------------------------------------

ASPA_ENV_VAR = "MOUSEDB_ASPA_DATA"

# "J.xlsx", "K - <description>.xlsx", and an older form with a prefix,
# "OptD - <description> - <more>.xlsx". A cohort letter, optionally behind an
# "Opt" prefix, optionally followed by a description.
#
# The "Opt" prefix is not part of the cohort letter: some workbooks kept it
# from an earlier naming scheme. Matching only a bare letter silently lost every
# cohort whose workbook carries it.
_ASPA_RE = re.compile(r"^(?:Opt)?([A-Z])(?:\s*-\s*.+)?\.xlsx?$", re.I)


def _aspa_file_letter(name: str):
    m = _ASPA_RE.match(name)
    return m.group(1).upper() if m else None


def aspa_data_dir_state() -> Tuple[Optional[Path], str, Optional[str]]:
    """(folder or None, reason, raw) for the ASPA animal sheets folder -- the
    same reasons as cohort_sheets_dir_state, for the same reason."""
    return _folder_state(ASPA_ENV_VAR, "aspa_data_dir", _aspa_file_letter)


def aspa_data_dir() -> Optional[Path]:
    """The configured folder of ASPA animal sheets, or None (merged settings,
    like every other setting). A damaged settings file raises."""
    d, reason, raw = aspa_data_dir_state()
    if reason == DIR_DAMAGED:
        _raise_damaged()
    return d


def set_aspa_data_dir(path) -> Path:
    """Record where this machine's ASPA animal sheets are, in this person's
    own settings file."""
    value = str(Path(path))
    return _update_own_config(lambda cfg: cfg.__setitem__("aspa_data_dir", value))


def aspa_letter(cohort) -> Optional[str]:
    """The ASPA cohort letter for anything that names a cohort.

    ASPA animals are named ``{letter}{subject:2d}`` (J11). The pipeline needs
    ``{letters}{cohort:2d}{subject:2d}``, so ids are encoded with
    **cohort number = the letter's alphabet position**: J11 -> ASPA1011. A rule
    rather than a lookup, so it reconstructs itself if any table is lost.

    Accepts 'J', 10, '10', 'ASPA_10', 'ASPA_10_11', 'ASPA1011'.
    """
    t = str(cohort).strip().upper()
    m = re.fullmatch(r"[A-Z]", t)
    if m:
        return t
    m = re.search(r"ASPA_?(\d{2})", t) or re.fullmatch(r"(\d{1,2})", t)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 26:
            return chr(ord("A") + n - 1)
    return None


def aspa_cohort_number(letter: str) -> Optional[str]:
    """'J' -> '10'. The inverse of :func:`aspa_letter`."""
    t = str(letter).strip().upper()
    return "%02d" % (ord(t) - ord("A") + 1) if re.fullmatch(r"[A-Z]", t) else None


def find_aspa_sheet(cohort, data_dir=None) -> Optional[Path]:
    """The ASPA animal workbook for a cohort, or None.

    ``cohort`` may be the letter, the encoded number, or a full animal id.
    """
    d = Path(data_dir) if data_dir else aspa_data_dir()
    if d is None:
        return None
    letter = aspa_letter(cohort)
    if letter is None:
        return None
    hits = []
    try:
        for f in d.iterdir():
            if _aspa_file_letter(f.name) == letter and not f.name.startswith("~"):
                hits.append(f)
    except OSError:
        return None
    return max(hits, key=lambda p: p.stat().st_mtime) if hits else None


def available_aspa_cohorts(data_dir=None) -> List[str]:
    """Cohort letters that have an ASPA animal sheet, e.g. ['G','H','I','J']."""
    d = Path(data_dir) if data_dir else aspa_data_dir()
    if d is None:
        return []
    found = set()
    try:
        for f in d.iterdir():
            L = _aspa_file_letter(f.name)
            if L and not f.name.startswith("~"):
                found.add(L)
    except OSError:
        return []
    return sorted(found)


def fetch_aspa_sheet(cohort, dest_dir, data_dir=None) -> Optional[Path]:
    """Copy an ASPA cohort's workbook into ``dest_dir``. Read-only at the source."""
    src = find_aspa_sheet(cohort, data_dir=data_dir)
    if src is None:
        return None
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    shutil.copy2(src, dest)
    return dest


def describe() -> str:
    """What is configured, or how to configure it. For --help and for saying so
    out loud when an import finds nothing."""
    lines = []
    # Said first: with no project's sheet name set, NO file is a sheet, and the
    # folder itself then reads as "not configured" -- the real cause must be
    # named, not the symptom.
    try:
        lines.append("Sheet names by project: %s" % _projects.describe())
    except ValueError as e:
        lines.append("Sheet names by project: UNREADABLE -- %s" % e)
    d, d_reason, d_raw = cohort_sheets_dir_state()
    if d is not None:
        cohorts = available_cohorts(d)
        lines.append("Cohort tracking sheets: %s" % d)
        lines.append("  cohorts with a sheet: %s"
                     % (", ".join(cohorts) if cohorts else "(none)"))
        # Said out loud so that a sheet saved under a refused name shows up
        # here, rather than its cohort quietly dropping out of the import --
        # and a pin whose file has gone, rather than its cohort quietly
        # reading a file nobody chose. Each said once, here. (Escaped to
        # ASCII with everything else on the way out -- see the return.)
        for name, reason in refused_sheet_files(d):
            lines.append("  NOT read: %s -- %s" % (name, reason))
        for b in broken_pins(d):
            lines.append("  PIN BROKEN: %s" % b["why"])
    a, a_reason, a_raw = aspa_data_dir_state()
    if a is not None:
        letters = available_aspa_cohorts(a)
        lines.append("ASPA animal sheets: %s" % a)
        lines.append("  cohorts with a sheet: %s"
                     % (", ".join(letters) if letters else "(none)"))
    # Everything returned is escaped to ASCII, not only the file names. WHY:
    # this text is printed to Windows consoles and task logs that crash on
    # non-ASCII, and the folder paths and the config path (which holds the
    # user's home folder name) come from the machine and may hold any
    # character just as file names may. Escaped, a path is still
    # recognisable; unescaped, one accented letter is a crash.
    # A folder that IS set but cannot be used is said as such, with the value
    # set. WHY: these would otherwise read "not configured" whatever the cause, and a
    # person whose drive was merely disconnected was sent to set again a
    # folder that was set correctly.
    if d is None and d_reason != DIR_UNSET:
        lines.append("")
        lines.append("Cohort tracking sheets: NOT IN USE -- %s." % describe_dir_state(
            d_reason, d_raw, how_to_set="mousedb cohort-sheets --set <path>"))
    if a is None and a_reason != DIR_UNSET:
        lines.append("")
        lines.append("ASPA animal sheets: NOT IN USE -- %s." % describe_dir_state(
            a_reason, a_raw, what="ASPA animal sheets folder",
            how_to_set="mousedb cohort-sheets --set-aspa <path>"))
    if d is not None or a is not None or d_reason != DIR_UNSET:
        if d is None and d_reason == DIR_UNSET:
            lines.append("")
            lines.append("No cohort tracking sheets folder configured "
                         "(mousedb cohort-sheets --set <path>).")
        if a is None and a_reason == DIR_UNSET:
            lines.append("")
            lines.append("No ASPA animal sheets configured "
                         "(mousedb cohort-sheets --set-aspa <path>).")
        return _ascii("\n".join(lines))
    return _ascii("\n".join(lines + [
        "",
        "No cohort tracking sheets are configured on this machine.",
        "",
        "They are the Excel files named as each project's sheet name above says.",
        "Tell mousedb where they are, once:",
        "",
        "    mousedb cohort-sheets --discover      # look for them",
        '    mousedb cohort-sheets --set "<path>"  # or say where they are',
        "",
        "Or set the %s environment variable." % ENV_VAR,
        "Saved to %s, which is local to this machine and never committed."
        % CONFIG_PATH,
        "(To set it once for everyone who logs in to this computer instead:",
        "    mousedb config --machine --set cohort_sheets_dir \"<path>\")",
    ]))
