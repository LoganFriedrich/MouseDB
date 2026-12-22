# Operations runbook

For the person (or assistant) keeping a mousedb installation running on the
processing machine: what runs when, how to check health, the common faults
with their fixes in the order to try them, and how to go back after a bad
deploy. The reasons behind the design are in
[../INSTALL.md](../INSTALL.md), "Scheduled jobs"; this page is the checklist.

Times, task names, time limits and folders are one lab's own and are not in
this repository; your lab's notes file has them
([MAINTAINING.md](MAINTAINING.md), question 12). Read the real state from the
scheduler, not from any document.

## What runs, in order

One evening-to-morning chain, every job in the mousedb environment. Order
matters more than the clock: each job reads what the one before wrote.

| Order | Job | Command | Writes | A failed run means |
|---|---|---|---|---|
| 1 | Day-summary fill (optional) | `python -m mousedb.cohort_tools.fill_summaries` | Day-summary cells in the workbooks of cohorts scored in the last 21 days; `logs/summary_fills.jsonl` | Summaries one day behind. Never blocks the import |
| 2 | Sheet import | `python -m mousedb.sheet_sync import --triggered-by scheduled` | Database; `exports/Behavior/Hand_Scores/`; `logs/sheet_imports.jsonl` | Sheet entries not in the database; hand-score file not refreshed |
| 3 | Reach import | `python -m mousedb.import_reaches` | Database (`reach_data`, `video_pellets`, `video_sessions`); `logs/reach_imports.json` | Newly filed videos not in the database. A stopped run carries on next time |
| 4 | Brain import (optional) | `python -m mousedb.cli import-brains --all` | Brain tables | Brain counts not refreshed |
| 5 | Analysis import (optional) | `python -m mousedb.import_analyses` | `exports/Tissue/`, `figures/`, `logs/` mirrors | Tissue mirrors not refreshed |
| 6 | Snapshot refresh | `python -m mousedb.exporters.refresh_snapshot` | Parquet snapshot; `exports/Behavior/All_Cohorts/`; limited exports; pipeline census; sessions-without-video list | Stale snapshot and exports: everything people read is old |
| 7 | Bench-sheet check | `python -m mousedb.bench_scan` | `logs/never_reviewed_worklist.json` (a report only) | Worklist not refreshed. Never schedule it with `--route` |
| weekly | Progress page | `python -m mousedb.weekly_report` | `<mousedb_root>/reports/MouseReach_Video_Processing_Progress/` | No new weekly page |
| morning | Health check (the lab's own script; mousedb ships none) | lab-specific | `logs/health.json` | The progress tab says nothing has checked the jobs |

"Optional" jobs: a lab may leave them unregistered or disabled. If your
lab's scheduler shows one disabled, treat that as deliberate: do not enable
it or run it by hand without asking the lab.

A job that is not mousedb's but matters to it: the backup of
`<mousedb_root>`. mousedb has no backup job; whatever your lab uses must be
checked like the others.

Wrapping. Each task should start its job through a wrapper that (a) appends
output to one log file per job with a header line per run, (b) passes the
exit code back to the scheduler, and (c) ends the job and its children when
the scheduler stops the task. Without (c) a job stopped at its time limit
runs on as an orphan holding the database lock. Such wrappers are the lab's,
kept beside its task scripts. Ending a wrapped task ends everything it
started, so never use "End" on a long-running wrapped task to restart it.

## Health check, by hand

1. `mousedb-data-status` (or the progress tab): snapshot age, census age,
   failed sheet imports, failed limited exports, the health report.
2. Scheduler: every enabled task's last result is 0 (or "running").
3. Each job log's last run has no `[FAIL]` line and no traceback.
4. `MANIFEST.json` in `exports/Behavior/All_Cohorts/` says `complete: true`.
5. `mousedb-sheets status`: every cohort has a sheet, imported, OK.
6. The backup's own log shows a run since yesterday.

Dating a failure. A check that looks only at the last few runs makes an old
failure look new. Before suspecting whatever changed recently, find the
first failing run in the job's own log (and in the health check's log, if
your lab keeps one): it tells you what was different on that day.

