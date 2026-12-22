# Maintaining mousedb

For whoever looks after mousedb next: a person, or an AI assistant working for
one, who was not there when it was built. It answers twelve questions in
order and links to the guide that already covers a topic instead of repeating
it. Everything here is about the tool. One lab's own values (machine names,
folders, job times) are not in this repository: see question 12.

Related: [OPERATIONS.md](OPERATIONS.md) (what runs when, health, faults and
fixes, going back after a bad deploy), [../CONTRIBUTING.md](../CONTRIBUTING.md)
(rules for changing the code; the starting page for an AI assistant),
[README.md](README.md) (every document, one line each).

---

## 1. What is mousedb for, and what are its main parts?

mousedb is a lab's integrator. It holds one SQLite database
(`connectome.db`) of animals, cohorts, weights, surgeries, hand pellet
scores, reach results and brain counts, and it turns that database into the
files people and analyses use.

**It pulls; nothing pushes into it.** Each other tool (the reaching pipeline
MouseReach, the tissue pipeline MouseBrain) writes complete results into its
own pipeline folder and registers them there. mousedb's importers read those
folders on a schedule. No other tool imports mousedb, calls it, or writes
into its folders. Cross-tool code belongs in mousedb.

Data flow, in the order the scheduled jobs run it:

```
tracking workbooks (filled in by hand)  --sheet import-->   connectome.db
MouseReach *_features.json results      --reach import-->   connectome.db
MouseBrain counts and analysis registry --brain / analysis import (optional)

connectome.db --snapshot refresh--> parquet snapshot (local, read by analyses,
                                    the data browser and the status views)
              --same job----------> exports/Behavior/All_Cohorts (the full
                                    export, CSV + data dictionaries),
                                    saved limited exports, the pipeline census
hand scores   --sheet import------> exports/Behavior/Hand_Scores (read by
                                    MouseReach before it files a video)
```

Three things to know about the outputs:

- **The ODC-SCI export is the master.** One export writes the per-reach
  ODC-SCI file and its data dictionary; every other export is that file with
  columns dropped. To fix a value, fix the database or that export and
  regenerate; never edit an exported file.
- **Exports leave out what is known to be wrong.** An entry with an
  identified problem is left out (or one column blanked) until its source is
  fixed. Exclusions are recomputed on every export, never kept as a list; the
  reasons are written beside the files (`analysis_EXCLUSIONS.csv`).
- **The full export is a nightly mirror.** It is rewritten by the installed
  code at night, so a change made in the day appears after the next refresh.

The package (`mousedb/`), by job:

| Part | Modules |
|---|---|
| Database | `schema.py` (tables), `database.py` (connection, audit log, `init_db`, `backup`), `migrations.py`, `db_read.py`, `db_contention.py`, `prefetch.py` |
| Settings | `config.py` (machine and personal settings), `study_facts.py`, `sheet_projects.py`, `grants.py`, `output_folders.py` (every output folder name, once) |
| Tracking sheets | `sheet_sync.py` (the import), `cohort_sheets.py` (finding the workbooks), `importers.py`, `animal_records.py`, `sheet_templates.py`, `cohort_tools/` (`make_sheets`, `fill_summaries`, `update_sheets`), `xlsx_cells.py`, `attention.py` (the "fix these" file) |
| Pulls from other tools | `import_reaches.py`, `import_analyses.py`, brain import in `cli.py`, `pipeline_census.py`, `watcher_bridge.py`, `bench_scan.py` |
| Job safety | `task_mutex.py` (one database job at a time), `snapshot_generation.py` (the snapshot is replaced in one piece) |
| Outputs | `exporters/` (`refresh_snapshot`, `current`, `incremental`, `odc_reaches`, `subsets`, `data_dictionary`, `export_exclusions`), `hand_scores_file.py`, `missing_videos.py`, `weekly_report.py` |
| Windows people open | `gui/` (the MouseDB window), `data_browser/` (read-only browser), `web/` (dashboard), `data_status.py`, `shortcuts.py` |
| Commands | `cli.py` and the console scripts listed in `pyproject.toml`; every one is described in [../INSTALL.md](../INSTALL.md), "Commands" |

