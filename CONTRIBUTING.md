# Working on mousedb

The rules for changing this repository, for a person and for an AI coding
assistant alike. An assistant starting cold reads this page first; nothing
here depends on which assistant it is, or on any earlier session's memory.

To work with an assistant: open the assistant in a
clone, signed in with the lab's own account (no API key is needed), and begin
with "Read CONTRIBUTING.md first, then ...".

(This page plays the part an `AGENTS.md` usually plays. A lab's commit
guards may refuse a file with that name in a tool repository, because such
files tend to carry lab-private notes. If your lab allows one, make it a
one-line pointer to this page and keep the content here.)

## Read first, in this order

1. This page.
2. [docs/MAINTAINING.md](docs/MAINTAINING.md): what the tool is, its parts,
   its data, its rules, how to change the schema or an export.
3. [docs/OPERATIONS.md](docs/OPERATIONS.md): what runs on a schedule, the
   common faults, going back after a bad deploy.
4. The lab's own notes file for mousedb, outside this repository
   (MAINTAINING.md, question 12): machines, folders, job times, where open
   problems are tracked. If you cannot find it, ask; do not guess paths.
5. The guide for the part you will touch ([docs/README.md](docs/README.md)
   lists them all), and the docstring at the top of each module you open:
   every module says why it exists and what it touches.

Before telling anyone how a part of the tool behaves, read the code or the
guide for that part. Do not answer from what seems likely.

## Rules you must keep

Data:

- Never open the live database (`connectome.db`) to look around, to analyze
  or to test. Read the parquet snapshot, the data browser, or the exports.
  To learn the table layout, read `mousedb/schema.py`. The same goes for the
  databases of the other tools.
- Never write to the live database, the exports, the ledgers in `logs/` or
  the tracking workbooks except by running a mousedb command a person asked
  for. A command that changes data is never the "next step" of an
  investigation: say what it would do, and run it when the lab says so.
