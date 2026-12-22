# mousedb documentation

Every document in this repository, one line each. Add a line here when you
add a document.

## Start here

| Document | For | What it covers |
|---|---|---|
| [../README.md](../README.md) | everyone | What mousedb is, the short install, links to the operator guides |
| [../INSTALL.md](../INSTALL.md) | whoever installs or runs it | Install, shortcuts, tests and the live-folder guard, every command, the files it writes, configuration, study facts, the scheduled jobs, database locking, the snapshot |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | anyone changing the code, people and AI assistants | What to read first, the rules, what may be done without asking, tests, branches, merge and deploy, repairs, where open work is tracked |

## For the maintainer

| Document | What it covers |
|---|---|
| [MAINTAINING.md](MAINTAINING.md) | Twelve questions a new maintainer asks: purpose and parts, machines, install, deploy and going back, schedule, data and backups, first checks, standing rules, schema and export changes, known problems, settings |
| [OPERATIONS.md](OPERATIONS.md) | Runbook: the job chain in order, a health check by hand, what to check before a deploy, going back after a bad one, common faults with fixes |

## Operator guides (no knowledge of the code assumed)

| Document | What it covers |
|---|---|
| [TRACKING_SHEETS.md](TRACKING_SHEETS.md) | The Tracking Sheets tab: importing the workbooks, choosing between duplicate files, the sheets folder, starting a new cohort's sheet, templates, the day summaries that are filled automatically, the "fix these" file |
| [MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md](MOUSEREACH_VIDEO_PROCESSING_PROGRESS.md) | The progress tab and the exports folder: every export file and its data dictionary, limited exports, how reach, brain and tissue-analysis data get into the database, phase labels, exclusions, the weekly page |
| [DATA_BROWSER.md](DATA_BROWSER.md) | Looking at every table in a web browser, read-only: sorting, filtering, saving as CSV |
| [WATCHER_VIEWS.md](WATCHER_VIEWS.md) | `mousedb video-status`, `archive-status` and the web dashboard: what they count and which file they read |
| [PROTOCOL_MANAGER.md](PROTOCOL_MANAGER.md) | Making testing-schedule protocols and what Save does to an existing one |

## Not in this repository

A lab's own facts are kept out of the tool on purpose: which machine runs
the jobs, folder paths, job times, backups, the list of open problems, the
layout of that lab's workbooks, submission standards. A lab keeps these in
its own notes ([MAINTAINING.md](MAINTAINING.md), question 12).