Every module opens with a docstring that says why it exists and what it
touches; read that before changing one.

mousedb needs no AI service, account or API key to run. Nothing in the
package calls one.

## 2. On which machines does it run, and what does each do?

mousedb is designed for **one processing machine** that reaches the shared
storage. That machine holds the installed copy, runs every scheduled job and
is where people open the MouseDB window and the data browser (each under
their own login). Recording and pose-estimation machines do not need mousedb.

A second install elsewhere (a maintainer's own computer) is fine for
development and tests, but only one machine should run the scheduled jobs:
they serialize through a lock file beside the database, and two schedulers
would only queue behind each other.

Which computer that is at your lab, and its folders: question 12.

## 3. How do I install it on a new machine from nothing?

Follow [../INSTALL.md](../INSTALL.md): "Quick Setup", then "Configuration
(once per machine)", "Shortcuts", and, on the processing machine, "Scheduled
jobs". Three things INSTALL.md does not cover:

1. **Commit hooks, if your lab uses them.** Hooks are not part of a clone.
   A lab that keeps commit guards (checks that refuse lab-private text in a
   commit) installs them into `.git/hooks` after every fresh clone, before
   the first commit. Ask where the lab keeps them.
2. **Git identity.** Set `user.name` and `user.email` for the clone before
   the first commit (a lab's guard may refuse an identity that reveals the
   lab).
3. **The lab's values.** INSTALL.md tells you which settings exist; the
   values for one lab are in that lab's own notes (question 12). On a
   computer several people use, set every location with `--machine`.

Check the install with `mousedb config --show` (every location and where its
value came from), `mousedb status`, and `python manual_setup_check.py`.

## 4. How do I deploy a change, and how do I go back?

There are two ways mousedb can be installed, and they deploy differently.

**A. The clone is the install** (`pip install -e <clone>`; a development
computer). Pulling new code is the deploy. Reinstall (`pip install -e .`)
only when `pyproject.toml` changed. Go back with git (check out the previous
commit).

**B. A separate runtime copy** (recommended for the processing machine: the
scheduled jobs then never run half-edited code). The git clone is where code
is edited and committed; a second, non-git folder holds the code the
environment has installed (`pip install -e <runtime copy>`). Editing the
clone changes nothing that runs. To deploy:

1. Merge the change into the main branch of the clone; working tree clean.
2. Check that no scheduled job has been failing (OPERATIONS.md, "Before a
   deploy"). A job that starts working again after a deploy does at once
   whatever it had queued.
3. Wait for a gap in which no mousedb job is running and none is about to
   start. Swapping the code under a running job breaks that job.
4. Move the old runtime copy aside under a dated name (this is the undo
   copy). Create the folder again, extract `git archive HEAD` of the clone
   into it. Write the archive to a file first and extract the file: piping a
   tar stream through Windows PowerShell 5.1 corrupts it. Use the Windows
   `tar`, not the one from Git Bash, which misreads a drive-letter path.
5. `pip install -e <runtime copy> --no-deps` in the mousedb environment.
   Strictly needed only when `pyproject.toml` changed (the editable install
   already points at that folder). pip fails with a sharing violation while
   anybody has a mousedb console program open; check who is logged in first.
6. Verify from a neutral folder (not the clone, not a temp folder holding
   stray `.py` files): `python -c "import mousedb; print(mousedb.__file__)"`
   must print the runtime copy.
7. Everyone closes and reopens every MouseDB window: a window keeps the code
   it started with.

Never copy the runtime copy back over the clone and never make it a git
repository. Never deploy by editing files in the runtime copy.

**Going back.** Rename the new runtime copy away and rename the dated undo
copy back to the runtime copy's name; run step 5 only if `pyproject.toml`
differs between the two. Keep one undo copy; anything older is in git.

**After any deploy** the first snapshot refresh rebuilds every file of the
full export (the exporter's code hash changed), so that night's job takes as
long as a full rebuild.

A lab normally wraps steps 2 to 6 in a deploy script kept beside its
scheduled-task scripts, outside this repository. If your lab has one, use it
and read its header first; OPERATIONS.md lists what such a script must do and
the known ways it refuses.

## 5. What runs on a schedule, and how do I tell that one failed?

The jobs, their order and what each does: [../INSTALL.md](../INSTALL.md),
"Scheduled jobs (the processing machine)". The real times, time limits and
which jobs your lab keeps switched off are in the scheduler itself and in the
lab's notes; read them there, not from memory.

How to tell that one failed, from quickest to most thorough:

1. The MouseDB window's "MouseReach Video Processing Progress" tab, or
   `mousedb-data-status`: snapshot age (red when stale), failed sheet
   imports, failed limited exports, and the health report if the lab writes
   one.
2. `<mousedb_root>/logs/health.json`, if the lab runs a nightly check that
   writes it (mousedb ships none; INSTALL.md describes the file's format).
3. The scheduler's "last result" per task: 0 is success; 1 is a job that ran
   and reported a failure; a "terminated" result means the scheduler stopped
   it at its time limit and its work is not done.
4. Each job's own log: a failed run has a line starting `[FAIL]` or a Python
   traceback.

Nothing re-runs a job that started and failed; it waits for its next
scheduled time unless a person runs it or presses "Update the database now".
The details and the common faults are in [OPERATIONS.md](OPERATIONS.md).

## 6. Where does the data live, what must never be deleted or edited, and what are the backups?

Layout under `<mousedb_root>`: [../INSTALL.md](../INSTALL.md), "Files".

| Thing | Rule |
|---|---|
| `connectome.db` | The only copy of what was imported and typed in. Never delete, never edit with another program, never open for an analysis (analyses read the snapshot). A write goes through mousedb's own commands, which take the task lock. |
| `logs/` ledgers (`sheet_imports.jsonl`, `reach_imports.json`, `analysis_imports.json`, `summary_fills.jsonl`, `*_changes.jsonl`, the `*_pending` and `*_without_file` files) | Append-only records of what was imported and changed. Never delete, truncate or hand-edit: the status views answer "has this been imported?" from them, and an unreadable ledger stops its import on purpose. |
| `exports/`, `figures/`, `reports/` | Mirrors. Rebuilt by the jobs; do not edit by hand (an edited cohort file is detected and rebuilt). Deleting `exports/Behavior/All_Cohorts/.export_units.json` only forces a full rebuild. |
| `exports/Behavior/Hand_Scores/` | Rewritten by every sheet import; MouseReach reads it before filing a video. If it is missing or stale, videos wait. |
| `_archived/` | Files the exporters replaced, moved here and never deleted by the tool. Clearing it is a person's decision. |
| The parquet snapshot (`snapshot_dir`) | Disposable: the snapshot job rebuilds it. Keep it on a local disk. |
| The tracking workbooks | Not mousedb's data: people fill them in. mousedb reads them. The one command that writes into them is `mousedb-fill-summaries` (the day-summary cells only; the version before each fill is kept in `sheet_versions_dir`, and without that setting it writes nothing). Everything else treats them as read-only. |
| `config/mousedb_lab_config.json`, `config/sheet_templates/` | The lab's settings and sheet templates. Edit through the commands that own them (`mousedb sheet-projects`, `mousedb sheet-template`, the limited-export dialog); keep a copy before a hand edit. |

**Backups.** mousedb makes no scheduled backup of its own.
`Database.backup()` (in `database.py`) copies the database file to a
timestamped file beside it and is for use before a repair. A lab has to back
up the whole `<mousedb_root>` folder some other way (question 12 says how
this lab does). Before any repair that writes the database: stop the jobs
from starting, take the lock, back up, dry-run, then apply
([../CONTRIBUTING.md](../CONTRIBUTING.md), "Repairs to live data").

## 7. A user reports the tool does not start, or the data does not move. What do I check, in order?

**The MouseDB window does not open.**

1. The message box, and the log it names: `%LOCALAPPDATA%\mousedb\gui.log`.
2. `mousedb config --show` under that person's login. A missing location, a
   damaged settings file (listed under *Problems*) or a network drive that is
   not mapped for that login each stop the window with a message.
3. No shortcut: `mousedb-make-shortcuts` (INSTALL.md, "Shortcuts").
4. "Module not found" after an update: the environment's install points at a
   folder that no longer exists; redo the deploy's install step.
5. A smaller window with only the Setup tab: the database folder is not set
   or a settings file is damaged (INSTALL.md, "Configuration").

**New data does not appear** (a sheet entry, a filed video, an export).

1. Is it the same day? Imports and exports are nightly. "Update the database
   now" on the progress tab runs them at once.
2. Snapshot age on the progress tab or `mousedb-data-status`. Old means the
   snapshot job is failing: read its log.
3. Health report and the scheduler's last results (question 5).
4. Sheet entry missing: `mousedb-sheets status` (which file is each cohort's
   sheet, when imported, whether it worked). A cohort reading the wrong file,
   or no file, is a sheets-folder problem
   ([TRACKING_SHEETS.md](TRACKING_SHEETS.md)); a scheduled job under another
   login needs the folder in the machine settings file.
5. Reach data missing: is the video filed? A video waiting in a review queue
   is kept out of the database until it is filed
   ([MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md](MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md)).
   Then `mousedb import-reaches --dry-run`.
6. Export file old though the snapshot is new: `MANIFEST.json` in the full
   export says `complete: false` and why; the per-reach part can be abandoned
   while the rest is written.
7. "database is locked", or a job that "gave up waiting": another program
   holds the database open. INSTALL.md, "What happens when another program
   has the database locked". The fix is to close that session, never to
   delete a lock file of a job that is still running.

More faults, with fixes: [OPERATIONS.md](OPERATIONS.md).

## 8. What are the standing rules a maintainer must not break?

Data safety:

- The live database is never opened for analysis or for looking around.
  Read the parquet snapshot (through `mousedb.snapshot_generation` or the
  data browser) and report the snapshot's date with any number. The database
  sits on a network share in rollback-journal mode: one long reader blocks
  every writer.
- A write to the database goes through a mousedb command that takes the task
  lock (`task_mutex`), outside the hours the scheduled jobs run, with a
  backup first.
- Tests and ad hoc checks never touch live folders. The test suite enforces
  this; outside pytest you must redirect the settings yourself (INSTALL.md,
  "Running mousedb outside pytest during development").
- Tools aggregate; they never correct their inputs. Something that looks
  wrong is flagged beside the data and processing goes on. A sheet error is
  reported in the "fix these" file, never fixed by the tool. A hand score
  that disagrees with the algorithm is never by itself a reason to leave
  anything out.
- Nothing fails silently. A job that cannot land its data says so where a
  person sees it without opening a log: a `[FAIL]` line, a non-zero exit, a
  line on the progress tab. When several files could be a cohort's sheet,
  ask; never pick the newest silently.
- The jobs must keep working with nobody watching. A job that needs a person
  or an assistant to check on it has a defect.

The tracking sheets:

- They are the authority for what people recorded, and they are late:
  weights and surgery details arrive whenever someone types them. Pellet and
  reach scoring never waits for them. An animal exists from its first mention
  (usually a video name); dropping results for an unknown animal is a defect.
- Read-only for the tool and for a maintainer, apart from
  `mousedb-fill-summaries`. An edit to a workbook is made only on a specific
  request from the lab; cell values are changed in the workbook's XML, never
  by loading and saving the workbook with a spreadsheet library (that drops
  the cached results of formulas, which the importer reads).
- Never read sheets from an archive, snapshot, backup or trash folder.
- Example rows carried into a new cohort's workbook are marked as template
  so the importer skips them; they are never stripped.
- Pellet scores: 0 untouched (the sheets say miss), 1 displaced, 2
  retrieved. A session is one video: one run of 20 pellets.

Identity and layout:

- The animal ID `<PROJECT>_<cohort>_<subject>` is the join key for every
  source. Normalize through mousedb's validators before a join, never by
  ad hoc string edits. A project prefix is an identifier, not an
  experimental group.
- Projects, their workbook names, grants and limited exports are lab
  settings (`config/mousedb_lab_config.json`), never code.
- Progress ("how far along") is counted against the sessions scored in the
  sheets, not against the videos that exist.

Exports and shared data:

- Fields a collaborator already uses keep their names, spelling and value
  codes from one export to the next; a new field gets a new name.
- A data dictionary that leaves the lab is written for a reader who has only
  the data and the dictionary: plain definitions, codes exactly as in the
  data, no internal history.
- Personal contact details from paper records are never entered.

The repository:

- No lab-specific fact in code, tests, docs or commit messages: no paths,
  machine names, people, strains, suppliers. The test is whether another lab
  could use the tool by changing only its settings.
- Credentials are never written into any file.
- Console output is ASCII only (a non-ASCII character crashes a Windows
  console program).

## 9. How do I change a schema field or an export safely, and how are versions handled?

mousedb has no migration framework and one package version (`0.1.0` in
`pyproject.toml`, not used to gate anything). What stands in for versions is
described at the end of this section.

**Adding a column to a table.**

1. Add it to the model in `schema.py` (a new database gets it from
   `create_all`).
2. Add a `(table, column, definition)` line to the list in
   `Database._run_migrations` (`database.py`). Every command that opens the
   database runs this and adds a missing column with `ALTER TABLE`. It only
   adds columns: it does not rename, retype or drop.
3. Generated (computed) columns are defined once in `schema.py` and brought
   up to date by `migrations.py` (`bring_contact_columns_current`, also run
   by the reach import); follow that pattern for another computed column.
4. `video_pellets` and `video_sessions` are created by plain SQL in
   `import_reaches.py`, not by the models; change them there.
5. Anything else (a rename, a type change, a new NOT NULL) is a hand-written
   one-off migration, run once under the task lock after a backup, with a
   test that builds an old-layout database and upgrades it.

**Then decide what reads the column.** If an export reads it, it belongs in
that table's part of the export fingerprint (`exporters/incremental.py`). If
it is bookkeeping (a row id, an import time), keep it out of the fingerprint:
a column that changes every night without changing a value makes every cohort
rebuild every night. `RECORD_COLUMNS` is the example.

**Changing an export.**

1. Change the master (`exporters/odc_reaches.py` and what it calls) and its
   dictionary (`exporters/data_dictionary.py`) together; one row per column,
   names matching the header.
2. Existing field names and codes stay (question 8). Renamed columns are
   explained in the export's own README and dictionary.
3. Run the tests, then prove the incremental path:
   `mousedb export-incremental-check --snapshot-dir <copy of the snapshot>
   --work <empty scratch folder>` with `--previous` or `--base-snapshot`
   (INSTALL.md) builds the exports twice from the same snapshot (incrementally, and from nothing) and compares every file byte
   for byte.
4. To rename an output folder: INSTALL.md, "Renaming an output folder".
5. Expect a full rebuild the night after the deploy.

**What acts as a version.**

- The exporter's code hash (`exporters.current.exporter_code_hash`): any
  change to exporter code rebuilds every export once.
- The per-cohort fingerprint and the ledger `.export_units.json`
  (`LEDGER_FORMAT`): decide which cohorts are rebuilt.
- The snapshot generation stamp (`snapshot_generation.py`): readers get one
  consistent generation or wait.
- The import ledgers in `logs/`: what has been imported, by file and time.
- MouseReach's own step versions travel with its results; mousedb stores
  them, it does not decide them.
- Git history is the record of the code. Bump nothing by hand unless a
  format a reader depends on changes (`LEDGER_FORMAT`, a stamp layout).

## 10. What is unfinished or known to be broken, and where is that tracked?

The repository has no issue file. A lab tracks open problems in its own
list, outside the repository (question 12); GitHub issues on the repository
are the place for reports from outside the lab. Do not start a second list.

Known when this guide was written, and tool-generic (check the lab's list
for the current state before relying on any of them):

- The nightly snapshot refresh can exceed its time limit when every cohort
  receives new videos each night, because a changed cohort's per-reach files
  are rebuilt whole. A refused rename of one export file abandons the whole
  per-reach part of that run.
- Reaches before a video's first cut are dropped on import (`segment_num` is
  NOT NULL in `reach_data`).
- A bulk rewrite of filed results holds back newly filed videos in the reach
  import, which works in path order.
- There is no way to record that an animal left the study on a date.
- A score outside 0/1/2 is only a warning in the import log, not an entry in
  the "fix these" file.
- Nothing in the code stops an analysis from opening the live database; the
  rule is kept by habit.
- `mousedb/data_status.py` restates MouseReach's queue names with nothing to
  catch a change on that side.
- No corrections ledger yet: a hand repair of the database has no tool
  command that records what changed, from what, to what and why.
- Some lab-specific wording remains in program text (example IDs in messages,
  a dashboard title, dated notes in the export README).
- `pyproject.toml` still names a test folder (`mousedb/endpoint_ck_analysis/tests`)
  and coverage paths for a subpackage that is no longer in the repository.
- The sheet import exits 1 when one cohort's animal tab lists fewer animals
  than the database holds; that is intended (OPERATIONS.md), but it keeps the
  job red until a person repairs the sheet.

## 11. I am an AI assistant starting cold in this repository. What do I read first, and what may I do without asking?

Start at [../CONTRIBUTING.md](../CONTRIBUTING.md). It lists what to read, the
rules, what you may do unasked and what needs the lab's word, how to run the
tests, and how a change is reviewed, merged and deployed. It is written for
any assistant and for people alike.

## 12. Which settings are per machine or per user, where are they, and what are the right values for this lab?

The mechanism is in [../INSTALL.md](../INSTALL.md), "Configuration (once per
machine)" and "Study facts". In short:

| Scope | File | Holds |
|---|---|---|
| The machine (every login) | `%ProgramData%\mousedb\config.json` (`MOUSEDB_MACHINE_CONFIG` names another) | `mousedb_root`, `snapshot_dir`, the two pipeline roots, `lab_name`, `mousereach_env`; should also hold `cohort_sheets_dir`, `aspa_data_dir` and `sheet_versions_dir` when jobs or other people need them |
| One login | `~/.mousedb/config.json` | That person's overrides, and the sheet pins. Wins over the machine file key by key |
| One login | `~/.mousedb/study_facts.json`, `~/.mousedb/sheet_field_definitions.json` | Study facts and the lab's own column descriptions used in exports |
| The lab (all machines) | `<mousedb_root>/config/mousedb_lab_config.json`, `config/sheet_templates/` | Sheet projects, grants, limited exports and their rules, tissue mirror folder names, sheet templates |
| One run | `MOUSEDB_*` environment variables | Override any of the above |

Two traps when the tool moves to another login:

- **A setting that exists only in one person's file disappears for everyone
  else.** A scheduled job or a colleague under another login then has no
  sheets folder, no versions folder, no study facts and no field
  definitions. Before handing over, run `mousedb config --show` under the
  new login and move every location it lacks into the machine file. Study
  facts and field definitions are per-login files: copy them, or point
  `MOUSEDB_STUDY_FACTS` and `MOUSEDB_FIELD_DEFINITIONS` at a shared copy.
- **Scheduled tasks belong to the login that registered them.** A task set
  to run only while its owner is logged on stops when that login is no
  longer used. Re-register the tasks under the login that will stay.

**This lab's values** (which machine, which folders, job times, where the
backups go, where the open-issues list is) are deliberately not in this
repository. A lab keeps them in its own notes file beside its other
lab-private mousedb documents; a common place is a `docs` folder beside the
database, `<mousedb_root>/docs/`. If you cannot find such a file, ask the
lab before guessing a path.

---

## Not verified

Stated above from the code's own comments or from the previous maintainer's
notes, not re-tested while writing this guide:

- That `pip install` can be skipped on a deploy when `pyproject.toml` is
  unchanged (follows from how an editable install works; not exercised).
- The byte-for-byte guarantee of `mousedb export-incremental-check` on a
  full-size database (the command and its tests were read, not run).
- The list in question 10 was taken from a lab's issue list on one day; items
  may have been fixed since.
- Whether the brain import and the analysis import are safe to switch on at
  a given lab: the reason one lab keeps them off is not recorded in anything
  this guide was written from.