- Tests and experiments use synthetic inputs under a temporary folder. The
  test suite refuses anything else (INSTALL.md, "The tests never touch your
  real data"). Outside pytest that guard does not exist: point `HOME`,
  `USERPROFILE`, `APPDATA`, `LOCALAPPDATA` and `PROGRAMDATA` at a scratch
  folder before running any mousedb code by hand during development.
- Never delete or truncate anything under `<mousedb_root>/logs/`, and never
  delete from `_archived/` or a backup location.
- The tracking workbooks are read-only. An edit happens only on a specific
  request from the lab, by the procedure in MAINTAINING.md, question 8.
- Never write a password, key or login into any file.

The repository:

- No lab-specific fact in code, tests, docs or commit messages: no paths,
  machine names, people's names, strains, suppliers, counts that describe
  one lab's data. Use placeholders (`<mousedb_root>`, `PROJA_05`) and
  invented IDs in tests. A lab's facts go in its settings and its own notes.
- Console output is ASCII only.
- Fix the defect; do not add a workaround beside it. Do not weaken a guard
  or a test to make something pass.
- Documentation is part of the change: a change to behavior updates the
  guide that describes it in the same commit, and a new guide is added to
  [docs/README.md](docs/README.md).

Operations:

- Never restart, end, enable or disable a scheduled task, and never deploy,
  unless that is the job you were given. A task that is disabled is disabled
  on purpose until the lab says otherwise.
- Before a deploy or re-enabling anything, check which jobs have been
  failing and what each will do once it works (OPERATIONS.md).
- One chain of commands at a time per environment, clone and runtime copy.
  If someone else is working in the same clone, make your own git worktree
  instead of switching its branch.

## What you may do without asking, and what needs the lab's word

Without asking:

- Read anything in the repository; read the exports, the snapshot, job logs
  and settings files.
- Run the tests; run any command with `--dry-run`; run the read-only status
  commands (`mousedb config --show`, `mousedb status`, `mousedb-sheets
  status`, `mousedb-data-status`, `mousedb cohort-sheets`).
- Make a branch, commit to it and push it.
- Fix documentation that is wrong, and small defects inside the job you were
  given.

Needs the lab's word first:

- Anything that writes live data: an import with a removal option
  (`--allow-large-removal`), `--force` on a job, a repair, a re-import with
  `--all`, clearing `_archived/`.
- A deploy to the processing machine, unless the job you were given already
  includes it; any change to a scheduled task.
- A change to what an export contains or what a column means, to the names
  or codes of fields a collaborator already uses, or to how a score is
  counted.
- Changing a setting in the machine file or the lab settings file.
- Editing a tracking workbook; deleting anything that is not plainly your
  own scratch work.
- A forced push, a history rewrite, skipping the commit hooks.

When in doubt, treat it as needing a word. When a decision is a judgment
about the science or the lab's data, it is the lab's, not yours.

## Running the tests

```
pip install -e ".[dev]"
pytest
```

Two things that catch people:

- **Test the code you edited, not the installed copy.** Where the
  environment's install points at a separate runtime copy, `pytest` started
  in the clone imports the runtime copy and silently tests old code. Pin the
  clone first and confirm:

  ```
  set PYTHONPATH=<this clone>
  python -c "import mousedb; print(mousedb.__file__)"
  pytest
  ```

- **A clone on a network share.** pytest's cache is switched off in
  `pyproject.toml` for this reason; if you pass your own options, keep
  `-p no:cacheprovider`.

Run the tests alone and read the exit code before committing; a test run
piped into another command hides its result. A few tests read the guides
(`tests/test_output_folders.py` fails when a guide names an output folder
the code does not use), so run them after a documentation change too.

`python manual_setup_check.py` is an interactive check of an install, not a
test.

## Branches, commits, review, merge, deploy

- The main branch is `master`. Never commit to it directly. Branch with a
  descriptive name: `feature/...`, `fix/...` or `docs/...` (never a machine
  or person name). One change per commit. Push every branch, so work is not
  lost with a session.
- At the start of work, look at what is unmerged
  (`git status`, `git branch -vv`, `git log --oneline master..HEAD`) and
  say so; do not stack new work on an unmerged branch.
- Commit messages say what changed and why, in plain words: a subject line
  and a short body. No lab facts. No tool-attribution or co-author lines
  for an assistant. Follow any extra line your lab's commit hooks ask for;
  if a hook refuses a commit, read what it says and fix the cause. Do not
  bypass hooks.
- Review here is by test and by the person who asked for the change: there
  is no pull-request ceremony. A branch is merged when its tests pass and
  that person confirms the work is done (inside a job they already agreed
  to, a branch that passed its checks may be merged without asking again,
  unless the merge changes what the tool does in a way they have not agreed
  to). Merge, delete the branch, then move on. Resolve conflicts; never
  force past them.
- Correct unpushed work by amending. Once pushed, add a commit; a forced
  push needs an explicit yes each time.
- Merging is not deploying. Where the processing machine runs a separate
  runtime copy, merged code runs nowhere until it is deployed
  (MAINTAINING.md, question 4), and open MouseDB windows keep the old code
  until reopened.

## Repairs to live data

When the lab asks for a repair of rows or files:

1. Dry run first: list every change, and show it.
2. Apply only with the writers stopped (no scheduled job running or about to
   start; the task lock held), after a backup of what will change
   (`Database.backup()` for the database file).
3. Record every correction: what, old value, new value, why. Until the tool
   has a corrections ledger of its own, keep that record where the lab keeps
   such records, never as a loose file beside the data.
4. A command that was interrupted or refused may still have run. Look for
   its effects before doing anything else.

## Where open work is tracked

The repository has no issue file. The lab keeps one list of open problems
for all its tools, outside the repository (its notes file says where).
Reports from outside the lab go to the repository's issue tracker. A problem
you find that is not part of your job: fix it if it is quick and safe,
otherwise add it to the lab's list with what is wrong and what "done" looks
like. Known problems at the time of writing: MAINTAINING.md, question 10.

## Reporting a bug

Give the failing command or the button pressed, the cohort or file it
affects, the exact message, and the job log or `gui.log` lines around it.