## Before a deploy, a reinstall or re-enabling a task

1. List the tasks whose recent runs failed or were stopped at their limit.
2. For each, find out what it will do the moment it stops failing. A job
   that has been crashing has work queued; a reinstall can un-break it, and
   it then does that work at once.
3. Keep disabled any task that moves or rewrites data until step 2 is
   answered.
4. Check who is logged in and has a MouseDB program open (pip cannot replace
   a running console program).
5. Deploy in a gap between jobs. A deploy script that searches process
   command lines for the word "mousedb" to decide whether a job is running
   will also match unrelated processes started with the mousedb
   environment's interpreter (a task wrapper, for one). If it refuses and
   never clears, list the python processes and their parents before
   concluding a job is running.
6. Start the deploy from PowerShell, not from Git Bash (its `tar` reads a
   drive-letter path as a remote host and fails after the old copy has
   already been moved aside).

The deploy steps themselves: [MAINTAINING.md](MAINTAINING.md), question 4.

## Going back after a bad deploy

1. Stop new jobs from starting (disable the tasks, or wait out the chain).
   Make sure none is running.
2. Rename the new runtime copy to a "bad" name. Rename the dated undo copy
   back to the runtime copy's name.
3. If `pyproject.toml` differs between the two, run
   `pip install -e <runtime copy> --no-deps` in the mousedb environment.
4. From a neutral folder:
   `python -c "import mousedb; print(mousedb.__file__)"` prints the runtime
   copy; `mousedb status` answers.
5. Re-enable the tasks. Everyone reopens their MouseDB windows.
6. If the bad code wrote wrong files: the full export is rebuilt by the next
   snapshot refresh (the code hash changed back, so it rebuilds everything).
   If it wrote wrong rows in the database, that is a repair
   ([../CONTRIBUTING.md](../CONTRIBUTING.md), "Repairs to live data"), not
   something going back undoes.
7. If a deploy stopped half-way (old copy moved aside, new folder empty or
   partial): delete the partial folder, rename the undo copy back, and start
   again from PowerShell.

Revert the commit on the main branch as well, or the next deploy brings the
fault back.

## Common faults and fixes

Try the steps in order; stop at the first that explains it.

### The sheet import exits 1 although every cohort imported

The log ends "Sheets: N of N cohorts imported, 0 failed" and the task still
shows 1. Look for a line `NOT SYNCED animal details '0a_Metadata'`. A
cohort's animal tab lists fewer animals than the database holds details for.
The importer reads that as a broken read, leaves that cohort's stored animal
details unchanged, and fails the job on purpose; every other cohort and all
pellet scores still import.

1. Fix it in the sheet: a person puts the missing animals back in the tab.
   The next import syncs and exits 0.
2. Only if the animals were removed on purpose, and the lab says so:
   `mousedb-sheets import --cohort <id> --allow-large-removal`. This deletes
   stored details. Check first that those animals have no data.

A log that says `NOTHING IMPORTED` is the other failure: the sheets folder
is wrong or unreachable for the login the job runs under. See
`mousedb cohort-sheets` and [TRACKING_SHEETS.md](TRACKING_SHEETS.md).

### The snapshot refresh is "terminated" or the exports are incomplete

1. Read the end of its log. Stopped while still writing per-reach files: the
   work no longer fits the task's time limit. Either raise the limit
   (INSTALL.md says how to size it) or expect it to recover once fewer
   cohorts change each night. A changed cohort is rebuilt whole.
2. A `PermissionError` on a `.csv.tmp` rename: something had the export file
   open (a person in a spreadsheet, a sync client, an indexer). The
   per-reach part of that run is abandoned; the next run redoes it.
3. The first refresh after any deploy rebuilds everything; one long night is
   normal.
