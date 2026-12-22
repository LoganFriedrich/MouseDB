# mousedb

Database and data management tools for mouse experiments. SQLAlchemy ORM
on top of `connectome.db` (the single source of truth for a lab's data), Excel/Parquet
import + export, a PyQt5 GUI for data entry, a FastAPI web dashboard and a
read-only data browser.

## Subpackages

| Subpackage | Purpose |
|---|---|
| [`mousedb/`](mousedb/) | Core database, importers, exporters, GUI, web dashboard, data browser, validators, CLI. |

## Install

See [`INSTALL.md`](INSTALL.md) for the full step-by-step. Short version:

```
conda env create -f environment.yml -p <env_dir>
conda activate <env_dir>
pip install -e ".[dev]"
mousedb config --set mousedb_root <folder for connectome.db, exports/, logs/>
mousedb status
```

## Run the tests

```
pip install -e ".[dev]"
pytest
```

The suite covers:

- `tests/test_phases.py` — phase-assignment regression tests against the
  hand-checked example cohorts.
- `tests/test_region_priors.py` — predicted-importance ordering invariants.
- `tests/test_validators.py` — ID-format and data-validator coverage; this
  is the front line for every import path.
- ...and one file per further behavior in `tests/`. Every test builds
  synthetic inputs; none needs the lab's database (INSTALL.md, "The tests
  never touch your real data").

If the environment's install points at a separate runtime copy and not at
this checkout, pin the checkout first or pytest tests the installed code
(CONTRIBUTING.md, "Running the tests").

`testpaths` in `pyproject.toml` keeps discovery scoped to `tests/`;
running `pytest` from the repo root will not crawl `.venv/` or any of the
stray `pytest-cache-files-*/` directories.

## Repository layout

```
mousedb/
├── README.md            # this file
├── INSTALL.md           # install, configuration, commands, scheduled jobs
├── CONTRIBUTING.md      # rules for changing the code (people and AI assistants start here)
├── docs/                # maintainer's guide, operations runbook, operator guides (docs/README.md lists them)
├── environment.yml      # conda env spec
├── pyproject.toml       # pip / pytest / ruff / coverage config
├── manual_setup_check.py  # interactive smoke-script (not collected by pytest)
├── tests/               # unit tests
└── mousedb/             # core package source
```

## For maintainers and contributors

- [CONTRIBUTING.md](CONTRIBUTING.md) -- what to read first, the rules that
  must be kept, what may be done without asking, tests, branches, merge
  and deploy. An AI coding assistant starts there too.
- [docs/MAINTAINING.md](docs/MAINTAINING.md) -- the maintainer's guide: parts,
  machines, deploy and going back, data and backups, schema and export
  changes, known problems, settings.
- [docs/OPERATIONS.md](docs/OPERATIONS.md) -- the runbook for the scheduled
  jobs: order, health check, common faults and fixes.
- [docs/README.md](docs/README.md) -- every document, one line each.

mousedb needs no AI service, account or API key to run.

First steps with the code:

1. `pip install -e ".[dev]"` so `pytest`, `nbclient`, `papermill`, `black`,
   and `ruff` are available.
2. `pytest` -- the full suite runs on synthetic data only; a test that
   tries to write into a real database or exports folder is refused and fails.
3. Read the module docstrings for orientation: every module under `mousedb/`
   opens with WHY it exists and what it touches, and `INSTALL.md`
   ("Configuration") explains the per-machine settings.

## Reporting bugs

Open an issue with the failing import or query, the cohort it affects, and
either a minimal reproduction or the exact CLI invocation that broke. For
GUI bugs, a screenshot helps a lot.

## Operator guides (no codebase knowledge assumed)

- **Opening MouseDB:** double-click **MouseDB** (or **MouseDB - Browse the data**) on the desktop, or find them in the Start menu's **MouseDB** folder. Not there? Whoever looks after the computer runs `mousedb-make-shortcuts --all-users` once (INSTALL.md, "Shortcuts").

- [MouseReach Video Processing Progress](docs/MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md) -- the current exports folder (CSV + data dictionaries, ODC-SCI shape), the per-cohort status tab, and how reach data gets into the database (`mousedb import-reaches`).
- [Browse the data](docs/DATA_BROWSER.md) -- look at every table the database holds in your web browser: read-only, point and click, sort, filter, save as CSV, a description for every column. The "Browse the data" button on the MouseReach Video Processing Progress tab, or a desktop shortcut.
- [The watcher views](docs/WATCHER_VIEWS.md) -- `mousedb video-status` / `archive-status` and the web dashboard: what they count, which file they read, and why they show one computer's watcher records only (the whole pipeline is shown on the MouseReach Video Processing Progress tab).
- [The Protocol Manager](docs/PROTOCOL_MANAGER.md) -- making testing-schedule protocols, and what Save does when you change an existing one (phase changes become a new protocol; the original is never rewritten).
- [Tracking Sheets](docs/TRACKING_SHEETS.md) -- importing the lab's tracking workbooks from a button, choosing between duplicate files, creating a new cohort sheet.
- Tissue analyses -- MouseBrain's analysis outputs (measurements, figures, `registry.json` provenance) are mirrored into `<mousedb_root>/exports/Tissue/<analysis>` and `figures/<analysis>` by `mousedb import-analyses` (where a lab schedules it); `exports/ANALYSES_MANIFEST.json` and the MouseReach Video Processing Progress tab show one line per analysis. See "How tissue analysis outputs get here" in [MouseReach Video Processing Progress](docs/MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md).
- `mousedb config --show` -- every machine-specific location (database, snapshot, pipeline folders, sheets folder, lab name) and where each value came from. Nothing lab-specific is in the source; everything is set once per machine with `mousedb config --machine --set <key> <value>` (shared by every login) or `mousedb config --set <key> <value>` (just you).