4. `MANIFEST.json` says what was and was not refreshed. The snapshot itself
   and the simpler files can be current while the per-reach files are stale.
5. To check that keeping unchanged cohorts is still correct after a code
   change: `mousedb export-incremental-check`.

### A job "gave up waiting" or reports "database is locked"

1. Which job holds the task lock: the waiting job's log names the holder.
   If the holder is a running job that is making progress, this is a
   schedule problem: the jobs are too close together for how long they take.
2. If the holder no longer exists, the next job takes the lock over by
   itself and records it in `logs/.central-db.task.lock.breaks.log`. Do not
   delete lock files by hand while any job runs.
3. If no mousedb job holds it, another program has the database open: an
   analysis session, a database browser, a script. Close it. This is why
   analyses read the snapshot.
4. A job stopped by the scheduler but still running (an orphan) holds the
   lock for hours: find the python process, end it, and fix the wrapper so
   it cannot happen again.

### A job refuses because a MouseReach watcher is running

The reach import and the snapshot refresh refuse while a watcher that can
write the database runs on the same computer. That is correct. A watcher
that does not write the database does not stop them. `--force` exists for a
deliberate run by hand only. (INSTALL.md, "Scheduled jobs".)

### Videos wait for hand scores

MouseReach reads `exports/Behavior/Hand_Scores/hand_pellet_scores.csv` at
the path in its own lab settings. Check the file's `.json` beside it (write
time, counts, last successful import per cohort). Stale: the sheet import is
failing. Missing: an output folder was renamed without telling MouseReach
(INSTALL.md, "Renaming an output folder").

### The day summaries were not filled

`mousedb-fill-summaries --dry-run` lists every cell it would write. It skips
a workbook that is open in a spreadsheet program on the processing machine
or was changed in the last 30 minutes (it tries again next run), writes
nothing when `sheet_versions_dir` is not set for the login it runs under,
and fills only cohorts with a scored day in the last 21 days. To undo a
fill, copy the kept version back. Details: [TRACKING_SHEETS.md](TRACKING_SHEETS.md),
"The day summaries are filled for you".

### A setting is "not set" for one person or for the scheduled jobs

`mousedb config --show` under that login. The value is in somebody's
personal file instead of the machine file; set it with `--machine`
([MAINTAINING.md](MAINTAINING.md), question 12).

### pip fails during a deploy with a sharing violation

Somebody has a mousedb console program open; its launcher file is locked.
The package still imports, but some launchers are missing. Have the program
closed and run the install again. The desktop shortcuts are not affected:
they start `pythonw -m mousedb.gui`, not a launcher.

### The final import check of a deploy fails though the deploy finished

A check run from a temp folder can pick up a stray `.py` file there that
shadows a standard-library module. Run the check from a neutral folder
before deciding the deploy failed.

## Running a job by hand

- Outside the hours the chain runs, or it queues behind the chain.
- With the same command the task uses, in the mousedb environment; or press
  "Update the database now" on the progress tab (`mousedb update`), which
  runs every pull in a fixed order under one lock: sheets, reaches,
  analyses, brains, then the snapshot and exports. Note that it includes the
  brain and analysis pulls even where a lab keeps those two scheduled tasks
  disabled; from a terminal, `mousedb update --skip analyses --skip brains`
  leaves them out. The button has no such choice.
- Never run an export by hand while the nightly snapshot refresh runs.
- Most commands have `--dry-run`. For anything that writes, use it first.
- On a shared processing machine, start long non-interactive work at low
  priority and leave processors free for the people working on it.

## Not verified

- The fault "a check run from a temp folder picks up a stray file" and the
  "process test matches a task wrapper" refusal come from the previous
  maintainer's notes about one lab's deploy script; they were not reproduced
  while writing this page.
- The 21-day window of the day-summary fill is taken from the tool's
  documentation; the 30-minute quiet period and the number of versions kept
  were read in the code (`QUIET_MINUTES`, `VERSIONS_KEPT`).
