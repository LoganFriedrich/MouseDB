"""
Command-line interface for MouseDB.

Commands:
    mousedb-entry           # Launch PyQt GUI
    mousedb-new-cohort      # Create new cohort
    mousedb-import          # Import Excel files
    mousedb-export          # Export to Excel/Parquet
    mousedb-status          # Show database stats
"""

import argparse
import os
import sys
from pathlib import Path
from datetime import datetime


def cmd_status(args):
    """Show database status and statistics."""
    from .database import get_db, init_database

    db = init_database()
    stats = db.get_stats()

    print("\n=== MouseDB Database Status ===")
    print(f"Database: {stats['db_path']}")
    print(f"Size: {stats['db_size_mb']:.2f} MB")
    print()
    print("Record counts:")
    print(f"  Projects:           {stats['projects']}")
    print(f"  Cohorts:            {stats['cohorts']}")
    print(f"  Subjects:           {stats['subjects']}")
    print(f"  Weights:            {stats['weights']}")
    print(f"  Pellet scores:      {stats['pellet_scores']}")
    print(f"  Surgeries:          {stats['surgeries']}")
    print(f"  Ramp entries:       {stats['ramp_entries']}")
    print(f"  Ladder entries:     {stats['ladder_entries']}")
    print(f"  Virus preps:        {stats['virus_preps']}")
    print(f"  Archived summaries: {stats['archived_summaries']}")


def cmd_init(args):
    """Initialize the database."""
    from .database import init_database

    db = init_database()
    print("Database initialized successfully.")
    cmd_status(args)


def cmd_new_cohort(args):
    """Create a new cohort."""
    from .database import get_db, init_database
    from .schema import Project, Cohort, Subject

    db = init_database()

    cohort_id = args.cohort.upper()
    start_date = datetime.strptime(args.start_date, '%Y-%m-%d').date()
    num_mice = args.mice

    # Validate cohort ID format
    from .validators import validate_cohort_id
    valid, msg = validate_cohort_id(cohort_id)
    if not valid:
        print(f"Error: {msg}")
        sys.exit(1)

    project_code = cohort_id.split('_')[0]

    with db.session() as session:
        # Check if cohort exists
        existing = session.query(Cohort).filter_by(cohort_id=cohort_id).first()
        if existing:
            print(f"Error: Cohort {cohort_id} already exists")
            sys.exit(1)

        # Ensure project exists
        project = session.query(Project).filter_by(project_code=project_code).first()
        if not project:
            project = Project(project_code=project_code, project_name=project_code)
            session.add(project)

        # Create cohort
        cohort = Cohort(
            cohort_id=cohort_id,
            project_code=project_code,
            start_date=start_date,
            num_mice=num_mice,
        )
        session.add(cohort)
        session.flush()

        # Create subjects
        for i in range(1, num_mice + 1):
            subject_id = f"{cohort_id}_{i:02d}"
            subject = Subject(subject_id=subject_id, cohort_id=cohort_id)
            session.add(subject)

        session.commit()

    print(f"Created cohort {cohort_id} with {num_mice} subjects")
    print(f"  Start date: {start_date}")
    print(f"  Subjects: {cohort_id}_01 through {cohort_id}_{num_mice:02d}")


def cmd_cohort_sheets(args):
    """Show, set, or discover where this machine's cohort tracking sheets are.

    The path is lab-specific and this repository is public, so it is never in
    source: it lives in ~/.mousedb/config.json (what --set writes), the
    machine settings file every login shares (mousedb config --machine --set
    cohort_sheets_dir <path>), or the MOUSEDB_COHORT_SHEETS environment
    variable -- read in the order variable, own file, machine file.
    """
    from .cohort_sheets import (
        describe, discover, set_cohort_sheets_dir, available_cohorts,
        find_cohort_sheet, CONFIG_PATH)

    if getattr(args, 'set_aspa', None):
        target = Path(args.set_aspa)
        if not target.is_dir():
            print(f"Not a directory: {target}")
            sys.exit(1)
        from .cohort_sheets import available_aspa_cohorts, set_aspa_data_dir
        letters = available_aspa_cohorts(target)
        if not letters:
            print(f"No ASPA animal sheets in {target}")
            print('Expected workbooks named for a cohort letter, e.g. J.xlsx')
            sys.exit(1)
        cfg = set_aspa_data_dir(target)
        print(f"ASPA animal sheets: {target}")
        print(f"  cohorts with a sheet: {', '.join(letters)}")
        print(f"  saved to {cfg} (local to this machine, never committed)")
        return

    machine = getattr(args, 'machine', False)

    def save(folder):
        """Record the folder (this person's file, or the computer-wide one);
        returns the file written, exits 1 with the reason when it cannot."""
        from .sheet_sync import _ascii, record_sheets_folder
        from .config import ConfigError
        try:
            return record_sheets_folder(folder, machine=machine)
        except ConfigError as e:
            print(_ascii(f"[FAIL] {e}"))
        except PermissionError as e:
            # The machine file's folder may be writable only by an administrator.
            print(_ascii(f"[FAIL] could not write the computer-wide settings file: {e}\n"
                         "  Run this from an administrator PowerShell, or leave out "
                         "--machine to set it for yourself only."))
        sys.exit(1)

    def saved_where(cfg):
        return (f"saved to {cfg} (for every login on this computer, never committed)"
                if machine else f"saved to {cfg} (local to this machine, never committed)")

    if getattr(args, 'root', None) and not args.discover:
        print("--root goes with --discover: it says where to look.")
        sys.exit(2)
    if (getattr(args, 'save', False)) and not args.discover:
        print("--save goes with --discover; to record a folder, use --set PATH.")
        sys.exit(2)

    if args.set:
        from .sheet_sync import (_ascii, resolve_sheets_folder, print_folder_choices,
                                 machine_setting_is_hidden)
        # PATH may be the sheets' own folder or a folder above it: one folder
        # below that holds sheets is used, several make a pick list (nothing is
        # saved until one is named). Judged and recorded as an ABSOLUTE path.
        # WHY: a folder typed relative to where this was run was saved as typed,
        # and every later run from anywhere else (the scheduled job, the GUI)
        # found no such folder and said "not configured". abspath, not
        # resolve(): a mapped drive letter is kept.
        typed = Path(os.path.abspath(args.set))
        target, choices, why = resolve_sheets_folder(typed)
        if choices:
            print(_ascii(f"{why}; nothing was saved"))
            print_folder_choices(
                choices, 'mousedb cohort-sheets --set "<folder>"' + (" --machine" if machine else ""))
            sys.exit(1)
        if why:
            from .sheet_sync import snapshot_folder_of
            if not typed.is_dir():
                print(_ascii(f"Not a directory: {typed}"))
            elif snapshot_folder_of(typed):
                print(_ascii(f"REFUSING: {typed} looks like a snapshot folder, not the"))
                print("live sheets. Snapshots go stale -- point at the working copy.")
            else:
                from .sheet_projects import describe
                print(_ascii(f"No cohort tracking sheets in {typed} or any folder below it"))
                print(_ascii("Expected files named by a project's sheet name -- %s" % describe()))
            sys.exit(1)
        found = available_cohorts(target)
        cfg = save(target)
        if target != typed:
            print(_ascii(f"Found the sheets in {target} (below {typed})"))
        print(_ascii(f"Cohort sheets: {target}"))
        print(f"  cohorts with a sheet: {', '.join(found)}")
        print(_ascii(f"  {saved_where(cfg)}"))
        if machine:
            hidden = machine_setting_is_hidden(target)
            if hidden:
                print(_ascii(f"  {hidden}"))
        return

    if args.discover:
        # Reports only. It records a folder only when --save is given, and then
        # only when exactly one folder holds sheets: with several, a person picks.
        from .cohort_sheets import sheet_folders_in, describe_sheet_folder
        from .sheet_sync import _ascii
        root = getattr(args, 'root', None)
        print("Looking for cohort tracking sheets%s..." % (
            _ascii(f" below {root}") if root else ""))
        if root and not Path(root).is_dir():
            print(_ascii(f"Not a directory: {root}"))
            sys.exit(1)
        hits = sheet_folders_in([os.path.abspath(root)] if root else None)
        if not hits:
            print("Found none. Say where they are:")
            print('    mousedb cohort-sheets --set "<path>"')
            sys.exit(1)
        for i, f in enumerate(hits, 1):
            print(_ascii(f"  [{i}] {describe_sheet_folder(f)}"))
            print(_ascii(f"      cohorts: {', '.join(f.cohorts) or '(none)'}"))
        if getattr(args, 'save', False):
            if len(hits) == 1:
                cfg = save(hits[0].path)
                print(_ascii(f"\nSaved {hits[0].path}: {saved_where(cfg)}"))
            else:
                print("\nMore than one, so nothing was saved. Pick one with:")
                print('    mousedb cohort-sheets --set "<path>"' + (" --machine" if machine else ""))
                sys.exit(1)
        elif len(hits) == 1:
            print("\nNothing was saved. To use it:")
            print('    mousedb cohort-sheets --set "%s"%s' % (
                hits[0].path, " --machine" if machine else ""))
        else:
            print("\nMore than one. Pick with:")
            print('    mousedb cohort-sheets --set "<path>"')
        return

    print(describe())
    if args.cohort:
        # The cohort is read by the same rule as every other command that takes
        # one. WHY: this would otherwise keep only the trailing number, so asking for
        # another project's cohort 01 (or an animal id ending in 01) showed
        # a different cohort's sheet under the name that was asked for.
        from .sheet_sync import requested_cohort_id, _ascii
        cohort_id, why = requested_cohort_id(args.cohort)
        print()
        if why:
            print(_ascii(why))
            sys.exit(1)
        sheet = find_cohort_sheet(cohort_id)
        if sheet is None:
            print(f"No sheet found for {cohort_id}")
        else:
            import datetime
            m = datetime.date.fromtimestamp(sheet.stat().st_mtime)
            print(_ascii(f"{cohort_id}: {sheet}"))
            print(f"  {sheet.stat().st_size // 1024} KB, last edited {m}")


def cmd_import(args):
    """Import Excel tracking sheets -- through mousedb.sheet_sync, like every
    other route (the Tracking Sheets tab, the scheduled job, the update button).

    WHY it delegates: until 2026-10 this command called the importer itself.
    ``--all`` threw every cohort's errors and warnings away, recorded nothing
    in the import ledger (so the Tracking Sheets tab could not see it), did not
    wait for the database lock the other imports share, and exited 0 even when
    every cohort failed -- and the "Update the database" button ran exactly
    this. Now each cohort's outcome is printed with its warning count, written
    to the ledger (unless --dry-run), and any failure exits 1.

    Every refusal of a folder (none configured, missing, a snapshot) or of a
    named file (missing, in a snapshot folder, named as a copy, a lock file or
    a tool's export) happens BEFORE the database is opened, so it touches
    nothing at all. One refusal comes later: a --file whose name says no
    cohort at all is refused by the importer's own naming rule, after the
    database is opened but before anything is read from the file or imported.
    """
    from . import sheet_sync
    from .cohort_sheets import cohort_sheets_dir, describe

    if not args.all and not args.file:
        # WHY a sentence: with neither, this would otherwise crash on Path(None).
        print("Say what to import: --all (every cohort's sheet) or --file <workbook>.")
        sys.exit(1)

    if args.all:
        # Where the sheets actually are, not a stale default. A default that
        # points at a folder that no longer exists would make this command
        # find nothing and say so in
        # a way that read like "nothing to import".
        if args.directory:
            # Absolute, so the ledger records where the sheets were read from.
            cohorts_dir = Path(os.path.abspath(args.directory))
            if not cohorts_dir.is_dir():
                # WHY its own sentence: this would otherwise print only the CONFIGURED
                # folder's description, which says nothing about the folder
                # that was actually named.
                print(sheet_sync._ascii(f"Not a folder: {cohorts_dir} -- nothing was imported."))
                sys.exit(1)
        else:
            cohorts_dir = cohort_sheets_dir()
        if cohorts_dir is None or not cohorts_dir.exists():
            print(describe())
            sys.exit(1)
        print(sheet_sync._ascii(f"Reading cohort sheets from: {cohorts_dir}"))
        snapshot = sheet_sync.snapshot_folder_of(cohorts_dir)
        if snapshot:
            print(sheet_sync._ascii(
                f"REFUSED: that folder is inside '{snapshot}', a snapshot or archive "
                "folder, not the live sheets."))
            # WHY each sentence: a snapshot copy stops at the day it was taken,
            # and can be nearly empty while the live sheet holds the full record.
            # This route replaces each cohort's animal records with what the
            # sheet holds and only ADDS its other rows, so an old copy would
            # both wipe newer records and leave rows no later import removes.
            print("Copies kept there go out of date -- one can be nearly empty while")
            print("the live sheet holds the full record. Importing them would replace")
            print("each cohort's animal records with the old copy's, and the rows they")
            print("add stay in the database for good. Point at the live folder instead:")
            print(describe())
            sys.exit(1)
    else:
        excel_path = Path(args.file)
        if not excel_path.is_file():
            print(sheet_sync._ascii(f"Error: File not found: {excel_path}"))
            sys.exit(1)
        # REFUSED, not warned about. WHY: this route REPLACES the cohort's
        # animal records with the file's contents, so a stale copy (it would otherwise
        # be imported after a warning) overwrote good records until the next
        # scheduled import, and its rows stayed for good. The same files the
        # folder route never reads are refused here -- see
        # sheet_sync.refuse_sheet_file.
        refusal = sheet_sync.refuse_sheet_file(excel_path)
        if refusal:
            why, instead = refusal
            print(sheet_sync._ascii(f"REFUSED: {excel_path} was not imported."))
            print(sheet_sync._ascii(f"  Why: {why}."))
            # No full stop after it: the instruction can end in a command,
            # and a copied full stop would become part of that command.
            print(sheet_sync._ascii(f"  Instead: {instead}"))
            sys.exit(1)

    from .database import init_database
    init_database()

    if args.all:
        # One chosen sheet per cohort (a pinned file, else the newest), the
        # same choice the Tracking Sheets tab shows -- not every file whose
        # name matches, which is what this route would otherwise import.
        result = sheet_sync.import_cohorts(
            None, dry_run=args.dry_run, triggered_by="mousedb-import",
            sheets_dir=cohorts_dir if args.directory else None)
        ok = sheet_sync.print_import_result(result)
    else:
        result = sheet_sync.import_sheet_file(
            excel_path, dry_run=args.dry_run, triggered_by="mousedb-import --file")
        # Ten warnings shown, as this route always showed; the count says how
        # many more there were.
        ok = sheet_sync.print_import_result(result, show_warnings=10)

    # Auto-run completeness check after successful (non-dry-run) import
    if not args.dry_run:
        try:
            from .database import get_db
            from .diagnostics import check_all_cohorts, print_completeness_report

            print(f"\n{'=' * 60}")
            print("POST-IMPORT COMPLETENESS CHECK")
            print(f"{'=' * 60}")

            db = get_db()
            with db.session() as session:
                report = check_all_cohorts(session)
                print_completeness_report(report, verbose=False)
        except Exception as e:
            print(f"\nWarning: Could not run completeness check: {e}")

    # Last, after the report: a failed cohort fails the command. WHY: the
    # update button and any scheduler read the exit code, and this command
    # would otherwise exit 0 whatever happened, so a failing import looks green.
    if not ok:
        print("[FAIL] the import did not complete for every cohort -- the reasons are above")
        raise SystemExit(1)


def _sheet_folders():
    """Every folder this machine names as holding the animal sheets mousedb
    imports from: the cohort sheets folder and the ASPA folder, both as
    configured and as found. WHY both: the finders return a folder only while
    it holds sheets, and a configured folder that is briefly offline or empty
    is still the source of record."""
    from . import cohort_sheets as cs
    from .config import get as config_get
    found = []
    for lookup in (lambda: config_get("cohort_sheets_dir"),
                   lambda: config_get("aspa_data_dir"),
                   lambda: os.environ.get(cs.ENV_VAR),
                   lambda: os.environ.get(cs.ASPA_ENV_VAR),
                   cs.cohort_sheets_dir, cs.aspa_data_dir):
        try:
            value = lookup()
        except Exception:  # an unreadable setting must not stop the check
            value = None
        if value:
            found.append(Path(value))
    return found


def _is_inside(path, folder):
    """True if ``path`` is ``folder`` or lies under it, judged on the typed
    path and on the resolved one. WHY both: a mapped drive letter and the
    network name behind it are the same folder."""
    def forms(p):
        out = {os.path.normcase(os.path.abspath(str(p)))}
        try:
            out.add(os.path.normcase(os.path.realpath(str(p))))
        except (OSError, ValueError):
            pass
        return out
    for p in forms(path):
        for f in forms(folder):
            if p == f or p.startswith(f.rstrip("\\/") + os.sep):
                return True
    return False


def _export_refusal(output, is_folder):
    """Why ``mousedb export`` must not write to ``output``, or None.

    WHY this exists: the export writes with pandas' ExcelWriter, which empties
    whatever file is at the path without asking. Pointed at a tracking
    workbook, it replaced the sheet -- the lab's record -- with a rebuild from
    the database: no formulas, and none of the columns the database does not
    hold. So an export is never written:
      * inside a folder the sheets are read from (they are read-only to
        mousedb's exports), whatever its name;
      * under a name the sheet finder takes for a cohort's tracking sheet,
        wherever it is. That name would empty the workbook already there, and
        a file so named that later reaches the sheets folder would be imported
        as the cohort's sheet, replacing its animal records with the rebuild's.
    """
    target = Path(os.path.abspath(output))
    for folder in _sheet_folders():
        if _is_inside(target, folder):
            return ("it is inside %s, a folder the animal sheets are read from, and an "
                    "export never writes there" % folder)
    if not is_folder:
        from .cohort_sheets import _sheet_cohort
        if _sheet_cohort(target.name):
            return ("'%s' is named as a cohort's tracking sheet; saved under that name, the "
                    "export would empty any workbook already there and could later be "
                    "imported as that cohort's sheet" % target.name)
    return None


def cmd_export(args):
    """Export data to Excel or Parquet.

    An --output that is inside a sheets folder, or that is named as a cohort's
    tracking sheet, is refused before the database is opened -- see
    _export_refusal for why."""
    if args.output:
        from .sheet_sync import _ascii
        why = _export_refusal(args.output, is_folder=bool(args.all_formats))
        if why:
            print(_ascii("REFUSED: nothing was exported to %s" % os.path.abspath(args.output)))
            print(_ascii("  Why: %s." % why))
            # No full stop after it: the advice ends in an option a person
            # may copy, and a copied full stop would become part of it.
            print("  Instead: give an --output in another folder, or leave --output out to "
                  "write into mousedb's exports folder")
            sys.exit(1)

    from .database import get_db, init_database
    from .exporters import (
        export_cohort_to_excel, export_unified_to_parquet,
        export_odc_format, export_all_formats
    )

    db = init_database()

    if args.unified:
        output_path = Path(args.output) if args.output else None
        export_unified_to_parquet(db, output_path)
    elif args.all_formats:
        cohort_id = args.cohort.upper()
        output_dir = Path(args.output) if args.output else None
        export_all_formats(db, cohort_id, output_dir)
    elif args.odc:
        cohort_id = args.cohort.upper()
        output_path = Path(args.output) if args.output else None
        export_odc_format(db, cohort_id, output_path)
    else:
        cohort_id = args.cohort.upper()
        output_path = Path(args.output) if args.output else None
        export_cohort_to_excel(db, cohort_id, output_path)


def cmd_check(args):
    """Run data completeness diagnostics."""
    import json
    from .database import init_database
    from .diagnostics import (
        check_all_cohorts, check_cohort_completeness,
        print_completeness_report, print_cohort_report, format_report_as_dict
    )

    db = init_database()

    with db.session() as session:
        if args.cohort:
            cohort_id = args.cohort.upper()
            report_single = check_cohort_completeness(session, cohort_id)
            if args.json:
                # Wrap single cohort in a full report structure for consistency
                from .diagnostics import CompletenessReport
                from .config import require
                full_report = CompletenessReport(
                    cohorts=[report_single],
                    db_path=str(require("db_path")),
                )
                print(json.dumps(format_report_as_dict(full_report), indent=2))
            else:
                print_cohort_report(report_single, verbose=args.verbose)
        else:
            report = check_all_cohorts(session)
            if args.json:
                print(json.dumps(format_report_as_dict(report), indent=2))
            else:
                print_completeness_report(report, verbose=args.verbose)


def cmd_entry(args):
    """Launch the PyQt data entry GUI."""
    try:
        from .gui.app import main as gui_main
        gui_main()
    except ImportError as e:
        print(f"Error: GUI dependencies not available: {e}")
        print("Install PyQt5: pip install PyQt5")
        sys.exit(1)


def cmd_browse(args):
    """Browse database tables in the terminal."""
    from .database import init_database
    from .schema import (
        Project, Cohort, Subject, Weight, PelletScore, Surgery,
        RampEntry, VirusPrep
    )

    db = init_database()

    # Define available tables with their models and columns
    TABLES = {
        'projects': (Project, ['project_code', 'project_name', 'description']),
        'cohorts': (Cohort, ['cohort_id', 'project_code', 'start_date', 'num_mice', 'notes']),
        'subjects': (Subject, ['subject_id', 'cohort_id', 'date_of_birth', 'sex', 'notes']),
        'weights': (Weight, ['id', 'subject_id', 'date', 'weight_grams', 'entered_by']),
        'pellet_scores': (PelletScore, ['id', 'subject_id', 'session_date', 'test_phase', 'tray_type', 'tray_number', 'pellet_number', 'score']),
        'ramp_entries': (RampEntry, ['id', 'subject_id', 'date', 'day_number', 'body_weight', 'food_offered', 'food_remaining']),
        'surgeries': (Surgery, ['id', 'subject_id', 'surgery_date', 'surgery_type', 'force_kdyn', 'displacement_um', 'surgeon']),
        'virus_preps': (VirusPrep, ['id', 'cohort_id', 'prep_date', 'virus_name', 'lot_number', 'original_titer', 'final_titer']),
    }

    table_name = args.table.lower() if args.table else None

    if args.list or table_name is None:
        # List all tables with record counts
        print("\n=== Database Tables ===\n")
        with db.session() as session:
            for name, (model, cols) in TABLES.items():
                count = session.query(model).count()
                print(f"  {name:15} {count:>6,} records")
        print("\nUse: mousedb browse <table_name> [--limit N]")
        return

    if table_name not in TABLES:
        print(f"Error: Unknown table '{table_name}'")
        print(f"Available tables: {', '.join(TABLES.keys())}")
        sys.exit(1)

    model, columns = TABLES[table_name]
    limit = args.limit

    print(f"\n=== {table_name.upper()} ===\n")

    with db.session() as session:
        query = session.query(model)

        # Apply filter if provided
        if args.filter:
            # Simple filter: column=value
            try:
                col_name, value = args.filter.split('=', 1)
                col_name = col_name.strip()
                value = value.strip()
                if hasattr(model, col_name):
                    from sqlalchemy import String
                    col = getattr(model, col_name)
                    # Check if it's a string column for LIKE matching
                    if hasattr(col.type, 'impl') or isinstance(col.type, String):
                        query = query.filter(col.like(f'%{value}%'))
                    else:
                        query = query.filter(col == value)
            except ValueError:
                print(f"Warning: Invalid filter format. Use column=value")

        total = query.count()
        records = query.limit(limit).all()

        # Calculate column widths
        col_widths = {col: len(col) for col in columns}
        for record in records:
            for col in columns:
                val = str(getattr(record, col, '') or '')
                if len(val) > 30:
                    val = val[:27] + '...'
                col_widths[col] = max(col_widths[col], len(val))

        # Print header
        header = ' | '.join(col.ljust(col_widths[col]) for col in columns)
        print(header)
        print('-' * len(header))

        # Print rows
        for record in records:
            row_vals = []
            for col in columns:
                val = str(getattr(record, col, '') or '')
                if len(val) > 30:
                    val = val[:27] + '...'
                row_vals.append(val.ljust(col_widths[col]))
            print(' | '.join(row_vals))

        print(f"\nShowing {len(records)} of {total:,} records")
        if len(records) < total:
            print(f"Use --limit to see more (e.g., --limit 100)")


def cmd_dump(args):
    """Dump database tables to CSV files for human inspection."""
    import pandas as pd
    from .database import init_database
    from .schema import (
        Project, Cohort, Subject, Weight, PelletScore, Surgery,
        RampEntry, VirusPrep, AuditLog
    )

    db = init_database()

    # Output directory
    from .config import require
    output_dir = Path(args.output) if args.output else require("mousedb_root") / "database_dump"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Tables to export
    TABLES = {
        'projects': Project,
        'cohorts': Cohort,
        'subjects': Subject,
        'weights': Weight,
        'pellet_scores': PelletScore,
        'ramp_entries': RampEntry,
        'surgeries': Surgery,
        'virus_preps': VirusPrep,
        'audit_log': AuditLog,
    }

    # Filter to specific table if requested
    if args.table:
        table_name = args.table.lower()
        if table_name not in TABLES:
            print(f"Error: Unknown table '{table_name}'")
            print(f"Available tables: {', '.join(TABLES.keys())}")
            sys.exit(1)
        tables_to_export = {table_name: TABLES[table_name]}
    else:
        tables_to_export = TABLES

    print(f"\n=== Dumping Database Tables to CSV ===")
    print(f"Output directory: {output_dir}\n")

    with db.session() as session:
        for table_name, model in tables_to_export.items():
            # Query all records
            records = session.query(model).all()

            if not records:
                print(f"  {table_name}: (empty)")
                continue

            # Convert to list of dicts
            data = []
            for record in records:
                row = {}
                for col in model.__table__.columns:
                    row[col.name] = getattr(record, col.name)
                data.append(row)

            # Create DataFrame and save
            df = pd.DataFrame(data)
            output_path = output_dir / f"{table_name}.csv"
            df.to_csv(output_path, index=False)
            print(f"  {table_name}: {len(df):,} rows -> {output_path.name}")

    print(f"\nDump complete! Open the CSV files in Excel or any spreadsheet program.")
    print(f"Location: {output_dir}")


def cmd_video_status(args):
    """Show video pipeline status from watcher.db."""
    from .watcher_bridge import (
        WatcherBridge, STATE_DISPLAY, ALL_STATES, DONE_STATES,
        watcher_scope, watcher_db_last_written, watcher_scope_lines,
    )

    bridge = WatcherBridge()

    if not bridge.is_available:
        print(f"\n  Video pipeline status unavailable.")
        print(f"  {bridge.status.message}")
        print(f"\n  The watcher tracks video processing state in watcher.db.")
        print(f"  It will become available after the watcher processes its first video.")
        return

    summary = bridge.get_pipeline_summary()

    # JSON output
    if getattr(args, 'json', False):
        import json
        output = {
            'watcher_db': str(bridge.status.db_path),
            # Whose records these are: this computer's watcher only (see
            # watcher_scope_lines). The pipeline census has the whole state.
            'scope': watcher_scope(bridge.status),
            'watcher_db_last_written': watcher_db_last_written(bridge.status),
            'summary': {
                'total_videos': summary.total_videos,
                'total_collages': summary.total_collages,
                'by_state': summary.by_state,
                'fully_processed_pct': round(summary.fully_processed_pct, 1),
                'in_progress': summary.in_progress_count,
                'in_review': summary.in_review_count,
                'not_on_this_node': summary.not_on_this_node_count,
                'failed': summary.failed_count,
                'quarantined': summary.quarantined_count,
                'other': summary.other_states,
            },
            'cohorts': bridge.get_cohort_rollup(),
        }
        if getattr(args, 'by_animal', False):
            animals = bridge.get_animal_rollup()
            if getattr(args, 'cohort', None):
                animals = [a for a in animals
                           if a.cohort_id == args.cohort.upper()]
            output['animals'] = [
                {
                    'subject_id': a.subject_id,
                    'cohort_id': a.cohort_id,
                    'total_videos': a.total_videos,
                    'by_state': a.by_state,
                    'failed_videos': a.failed_videos,
                    'quarantined': a.quarantined,
                    'in_progress': a.in_progress,
                    'in_review': a.in_review,
                    'not_on_this_node': a.not_on_this_node,
                    'other': a.other,
                    'latest_activity': a.latest_activity,
                } for a in animals
            ]
        if getattr(args, 'show_errors', False):
            output['failed_videos'] = bridge.get_failed_videos()
        print(json.dumps(output, indent=2, default=str))
        return

    # Text output
    print(f"\n=== Video Pipeline Status ===")
    for line in watcher_scope_lines(bridge.status):
        print(line)

    done = sum(summary.by_state.get(s, 0) for s in DONE_STATES)
    # In progress = work the pipeline still has to do here. Videos waiting for
    # a reviewer, and videos this computer has no file for, are counted on
    # their own: they would otherwise be folded into 'in progress'.
    in_progress = summary.in_progress_count

    print(f"\nOverall: {summary.total_videos} videos, "
          f"{summary.total_collages} collages")
    print(f"Completed: {summary.fully_processed_pct:.1f}%  "
          f"({done} done, {in_progress} in progress, "
          f"{summary.in_review_count} waiting for review, "
          f"{summary.not_on_this_node_count} not on this computer, "
          f"{summary.failed_count} failed, "
          f"{summary.quarantined_count} quarantined)")
    if summary.other_states:
        print("States mousedb does not know (counted in none of the above): "
              + ", ".join(f"{st}={n}" for st, n in sorted(summary.other_states.items())))

    if summary.by_state:
        print(f"\nBy state:")
        for state in ALL_STATES + sorted(summary.other_states):
            count = summary.by_state.get(state, 0)
            if count > 0:
                label = STATE_DISPLAY.get(state, {}).get('label', state)
                print(f"  {label:24s} {count:>5d}")

    # Per-cohort rollup (default view)
    # Every video is in exactly one of Done .. Other, so each row's columns
    # add up to its Videos.
    cohorts = bridge.get_cohort_rollup()
    if cohorts:
        print(f"\nBy cohort:")
        print(f"  {'Cohort':<12} {'Animals':>7} {'Videos':>7} "
              f"{'Done':>6} {'In Progress':>12} {'In Review':>10} "
              f"{'Not Here':>9} {'Failed':>7} {'Quarantined':>12} "
              f"{'Other':>6} {'Pct':>6}")
        print(f"  {'-' * 105}")
        for cid, data in sorted(cohorts.items()):
            pct = (data['fully_processed'] / data['total_videos'] * 100
                   if data['total_videos'] > 0 else 0)
            print(f"  {cid:<12} {data['animals']:>7} "
                  f"{data['total_videos']:>7} "
                  f"{data['fully_processed']:>6} {data['in_progress']:>12} "
                  f"{data['in_review']:>10} {data['not_on_this_node']:>9} "
                  f"{data['failed']:>7} {data['quarantined']:>12} "
                  f"{sum(data['other'].values()):>6} {pct:>5.1f}%")

    # Per-animal breakdown (if requested)
    if getattr(args, 'by_animal', False):
        animals = bridge.get_animal_rollup()
        if getattr(args, 'cohort', None):
            animals = [a for a in animals
                       if a.cohort_id == args.cohort.upper()]

        if animals:
            print(f"\nBy animal:")
            print(f"  {'Subject':<12} {'Total':>6} {'Done':>6} "
                  f"{'In Progress':>12} {'In Review':>10} "
                  f"{'Not Here':>9} {'Failed':>7} {'Quarantined':>12} "
                  f"{'Other':>6}")
            print(f"  {'-' * 89}")
            for a in animals:
                a_done = sum(a.by_state.get(s, 0) for s in DONE_STATES)
                print(f"  {a.subject_id:<12} {a.total_videos:>6} "
                      f"{a_done:>6} {a.in_progress:>12} {a.in_review:>10} "
                      f"{a.not_on_this_node:>9} {a.failed_videos:>7} "
                      f"{a.quarantined:>12} {sum(a.other.values()):>6}")

    # Failed/quarantined details (if requested)
    if getattr(args, 'show_errors', False):
        failed = bridge.get_failed_videos()
        if failed:
            print(f"\nFailed/Quarantined videos ({len(failed)}):")
            for v in failed[:20]:
                sid = v.get('animal_id', '?')
                print(f"  {v['video_id']}  ({sid})  "
                      f"state={v['state']}  errors={v.get('error_count', 0)}")
                if v.get('error_message'):
                    print(f"    {v['error_message'][:80]}")
            if len(failed) > 20:
                print(f"  ... and {len(failed) - 20} more")
        else:
            print(f"\nNo failed or quarantined videos.")


def cmd_archive_status(args):
    """Show archive processing and version compliance status."""
    from .watcher_bridge import (
        WatcherBridge,
        watcher_scope, watcher_db_last_written, watcher_scope_lines,
    )

    bridge = WatcherBridge()

    if not bridge.is_available:
        print("\n  Archive status unavailable.")
        print(f"  {bridge.status.message}")
        print("\n  The watcher tracks video processing state in watcher.db.")
        print("  It will become available after the watcher processes its first video.")
        return

    summary = bridge.get_archive_summary()

    # JSON output
    if getattr(args, 'json', False):
        import json
        cohort_rollup = bridge.get_archive_cohort_rollup()
        output = {
            'watcher_db': str(bridge.status.db_path),
            # Whose records these are: this computer's watcher only (see
            # watcher_scope_lines). The pipeline census has the whole state.
            'scope': watcher_scope(bridge.status),
            'watcher_db_last_written': watcher_db_last_written(bridge.status),
            'versions_json': str(summary.versions_path) if summary.versions_path else None,
            'versions': (summary.versions_info.get('versions', {})
                         if summary.versions_info else {}),
            'summary': {
                'total_videos': summary.total_videos,
                'archived': summary.archived,
                'outdated': summary.outdated,
                'crystallized': summary.crystallized,
                'in_pipeline': summary.in_pipeline,
                'failed': summary.failed,
                # Held until a person fixes the recording; not a failure.
                'quarantined': summary.quarantined,
                'in_review': summary.in_review,
                'not_on_this_node': summary.not_on_this_node,
                'other': summary.other,
            },
            'cohorts': [
                {
                    'cohort_id': c.cohort_id,
                    'total_videos': c.total_videos,
                    'archived': c.archived,
                    'outdated': c.outdated,
                    'crystallized': c.crystallized,
                    'in_pipeline': c.in_pipeline,
                    'failed': c.failed,
                    'quarantined': c.quarantined,
                    'in_review': c.in_review,
                    'not_on_this_node': c.not_on_this_node,
                    'other': c.other,
                    'completion_pct': round(c.completion_pct, 1),
                    'crystallized_label': c.crystallized_label,
                }
                for c in cohort_rollup
            ],
        }
        if getattr(args, 'verbose', False) or getattr(args, 'cohort', None):
            cohort_filter = getattr(args, 'cohort', None)
            if cohort_filter:
                cohort_filter = cohort_filter.upper()
            animal_rollup = bridge.get_archive_animal_rollup(cohort=cohort_filter)
            output['animals'] = [
                {
                    'subject_id': a.subject_id,
                    'cohort_id': a.cohort_id,
                    'total_videos': a.total_videos,
                    'archived': a.archived,
                    'outdated': a.outdated,
                    'crystallized': a.crystallized,
                    'in_pipeline': a.in_pipeline,
                    'failed': a.failed,
                    'quarantined': a.quarantined,
                    'in_review': a.in_review,
                    'not_on_this_node': a.not_on_this_node,
                    'other': a.other,
                    'crystallized_label': a.crystallized_label,
                }
                for a in animal_rollup
            ]
        print(json.dumps(output, indent=2, default=str))
        return

    # Text output
    print("\n=== Archive Processing Status ===")
    for line in watcher_scope_lines(bridge.status):
        print(line)
    if summary.versions_path:
        print(f"Versions: {summary.versions_path}")

    if summary.versions_info and summary.versions_info.get('versions'):
        v = summary.versions_info['versions']
        ver_str = ', '.join(f"{k}={val}" for k, val in v.items())
        print(f"Current: {ver_str}")

    print()

    # Per-cohort progress bars
    cohort_rollup = bridge.get_archive_cohort_rollup()
    if cohort_rollup:
        max_cid = max(len(c.cohort_id) for c in cohort_rollup)
        max_total = max(c.total_videos for c in cohort_rollup)
        total_digits = len(str(max_total))

        for c in cohort_rollup:
            bar_width = 16
            if c.total_videos > 0:
                filled = int(bar_width * c.complete_count / c.total_videos)
            else:
                filled = 0
            bar = '=' * filled
            if filled < bar_width and filled > 0:
                bar = bar[:-1] + '>'
            bar = bar.ljust(bar_width)

            details = []
            if c.outdated > 0:
                details.append(f"{c.outdated} outdated")
            if c.in_pipeline > 0:
                details.append(f"{c.in_pipeline} in pipeline")
            if c.in_review > 0:
                details.append(f"{c.in_review} waiting for review")
            if c.not_on_this_node > 0:
                details.append(f"{c.not_on_this_node} not on this computer")
            for st, n in sorted(c.other.items()):
                details.append(f"{n} {st}")
            if c.quarantined > 0:
                details.append(f"{c.quarantined} quarantined")
            if c.failed > 0:
                details.append(f"{c.failed} failed")
            if c.crystallized > 0 and c.crystallized_label:
                details.append(f"crystallized: {c.crystallized_label}")
            elif c.crystallized > 0:
                details.append(f"{c.crystallized} crystallized")

            detail_str = f"  ({', '.join(details)})" if details else ""

            print(f"{c.cohort_id:<{max_cid}}  [{bar}]  "
                  f"{c.complete_count:>{total_digits}}/{c.total_videos:<{total_digits}} videos  "
                  f"{c.completion_pct:>5.1f}%{detail_str}")

    print()

    # Overall summary
    total_current = summary.archived + summary.crystallized
    if summary.total_videos > 0:
        overall_pct = total_current / summary.total_videos * 100
    else:
        overall_pct = 0
    print(f"Version compliance: {summary.archived}/{summary.total_videos} "
          f"current ({overall_pct:.0f}%)")
    if summary.outdated > 0:
        print(f"Outdated (need reprocess): {summary.outdated}")
    if summary.crystallized > 0:
        print(f"Crystallized: {summary.crystallized}")
    if summary.in_review > 0:
        print(f"Waiting for review (triage / deep review): {summary.in_review}")
    if summary.not_on_this_node > 0:
        print(f"Not on this computer (no file here): {summary.not_on_this_node}")
    if summary.quarantined > 0:
        print(f"Quarantined (held until a person fixes the recording): "
              f"{summary.quarantined}")
    if summary.failed > 0:
        print(f"Failed: {summary.failed}")
    if summary.other:
        print("States mousedb does not know: "
              + ", ".join(f"{st}={n}" for st, n in sorted(summary.other.items())))

    # Per-animal breakdown (verbose or specific cohort)
    if getattr(args, 'verbose', False) or getattr(args, 'cohort', None):
        cohort_filter = getattr(args, 'cohort', None)
        if cohort_filter:
            cohort_filter = cohort_filter.upper()
        animal_rollup = bridge.get_archive_animal_rollup(cohort=cohort_filter)

        if animal_rollup:
            header = "Per-animal breakdown"
            if cohort_filter:
                header += f" ({cohort_filter})"
            print(f"\n{header}:")
            # Every video is in exactly one column from Archived to Other,
            # so each row adds up to Total. WHY: without Quarantined and
            # Other columns a held video or one in a state mousedb does not
            # know was in no column, and the row did not add up.
            print(f"  {'Subject':<12} {'Total':>6} {'Archived':>9} "
                  f"{'Outdated':>9} {'Crystal':>8} {'Pipeline':>9} "
                  f"{'Review':>7} {'NotHere':>8} {'Quarant':>8} "
                  f"{'Failed':>7} {'Other':>6}")
            print(f"  {'-' * 94}")
            for a in animal_rollup:
                print(f"  {a.subject_id:<12} {a.total_videos:>6} "
                      f"{a.archived:>9} {a.outdated:>9} "
                      f"{a.crystallized:>8} {a.in_pipeline:>9} "
                      f"{a.in_review:>7} {a.not_on_this_node:>8} "
                      f"{a.quarantined:>8} {a.failed:>7} "
                      f"{sum(a.other.values()):>6}")


# =========================================================================

def cmd_backfill_phases(args):
    """Backfill test_phase and phase_group across pellet_scores and reach_data."""
    from .backfill import backfill_phases, print_stats

    stats = backfill_phases(dry_run=args.dry_run)
    print_stats(stats)


def cmd_missing_videos(args):
    """List (and optionally write, or acknowledge) hand-scored sessions with no
    video anywhere in the reaching pipeline."""
    from .missing_videos import run_args
    raise SystemExit(run_args(args))


def cmd_sheet_progress(args):
    """How far along the videos are, counted against the tracking sheets
    (read only; mousedb.session_states)."""
    from .session_states import run_args
    raise SystemExit(run_args(args))


def cmd_recording_issues(args):
    """List the sessions whose recording failed (from the last pipeline
    census) and, with --import, bring the database's record of them up to
    date (recording_issues.import_from_census)."""
    from .recording_issues import import_from_census, load_census, recordings
    try:
        census = load_census()
    except (OSError, ValueError) as e:
        print("[FAIL] the pipeline view could not be read: %s" % e)
        raise SystemExit(1)
    if census is None:
        print("[FAIL] no pipeline view has been taken yet (press 'Refresh pipeline view' on "
              "the MouseReach Video Processing Progress tab, or wait for the nightly snapshot job)")
        raise SystemExit(1)
    recs = recordings(census)
    print("Failed recordings in the pipeline view of %s: %d" % (census.get("generated_at"),
                                                               len(recs)))
    for r in recs:
        print("  recording failed: %s, %s (%d session(s))" % (
            str(r.get("collage")).encode("ascii", "replace").decode(),
            str(r.get("reason")).encode("ascii", "replace").decode(),
            len(r.get("sessions") or [])))
    if args.do_import:
        c = import_from_census(census)
        if c.get("skipped"):
            print("Nothing imported: %s" % c["skipped"])
        else:
            print("[OK] database: %d added, %d updated, %d removed"
                  % (c["added"], c["updated"], c["removed"]))


def cmd_hand_scores(args):
    """Write the hand pellet scores file the reaching pipeline reads."""
    from .hand_scores_file import main
    # Its own exit status: a failed write must not exit 0.
    raise SystemExit(main([]))


def cmd_import_brains(args):
    """Import BrainGlobe brain data into connectome.db."""
    # Where MouseBrain's 2_Data_Summary is: given, or derived from the configured
    # pipeline root. Resolved BEFORE the database is opened so an unconfigured
    # machine stops with the exact `mousedb config --set` line and touches
    # nothing. WHY: this would otherwise reference a module constant that no longer
    # existed -- a NameError on every run without --summary-dir (2026-08).
    summary_dir = None
    if args.summary_dir:
        summary_dir = Path(args.summary_dir)
    elif args.all:
        from .config import require
        summary_dir = require("mousebrain_pipeline_root") / "3D_Cleared" / "2_Data_Summary"

    if args.dry_run:
        return _import_brains_body(args, summary_dir)
    # Under the cross-task mutex. WHY: this import commits to connectome.db like
    # the reach import and the snapshot's long reads, but did not take the mutex
    # they share -- so scheduled runs failed "database is locked" while
    # another task held the database. Waiting its turn costs
    # seconds; failing costs everything until the next scheduled run. The
    # body returns 1 on failure, and the with-block releases the lock on any
    # exit from it, normal or not.
    #
    # The retry wrapper handles the blockage the mutex CANNOT: a lock held by a
    # program outside this tool (see db_contention). This import normally
    # finishes in seconds, so a run that fails is almost always one that met a
    # neighbor, and without a retry the whole interval until the next
    # scheduled run was lost (a whole day, for a daily job).
    from .task_mutex import hold
    from .db_contention import DatabaseBusy, retry_while_locked

    def once():
        with hold(waiting_for="another database task"):
            return _import_brains_body(args, summary_dir)

    from .task_mutex import LockWaitTimeout
    try:
        return retry_while_locked(once, what="The brain import",
                                  announce=lambda m: print(m, flush=True))
    except DatabaseBusy as busy:
        print("  [FAIL] %s" % busy, flush=True)
        return 1
    except LockWaitTimeout as waited:
        print("  [FAIL] brain import not run: %s" % waited, flush=True)
        return 1


def _import_brains_body(args, summary_dir):
    """The database part of cmd_import_brains (see there).

    Returns 1 when anything it was asked to import did not land, else 0; in
    that case its LAST line starts with ``[FAIL]`` and names what was left out.
    WHY both: the operating system's scheduler judges the job by its exit code,
    and a check that reads the job's log looks for lines that START with
    ``[FAIL]``. A refused brain would otherwise be reported only as "[FAIL]" in the
    middle of its own line while the job exited 0, so the scheduler showed
    success over brains that never reached the database."""
    import csv as csv_mod
    from .database import init_database
    from .importers import BrainGlobeImporter
    from .schema import Base, BrainSample, RegionCount, ElifeRegionCount

    db = init_database()
    # Ensure all tables exist (including new elife_region_counts)
    Base.metadata.create_all(db.engine)

    importer = BrainGlobeImporter(db)
    dry_run = args.dry_run
    prefix = "[DRY RUN] " if dry_run else ""

    if args.calibration:
        # Import calibration runs only
        cal_csv = Path(args.calibration)
        result = importer.import_calibration_runs(cal_csv, dry_run=dry_run)
        _print_import_result("Calibration runs", result)
        if not result['success']:
            print("[FAIL] calibration runs NOT imported from %s -- see the lines above"
                  % cal_csv.name)
            return 1
        return 0

    if args.csv:
        # Import single per-brain CSV
        csv_path = Path(args.csv)
        brain_id = args.brain
        if not brain_id:
            brain_id = importer._extract_brain_from_path(csv_path)
        if not brain_id:
            print("[FAIL] Could not determine the brain ID from %s. Use --brain to specify."
                  % csv_path.name)
            return 1

        # The region counts and the eLife groups (MouseBrain's aggregate,
        # elife_counts.csv, normally sits beside the per-brain CSV in
        # 2_Data_Summary) in one transaction; changed counts replace the
        # stored ones (see BrainGlobeImporter.sync_brain_counts).
        elife_csv = (summary_dir or csv_path.parent) / 'elife_counts.csv'
        result = importer.sync_brain_counts(
            csv_path, brain_id=brain_id, elife_summary_csv=elife_csv,
            dry_run=dry_run, force=args.update,
            region_summary_csv=(summary_dir or csv_path.parent) / 'region_counts.csv')
        print("  " + _brain_sync_line(brain_id, result, prefix))
        _print_brain_warnings(brain_id, result)
        if not result['success']:
            print(f"[FAIL] brain {brain_id} NOT imported -- see the lines above")
            return 1
        if result['elife_errors']:
            print(f"[FAIL] eLife group counts NOT imported for brain {brain_id} "
                  f"-- see the lines above")
            return 1
        return 0

    if args.all:
        # Import everything from summary directory
        if not summary_dir.exists():
            print(f"[FAIL] Summary directory not found: {summary_dir}")
            return 1

        print(f"{prefix}Importing all brain data from: {summary_dir}")
        print("=" * 60)

        # Everything that did not land, whatever the reason, is collected here
        # and named in ONE line at the very end (see the docstring).
        not_imported = []

        # Step 1: Import calibration runs
        cal_csv = summary_dir / 'calibration_runs.csv'
        if cal_csv.exists():
            print(f"\n--- Calibration Runs ---")
            result = importer.import_calibration_runs(cal_csv, dry_run=dry_run)
            _print_import_result("Calibration runs", result)
            if not result['success']:
                not_imported.append("calibration runs (%s)" % cal_csv.name)

        # Step 2: Import per-brain CSVs (long format)
        brain_csvs = sorted([
            f for f in summary_dir.glob('*_counts.csv')
            if f.name not in ('region_counts.csv', 'elife_counts.csv',
                              'region_counts_archive.csv', 'elife_counts_archive.csv')
        ])

        if not brain_csvs:
            print("\nNo per-brain CSV files found")
            if not_imported:
                print("[FAIL] NOT imported: %s -- see the lines above" % "; ".join(not_imported))
                return 1
            return 0

        print(f"\n--- Region Counts ({len(brain_csvs)} brains) ---")
        total_regions = 0
        total_elife = 0
        elife_failed = []
        actions = {}
        # MouseBrain's step 6 writes the eLife aggregate itself (one row per
        # brain); it is what the eLife import reads when mousebrain is not
        # importable in this environment.
        elife_csv = summary_dir / 'elife_counts.csv'

        # Which files name which brain. Several files naming one brain (say a
        # bare '<brain>_counts.csv' left beside step 6's
        # '<mouse>_<brain>_counts.csv') cannot both be its counts, and since
        # each import REPLACES the stored counts, importing both would let
        # whichever sorts last win every night, whatever its age. None of
        # them is imported: the stored counts stay, and the [FAIL] line names
        # every file, for a person to say which one is the brain's.
        files_of = {}
        for csv_path in brain_csvs:
            brain_id = importer._extract_brain_from_path(csv_path)
            if brain_id:
                files_of.setdefault(brain_id, []).append(csv_path)
        announced = set()

        for csv_path in brain_csvs:
            brain_id = importer._extract_brain_from_path(csv_path)
            if not brain_id:
                # A file the tool cannot name is data left out, not a quiet
                # skip: it goes into the final [FAIL] line too.
                print(f"  Skipping {csv_path.name}: could not parse brain ID")
                not_imported.append("%s (no brain ID in the file name)" % csv_path.name)
                continue
            if len(files_of[brain_id]) > 1:
                if brain_id not in announced:
                    announced.add(brain_id)
                    names = ", ".join(f.name for f in files_of[brain_id])
                    print(f"  {prefix}{brain_id}: [FAIL] {len(files_of[brain_id])} counts files "
                          f"name this brain ({names}); none of them is imported and the "
                          f"counts the database holds for it are kept. Move aside every "
                          f"file but the brain's current counts, then run the import again")
                    not_imported.append("%s (%d counts files name it: %s)"
                                        % (brain_id, len(files_of[brain_id]), names))
                continue

            # The brain's counts follow its file: new ones are added, changed
            # ones REPLACE what the database holds (a recount), unchanged ones
            # are left alone -- region counts and eLife groups together, in
            # one transaction (see BrainGlobeImporter.sync_brain_counts).
            result = importer.sync_brain_counts(
                csv_path, brain_id=brain_id, elife_summary_csv=elife_csv,
                dry_run=dry_run, force=args.update,
                region_summary_csv=summary_dir / 'region_counts.csv')
            total_regions += result.get('imported', {}).get('region_counts', 0)
            total_elife += result.get('imported', {}).get('elife_region_counts', 0)
            for action in (result.get('region_action'), result.get('elife_action')):
                if action:
                    actions[action] = actions.get(action, 0) + 1
            print("  " + _brain_sync_line(brain_id, result, prefix))
            _print_brain_warnings(brain_id, result)
            if not result['success']:
                not_imported.append(brain_id)
            elif result['elife_errors']:
                elife_failed.append(brain_id)

        # Brains whose final counts are in the database but whose counts file
        # is not in this folder (renamed in MouseBrain, or withdrawn): REPORTED,
        # never removed, and the exit code is not changed -- a listing that
        # missed a file must never cost counts (see
        # BrainGlobeImporter.final_brains_without_a_counts_file). Checked only
        # here, where the folder listed at least one counts file: an empty
        # listing (returned above) may be a broken one. Saved for the Where Is
        # My Data tab, which is where a person sees it; a dry run prints it
        # and saves nothing.
        from .importers import (BRAINS_WITHOUT_FILE_SHOWN, brains_without_file_path)
        from .state_files import _write_json_atomically
        without_file = importer.final_brains_without_a_counts_file(files_of)
        if without_file:
            shown = without_file[:BRAINS_WITHOUT_FILE_SHOWN]
            print("  [!] %d brain(s) have final counts in the database but no counts file "
                  "in %s -- nothing was taken out; a person should look (%s%s)"
                  % (len(without_file), summary_dir, ", ".join(shown),
                     ", ..." if len(without_file) > len(shown) else ""))
        if not dry_run:
            try:
                _write_json_atomically(brains_without_file_path(), {
                    "checked_at": datetime.now().isoformat(timespec="seconds"),
                    "summary_dir": str(summary_dir),
                    "count": len(without_file),
                    "brains": without_file})
            except Exception as e:
                print("  [!] could not save the list of brains without a counts file: %s" % e)

        # Summary
        print(f"\n{'=' * 60}")
        print(f"{prefix}Import Complete:")
        print(f"  Region count rows written: {total_regions}")
        print(f"  eLife group count rows written: {total_elife}")
        if actions:
            print("  Count sets (region and eLife, per brain): " + ", ".join(
                "%d %s" % (n, a) for a, n in sorted(actions.items())))
        if elife_failed:
            print(f"  [FAIL] eLife group counts NOT imported for {len(elife_failed)} brain(s): "
                  f"{', '.join(elife_failed)} -- see the lines above")

        # Show table stats
        if not dry_run:
            with db.session() as session:
                print(f"\nDatabase table counts:")
                print(f"  brain_samples: {session.query(BrainSample).count()}")
                print(f"  region_counts: {session.query(RegionCount).count()}")
                print(f"  elife_region_counts: {session.query(ElifeRegionCount).count()}")
                from .schema import CalibrationRun
                print(f"  calibration_runs: {session.query(CalibrationRun).count()}")
        not_imported += ["eLife group counts of %s" % b for b in elife_failed]
        if not_imported:
            # The LAST line, starting with [FAIL] (see the docstring).
            print("[FAIL] %d NOT imported: %s -- see the lines above"
                  % (len(not_imported), "; ".join(not_imported)))
            return 1
        return 0

    # No action specified
    print("[FAIL] Specify --all, --csv, or --calibration. Use --help for details.")
    return 1


# At most this many warning lines are printed per brain (the rest are counted):
# one atlas update can make hundreds of acronyms unknown at once.
BRAIN_WARNINGS_SHOWN = 10


def _print_brain_warnings(brain_id, result):
    """Print a brain's warnings under its line, as '[!]' lines.

    WHY: a warning here is data left out or stored on trust -- an unknown
    acronym on an unchanged brain is a region not among its stored counts
    (on a brain whose counts would change it is an error, and the file is
    refused: BrainGlobeImporter.sync_brain_counts), and a group name
    elife_counts.csv carries that mousedb does not know is stored as written.
    Nothing fails silently, so they are shown, not just collected."""
    warnings = result.get('warnings') or []
    for warn in warnings[:BRAIN_WARNINGS_SHOWN]:
        print(f"    [!] {brain_id}: {warn}")
    if len(warnings) > BRAIN_WARNINGS_SHOWN:
        print(f"    [!] {brain_id}: ... and {len(warnings) - BRAIN_WARNINGS_SHOWN} more warning(s)")


def _brain_sync_line(brain_id, result, prefix=""):
    """One line saying what a brain's counts import did: the region counts and
    the eLife groups, each new / replaced / unchanged, or why not."""
    if not result['success']:
        return "%s%s: [FAIL] %s" % (prefix, brain_id, "; ".join(result['errors']))
    got = result.get('imported', {})
    words = {'new': 'added',
             'replaced': ('REPLACED (--update)' if result.get('forced')
                          else 'REPLACED (the file changed)'),
             'unchanged': 'unchanged'}
    region = "region counts %s" % words[result['region_action']]
    if result['region_action'] != 'unchanged':
        region += " (%d rows)" % got.get('region_counts', 0)
    action = result.get('elife_action')
    if action in words:
        elife = "eLife groups %s" % words[action]
        if action != 'unchanged':
            elife += " (%d rows)" % got.get('elife_region_counts', 0)
        return "%s%s: %s, %s [OK]" % (prefix, brain_id, region, elife)
    return "%s%s: %s [OK]; [FAIL] eLife groups NOT imported: %s" % (
        prefix, brain_id, region, "; ".join(result['elife_errors']))


def _print_import_result(label, result):
    """Print formatted import result."""
    status = "[OK]" if result['success'] else "[FAIL]"
    print(f"  {label}: {status}")
    for key, val in result.get('imported', {}).items():
        if val > 0:
            print(f"    {key}: {val}")
    for err in result.get('errors', []):
        print(f"    Error: {err}")
    for warn in result.get('warnings', [])[:5]:
        print(f"    Warning: {warn}")
    remaining = len(result.get('warnings', [])) - 5
    if remaining > 0:
        print(f"    ... and {remaining} more warnings")


def cmd_import_reaches(args):
    """Pull MouseReach features files into reach_data (see mousedb.import_reaches)."""
    from .import_reaches import main as _main
    argv = []
    if args.all: argv.append("--all")
    if args.dry_run: argv.append("--dry-run")
    if args.include_processing: argv.append("--include-processing")
    if args.force: argv.append("--force")
    if args.limit: argv += ["--limit", str(args.limit)]
    if getattr(args, "pellets_only", False): argv.append("--pellets-only")
    if getattr(args, "verbose", False): argv.append("--verbose")
    raise SystemExit(_main(argv))


def cmd_update(args):
    """Bring the database current: every pull, in order, under one lock (see mousedb.update)."""
    from .update import run_update, format_summary
    res = run_update(triggered_by="cli", skip=tuple(args.skip or ()))
    print()
    print(format_summary(res))
    raise SystemExit(0 if res.ok else 1)


def cmd_import_analyses(args):
    """Mirror MouseBrain's analysis registry into the mousedb folders (see mousedb.import_analyses)."""
    from .import_analyses import main as _main
    argv = []
    if args.all: argv.append("--all")
    if args.dry_run: argv.append("--dry-run")
    if args.limit: argv += ["--limit", str(args.limit)]
    for a in (args.confirm_withdrawn or ()):
        argv += ["--confirm-withdrawn", a]
    if args.set_aside_ledger: argv.append("--set-aside-ledger")
    raise SystemExit(_main(argv))


def cmd_config(args):
    """mousedb config: the machine-specific locations (see mousedb.config)."""
    from . import config as cfg
    machine = getattr(args, "machine", False)
    try:
        if args.set:
            key, value = args.set
            path = cfg.set_value(key, value, machine=machine)
            print("[OK] %s = %s  (saved to %s)" % (key, value, path))
        if args.unset:
            path = cfg.set_value(args.unset, None, machine=machine)
            print("[OK] %s removed  (saved to %s)" % (args.unset, path))
    except PermissionError as e:
        # The machine file's folder may be writable only by an administrator.
        print("[FAIL] could not write %s: %s\n"
              "  Run this from an administrator PowerShell, or ask whoever looks "
              "after this computer." % (cfg.machine_config_path(), e))
        raise SystemExit(1)
    if args.show or not (args.set or args.unset):
        print(cfg.describe())


def cmd_study_facts(args):
    """mousedb study-facts: study-wide ODC facts per project (see mousedb.study_facts)."""
    from . import study_facts as sf
    if args.set:
        project, field, value = args.set
        path = sf.set_fact(project, field, value)
        print("[OK] %s %s = %s  (saved to %s)" % (project, field, value, path))
    if args.unset:
        project, field = args.unset
        path = sf.set_fact(project, field, None)
        print("[OK] %s %s removed  (saved to %s)" % (project, field, path))
    if args.show or not (args.set or args.unset):
        print(sf.describe(args.project))


def cmd_sheet_projects(args):
    """mousedb sheet-projects: what each project's tracking sheets are called
    (see mousedb.sheet_projects). Exits 1 on a refused setting."""
    from .sheet_sync import _ascii
    from . import sheet_projects as sp
    if args.set:
        project, name = args.set
        try:
            path = sp.set_project(project, name, template=args.template)
        except ValueError as e:
            print(_ascii("[FAIL] %s -- nothing was changed" % e))
            raise SystemExit(1)
        print(_ascii("[OK] %s sheets are named %s  (saved to %s)" % (project.upper(), name, path)))
    try:
        print(_ascii("Lab settings file: %s" % sp.config_path()))
        print(_ascii("Sheet names by project: %s" % sp.describe()))
        for p in sp.definitions().values():
            if p.template:
                print(_ascii("  %s new sheets are made from %s%s" % (
                    p.project, p.template, "" if p.template.is_file() else "  [!] FILE NOT FOUND")))
    except ValueError as e:
        print(_ascii("[FAIL] %s" % e))
        raise SystemExit(1)


def cmd_sheet_template(args):
    """mousedb sheet-template make PROJECT REFERENCE --cohort ID: make a
    project's template from one of its cohort workbooks (see
    mousedb.sheet_templates). Prints the report. Exits 1 if refused."""
    from .sheet_sync import _ascii
    from . import sheet_templates as st
    keep = {}
    for item in args.keep or []:
        tab, _, header = item.partition(":")
        if not tab or not header:
            print(_ascii("[FAIL] --keep takes TAB:HEADER, for example \"4_Surgery:Anesthetic\" "
                         "(got %r) -- nothing was made" % item))
            raise SystemExit(1)
        keep.setdefault(tab, []).append(header)
    try:
        out, rep = st.make_project_template(args.project, args.reference, args.cohort, keep)
    except (ValueError, OSError) as e:
        print(_ascii("[FAIL] %s -- nothing was made" % e))
        raise SystemExit(1)
    print(_ascii(rep.text()))
    print(_ascii("[OK] template written: %s" % out))
    print(_ascii("     report beside it; open the template in Excel to check it. New %s sheets "
                 "are made from it from now on." % args.project.upper()))


def cmd_new_sheet(args):
    """mousedb new-sheet COHORT --animals LIST: a new cohort's tracking
    workbook, made from its project's template, in the sheets folder. A refusal
    prints a "REFUSED:" line on stderr and exits with make_sheets.REFUSED_EXIT
    (the Tracking Sheets tab tells refused from failed by that)."""
    import sys as _sys
    from .sheet_sync import _ascii
    from . import sheet_templates as st
    from .cohort_tools.make_sheets import NewSheetRefused, REFUSED_EXIT
    folder = args.output_dir
    if not folder:
        from .cohort_sheets import cohort_sheets_dir_state, describe_dir_state
        folder, reason, raw = cohort_sheets_dir_state()
    if not folder:
        # Worded from WHY there is none: a folder that is set but whose drive
        # is not connected is not "not set" (cohort_sheets_dir_state).
        print(_ascii("REFUSED: %s, and no --output-dir was given."
                     % describe_dir_state(reason, raw)), file=_sys.stderr)
        raise SystemExit(REFUSED_EXIT)
    try:
        target, problems = st.build_sheet(args.cohort, args.animals, folder)
    except NewSheetRefused as e:
        print(_ascii("REFUSED: %s" % e), file=_sys.stderr)
        print("Nothing was written.", file=_sys.stderr)
        raise SystemExit(REFUSED_EXIT)
    print(_ascii("[OK] created %s" % target))
    for line in problems:
        print(_ascii("  [!] %s" % line))


def cmd_grants(args):
    """mousedb grants: which projects each grant holds (mousedb.grants). A
    grant's projects sit inside its folder in the exports. Exits 1 on a refused
    setting."""
    from .sheet_sync import _ascii
    from . import grants as g
    if args.set:
        grant, projects = args.set[0], args.set[1:]
        try:
            path = g.set_grant(grant, projects)
        except ValueError as e:
            print(_ascii("[FAIL] %s -- nothing was changed" % e))
            raise SystemExit(1)
        print(_ascii("[OK] grant %s: %s  (saved to %s)" % (
            grant, ", ".join(p.upper() for p in projects) or "removed", path)))
    try:
        known = g.grants()
    except ValueError as e:
        print(_ascii("[FAIL] %s" % e))
        raise SystemExit(1)
    if not known:
        print("No grants set: every project's exports are in their own top-level folder. "
              "Set one with: " + g.SET_COMMAND)
    for grant, projects in known.items():
        print(_ascii("%s: %s" % (grant, ", ".join(projects))))



def cmd_export_example(args):
    """mousedb export-example (see mousedb.exporters.example_export).

    The loop this serves: look at the file, say what is wrong, change it, look
    again. So it prints what it wrote, how long each part took, and -- unless
    asked not to -- a few random rows, because the next thing anyone does after
    building it is look at some rows.
    """
    from .exporters import example_export as ex
    from .exporters.current import (EXIT_LOCK_FOLDER, EXIT_LOCK_TIMEOUT,
                                    lock_folder_message, lock_timeout_message)
    from .task_mutex import LockFolderNotWritable, LockWaitTimeout

    # Inside the live exports folder the writing waits for a running refresh
    # (example_export.build says why); a wait that runs out writes nothing.
    try:
        result = ex.build(cohort=args.cohort, target_rows=args.rows,
                          out_dir=args.out_dir, use_cache=not args.no_cache)
    except LockWaitTimeout as e:
        print(lock_timeout_message(e), flush=True)
        return EXIT_LOCK_TIMEOUT
    except LockFolderNotWritable as e:
        print(lock_folder_message(e), flush=True)
        return EXIT_LOCK_FOLDER
    if not result["files"]:
        print("%s: %s" % (result["cohort"], result.get("reason", "nothing written")))
        return 1
    print("EXAMPLE %s -- %d sessions sampled" % (result["cohort"],
                                                 result["sessions_sampled"]))
    for entry in result["files"]:
        if "left_alone" in entry:
            print("  [!] %-44s %s -- close it and run this again"
                  % (entry["file"], entry["left_alone"]))
        else:
            print("  %-44s %6d rows %4d cols"
                  % (entry["file"], entry["rows"], entry["columns"]))
    s = result["seconds"]
    print("")
    print("load %.1fs  build %.1fs  write %.1fs  TOTAL %.1fs"
          % (s["load"], s["build"], s["write"], s["total"]))
    print(result["out_dir"])
    if args.sample:
        print()
        print(ex.sample(cohort=result["cohort"], rows=args.sample,
                        out_dir=args.out_dir))
    return 0


def cmd_export_odc_reaches(args):
    """mousedb export-odc-reaches (see mousedb.exporters.odc_reaches)."""
    from .exporters.odc_reaches import main as _main
    argv = []
    for c in args.cohort or []:
        argv += ['--cohort', c]
    if args.out_dir:
        argv += ['--out-dir', args.out_dir]
    raise SystemExit(_main(argv))


def cmd_export_incremental_check(args):
    """mousedb export-incremental-check (see mousedb.exporters.incremental)."""
    from .exporters.incremental import main as _main
    argv = ['--snapshot-dir', args.snapshot_dir, '--work', args.work]
    if args.previous:
        argv += ['--previous', args.previous]
    if args.base_snapshot:
        argv += ['--base-snapshot', args.base_snapshot]
    raise SystemExit(_main(argv))


def cmd_export_subset(args):
    """mousedb export-subset (see mousedb.exporters.subsets)."""
    from .exporters.subsets import run_args
    raise SystemExit(run_args(args))


from .config import ConfigError


def main():
    """Main entry point for CLI."""
    parser = argparse.ArgumentParser(
        prog='mousedb',
        description='MouseDB - Mouse Colony and Experiment Data Management'
    )
    subparsers = parser.add_subparsers(dest='command', help='Available commands')

    # mousedb-status
    status_parser = subparsers.add_parser('status', help='Show database status')
    status_parser.set_defaults(func=cmd_status)

    # mousedb config -- where things are on THIS machine (the only place lab paths live)
    config_parser = subparsers.add_parser(
        'config', help='Show or set where this machine keeps the database, snapshot and pipelines')
    config_parser.add_argument('--show', action='store_true', help='Print every key, value and source')
    config_parser.add_argument('--set', nargs=2, metavar=('KEY', 'VALUE'), help='Set one key')
    config_parser.add_argument('--unset', metavar='KEY', help='Remove one key')
    config_parser.add_argument(
        '--machine', action='store_true',
        help='With --set/--unset: change the settings file shared by everyone who '
             'logs in to this computer, instead of your own')
    config_parser.set_defaults(func=cmd_config)

    # mousedb study-facts -- study-wide ODC facts per project (strain, supplier,
    # study leader, injury device): one lab's facts, so kept on the machine
    study_parser = subparsers.add_parser(
        'study-facts',
        help='Show or set study-wide ODC facts (strain, supplier, study leader, injury device) per project')
    study_parser.add_argument('--show', action='store_true', help='Print every project and fact')
    study_parser.add_argument('--project', help='With --show: only this project')
    study_parser.add_argument('--set', nargs=3, metavar=('PROJECT', 'FIELD', 'VALUE'),
                              help="Set one fact (PROJECT may be 'default' for every project)")
    study_parser.add_argument('--unset', nargs=2, metavar=('PROJECT', 'FIELD'), help='Remove one fact')
    study_parser.set_defaults(func=cmd_study_facts)

    # mousedb sheet-projects -- each project's tracking-sheet file name, in the
    # lab's settings file on the shared storage (one file for every machine)
    sp_parser = subparsers.add_parser(
        'sheet-projects',
        help="Show or set each project's tracking-sheet file name (e.g. "
             "PROJA -> ProjectA_{NN}_Animal_Tracking.xlsx)")
    sp_parser.add_argument('--show', action='store_true', help='Print every project (the default)')
    sp_parser.add_argument('--set', nargs=2, metavar=('PROJECT', 'SHEET_NAME'),
                           help="Set a project's sheet name; {NN} marks the cohort number")
    sp_parser.add_argument('--template', default=None,
                           help="With --set: the blank workbook new cohorts' sheets are made from, "
                                "relative to the settings file's folder ('' removes it)")
    sp_parser.set_defaults(func=cmd_sheet_projects)

    # mousedb sheet-template make -- a project's template (what its new
    # cohort sheets look like), made from one of its cohort workbooks
    st_parser = subparsers.add_parser(
        'sheet-template',
        help="Make a project's template for new cohort sheets from one of its cohort workbooks")
    st_sub = st_parser.add_subparsers(dest='action')
    st_make = st_sub.add_parser('make', help="Make (or remake) the template; the old one is kept")
    st_make.add_argument('project', help="Project code, e.g. PROJA")
    st_make.add_argument('reference', help="A cohort workbook of that project (only read)")
    st_make.add_argument('--cohort', required=True,
                         help="The cohort that workbook belongs to, e.g. PROJA_05")
    st_make.add_argument('--keep', action='append', metavar='TAB:HEADER',
                         help="Keep a column that is the same for every animal (repeatable)")
    st_make.set_defaults(func=cmd_sheet_template)

    # mousedb new-sheet -- a new cohort's workbook from its project's template
    ns_parser = subparsers.add_parser(
        'new-sheet', help="Make a new cohort's tracking workbook from its project's template")
    ns_parser.add_argument('cohort', help="The new cohort, e.g. PROJA_07")
    ns_parser.add_argument('--animals', required=True,
                           help="Subject numbers: 01-16, or 3,4,16,17,19")
    ns_parser.add_argument('--output-dir', default=None,
                           help="Folder to write into (default: the sheets folder)")
    ns_parser.set_defaults(func=cmd_new_sheet)

    # mousedb grants -- which projects each grant holds (the exports put a
    # grant's projects inside its folder)
    gr_parser = subparsers.add_parser(
        'grants', help="Show or set which projects each grant holds")
    gr_parser.add_argument('--show', action='store_true', help='Print every grant (the default)')
    gr_parser.add_argument('--set', nargs='+', metavar='NAME',
                           help="GRANT followed by its project codes; GRANT alone removes it")
    gr_parser.set_defaults(func=cmd_grants)

    # mousedb export-example -- one cohort, fast, for looking at while changing it
    ex_p = subparsers.add_parser(
        'export-example',
        help='Build ONE cohort of the analysis documents into exports/Behavior/All_Cohorts/Example, '
             'from a sample of its sessions, in a few seconds -- for checking the format '
             'while changing it. Same code as the full export.')
    ex_p.add_argument('--cohort', default='CNT_01', help='Cohort id (default CNT_01)')
    ex_p.add_argument('--rows', type=int, default=5000,
                      help='About how many reach rows to include (default 5000). Whole '
                           'sessions are taken evenly through the cohort, so every phase '
                           'of the experiment is represented.')
    ex_p.add_argument('--sample', type=int, default=3, metavar='N',
                      help='Also print N random rows, one column per line (default 3; '
                           '0 for none)')
    ex_p.add_argument('--out-dir', help='Folder to write into (default: the Example folder '
                                       'inside the current exports folder)')
    ex_p.add_argument('--no-cache', action='store_true',
                      help="Re-read the cohort's rows from the snapshot instead of the "
                           "local cache. The cache is keyed to the snapshot's own "
                           "timestamp, so this is rarely needed.")
    ex_p.set_defaults(func=cmd_export_example)

    # mousedb export-odc-reaches -- per-reach ODC files (animal + session on every row)
    odc_r = subparsers.add_parser(
        'export-odc-reaches',
        help='Write ODC_reaches_<cohort>.csv (one row per reach, animal and session details '
             'repeated) plus a data dictionary, from the snapshot')
    odc_r.add_argument('--cohort', action='append', help='Cohort id (repeatable; default all)')
    odc_r.add_argument('--out-dir', help='Folder to write into (default: the current exports folder)')
    odc_r.set_defaults(func=cmd_export_odc_reaches)

    # mousedb export-incremental-check -- prove the nightly incremental export
    # writes exactly what a full rebuild would (exporters.incremental)
    eic = subparsers.add_parser(
        'export-incremental-check',
        help='Build the current exports incrementally and from nothing, from one snapshot '
             'COPY, in a scratch folder, and compare them byte for byte (and time both)')
    eic.add_argument('--snapshot-dir', required=True,
                     help='A COPY of the snapshot to export (never the live one)')
    eic.add_argument('--work', required=True, help='An empty scratch folder for the two builds')
    eic.add_argument('--previous', help="A copy of the previous night's current exports")
    eic.add_argument('--base-snapshot',
                     help='Instead of --previous: an earlier snapshot copy to build it from')
    eic.set_defaults(func=cmd_export_incremental_check)

    # mousedb export-subset -- a saved, filtered copy of the current exports
    xs = subparsers.add_parser(
        'export-subset',
        help='Make a limited export: a filtered copy of the current exports (some cohorts, '
             'sessions, tray types, columns), saved by name in the lab settings')
    from .exporters.subsets import build_parser as _subset_parser
    _subset_parser(xs)
    xs.set_defaults(func=cmd_export_subset)

    # mousedb import-reaches -- pull MouseReach's per-video results into reach_data
    ir = subparsers.add_parser('import-reaches',
                               help="Import MouseReach features files (new or changed) into reach_data")
    ir.add_argument('--all', action='store_true', help='Ignore the ledger; re-import every file')
    ir.add_argument('--dry-run', action='store_true', help='Count only; write nothing')
    ir.add_argument('--include-processing', action='store_true', help='Also scan the Processing folder')
    ir.add_argument('--force', action='store_true', help='Write even if a MouseReach watcher is running')
    ir.add_argument('--limit', type=int, help='At most this many files')
    ir.add_argument('--pellets-only', action='store_true',
                    help='Only (re)fill the per-pellet table from every features file '
                         '(a filed video whose newer run waits in review is skipped)')
    ir.add_argument('--verbose', action='store_true',
                    help='Also list each filed video skipped because a newer run is in review')
    ir.set_defaults(func=cmd_import_reaches)

    # mousedb update -- the "Update the database" button as a command: sheets,
    # reaches, analyses, brains, then the snapshot, in order, under one lock.
    up = subparsers.add_parser('update',
                               help="Bring the database current: run every pull in order (sheets, "
                                    "reaches, analyses, brains, snapshot) under one lock and report")
    up.add_argument('--skip', action='append', choices=['sheets', 'reaches', 'analyses', 'brains', 'snapshot'],
                    help='Leave this step out (repeatable)')
    up.set_defaults(func=cmd_update)

    # mousedb import-analyses -- mirror MouseBrain's analysis registry (files only, no database)
    ia = subparsers.add_parser('import-analyses',
                               help="Mirror MouseBrain's analysis registry (exports, figures, logs, "
                                    "provenance) into the mousedb folders")
    ia.add_argument('--all', action='store_true', help='Ignore the ledger; re-check every file')
    ia.add_argument('--dry-run', action='store_true', help='Count only; write nothing')
    ia.add_argument('--limit', type=int, help='Copy at most this many files')
    ia.add_argument('--confirm-withdrawn', action='append', metavar='ANALYSIS',
                    help='Confirm MouseBrain withdrew this analysis (or files of it): archive '
                         'every mirrored file of it MouseBrain no longer has; for a folder '
                         'left without registry.json, all of it, even files still at the '
                         'source (repeatable). A name nothing identifies as an analysis '
                         '(not in the ledger, no registry.json copy in the mirror, no '
                         'source folder the mirror holds copies from) is refused and '
                         'nothing is moved')
    ia.add_argument('--set-aside-ledger', action='store_true',
                    help='Keep an unusable ledger aside and start a new one')
    ia.set_defaults(func=cmd_import_analyses)

    # mousedb-init
    init_parser = subparsers.add_parser('init', help='Initialize database')
    init_parser.set_defaults(func=cmd_init)

    # mousedb-new-cohort
    new_cohort_parser = subparsers.add_parser('new-cohort', help='Create new cohort')
    new_cohort_parser.add_argument('cohort', help='Cohort ID (e.g., CNT_05)')
    new_cohort_parser.add_argument('--start-date', required=True, help='Start date (YYYY-MM-DD)')
    new_cohort_parser.add_argument('--mice', type=int, default=16, help='Number of mice (default: 16)')
    new_cohort_parser.set_defaults(func=cmd_new_cohort)

    # mousedb-import
    import_parser = subparsers.add_parser(
        'import', help='Import tracking sheets (same import, ledger and exit code as mousedb-sheets import)')
    import_parser.add_argument(
        '--file', help="One cohort's workbook; replaces that cohort's animal records. "
                       "Refused if it sits in a snapshot/archive folder or is not "
                       "named as a sheet (a copy, a lock file, a tool's export)")
    import_parser.add_argument('--all', action='store_true',
                               help="Import every cohort's chosen sheet (pinned, else newest) from the folder")
    sheets_parser = subparsers.add_parser(
        'cohort-sheets',
        help="Show/set where this machine's cohort tracking sheets are")
    sheets_parser.add_argument('--set', metavar='PATH',
                               help='Record the folder holding the cohort sheets. PATH may '
                                    'also be a folder above it: it is searched below, one '
                                    'folder with sheets is used, several are listed to pick from')
    sheets_parser.add_argument('--set-aspa', metavar='PATH', dest='set_aspa',
                               help='Record the folder holding the ASPA animal sheets')
    sheets_parser.add_argument('--discover', action='store_true',
                               help='Look for the sheets on this machine and report; '
                                    'records nothing unless --save is given')
    sheets_parser.add_argument('--root', metavar='PATH',
                               help='With --discover: look only below this folder')
    sheets_parser.add_argument('--save', action='store_true',
                               help='With --discover: record the folder found, when exactly '
                                    'one folder holds sheets')
    sheets_parser.add_argument('--machine', action='store_true',
                               help='With --set or --discover --save: record it for every '
                                    'login on this computer, not only yours (may need an '
                                    'administrator PowerShell)')
    sheets_parser.add_argument('--cohort', help='Also show one cohort\'s sheet')
    sheets_parser.set_defaults(func=cmd_cohort_sheets)

    import_parser.add_argument('--directory', default=None,
                               help='Directory containing Excel files')
    import_parser.add_argument('--dry-run', action='store_true', help='Validate without importing')
    import_parser.set_defaults(func=cmd_import)

    # mousedb-export
    export_parser = subparsers.add_parser('export', help='Export data')
    export_parser.add_argument('--cohort', help='Cohort to export')
    export_parser.add_argument('--unified', action='store_true', help='Export unified reaches parquet')
    export_parser.add_argument('--odc', action='store_true', help='Export in ODC format (calculated stats)')
    export_parser.add_argument('--all-formats', action='store_true', help='Export all formats')
    export_parser.add_argument(
        '--output', '-o',
        help="Output path (file or directory). Refused inside a sheets folder or under a "
             "tracking sheet's name (a project's sheet name, 'mousedb sheet-projects'): an export must "
             "never replace a sheet")
    export_parser.set_defaults(func=cmd_export)

    # mousedb-entry
    entry_parser = subparsers.add_parser('entry', help='Launch data entry GUI')
    entry_parser.set_defaults(func=cmd_entry)

    # mousedb-browse
    browse_parser = subparsers.add_parser('browse', help='Browse database tables')
    browse_parser.add_argument('table', nargs='?', help='Table name to browse')
    browse_parser.add_argument('--list', '-l', action='store_true', help='List all tables')
    browse_parser.add_argument('--limit', '-n', type=int, default=20, help='Number of rows to show (default: 20)')
    browse_parser.add_argument('--filter', '-f', help='Filter by column=value (e.g., cohort_id=CNT_01)')
    browse_parser.set_defaults(func=cmd_browse)

    # mousedb-check
    check_parser = subparsers.add_parser('check', help='Run data completeness diagnostics')
    check_parser.add_argument('--cohort', '-c', help='Check specific cohort (e.g., CNT_04)')
    check_parser.add_argument('--verbose', '-v', action='store_true', help='Show INFO-level findings too')
    check_parser.add_argument('--json', '-j', action='store_true', help='Output as JSON')
    check_parser.set_defaults(func=cmd_check)

    # mousedb-dump
    dump_parser = subparsers.add_parser('dump', help='Dump database tables to CSV files')
    dump_parser.add_argument('table', nargs='?', help='Specific table to dump (default: all tables)')
    dump_parser.add_argument('--output', '-o', help='Output directory (default: <mousedb_root>/database_dump)')
    dump_parser.set_defaults(func=cmd_dump)

    # mousedb-video-status
    video_parser = subparsers.add_parser('video-status',
        help='Show video pipeline processing status')
    video_parser.add_argument('--by-animal', '-a', action='store_true',
        help='Show per-animal breakdown')
    video_parser.add_argument('--cohort', help='Filter to specific cohort (e.g., CNT_01)')
    video_parser.add_argument('--show-errors', '-e', action='store_true',
        help='Show failed/quarantined video details')
    video_parser.add_argument('--json', '-j', action='store_true',
        help='Output as JSON')
    video_parser.set_defaults(func=cmd_video_status)

    # mousedb-archive-status
    archive_parser = subparsers.add_parser('archive-status',
        help='Show archive processing and version compliance status')
    archive_parser.add_argument('--cohort', '-c',
        help='Filter to specific cohort (e.g., ENCR_01)')
    archive_parser.add_argument('--verbose', '-v', action='store_true',
        help='Show per-animal breakdown')
    archive_parser.add_argument('--json', '-j', action='store_true',
        help='Output as JSON')
    archive_parser.set_defaults(func=cmd_archive_status)

    # mousedb backfill-phases
    backfill_parser = subparsers.add_parser('backfill-phases',
        help='Derive test_phase and phase_group from cohort testing structure')
    backfill_parser.add_argument('--dry-run', action='store_true',
        help='Report what would change without modifying the database')
    backfill_parser.set_defaults(func=cmd_backfill_phases)

    # mousedb hand-scores
    hs_parser = subparsers.add_parser('hand-scores',
        help='Write every hand pellet score to exports/Behavior/Hand_Scores/ for the reaching '
             'pipeline (also done after every sheet import)')
    hs_parser.set_defaults(func=cmd_hand_scores)

    # mousedb missing-videos. Its options are the module's own (build_parser),
    # added to this subcommand. WHY not pass the rest on as a block
    # (argparse.REMAINDER): argparse refuses a block that starts with an
    # option, so every option failed "unrecognized arguments" -- including the
    # --acknowledge line the FIX THESE file tells people to run.
    from .missing_videos import DESCRIPTION as _mv_desc, build_parser as _mv_parser
    mv_parser = subparsers.add_parser('missing-videos', description=_mv_desc,
        help='Hand-scored sessions with no video anywhere in the reaching pipeline '
             '(--help for its options: --write, --acknowledge, --grace-days, --cohort)')
    _mv_parser(mv_parser)
    mv_parser.set_defaults(func=cmd_missing_videos)

    # mousedb sheet-progress
    from .session_states import DESCRIPTION as _sp_desc, build_parser as _sp_parser
    sp_parser = subparsers.add_parser('sheet-progress', description=_sp_desc,
        help='How far along the videos are, counted against the tracking sheets: filed, '
             'in processing, held for review, recording failed, not on the server yet '
             '(read only; --help for --list, --json, --cohort)')
    _sp_parser(sp_parser)   # the module's own options (same reason as missing-videos)
    sp_parser.set_defaults(func=cmd_sheet_progress)

    # mousedb recording-issues
    ri_parser = subparsers.add_parser('recording-issues',
        help='Sessions whose recording FAILED (set aside by the reaching pipeline); '
             '--import brings the database record up to date')
    ri_parser.add_argument('--import', dest='do_import', action='store_true',
                           help='Write the database record (session_recording_status) '
                                'from the last pipeline view')
    ri_parser.set_defaults(func=cmd_recording_issues)

    # mousedb import-brains
    brain_parser = subparsers.add_parser('import-brains',
        help='Import BrainGlobe brain data (region counts, calibration runs, eLife groups)')
    brain_parser.add_argument('--csv', help='Single per-brain counts CSV file')
    brain_parser.add_argument('--brain', '-b', help='Brain ID (if not in filename)')
    brain_parser.add_argument('--calibration', help='Path to calibration_runs.csv')
    brain_parser.add_argument('--all', '-a', action='store_true',
        help="Import everything in MouseBrain's 2_Data_Summary folder (calibration runs, "
             "per-brain region counts, eLife group counts)")
    brain_parser.add_argument('--summary-dir',
        help="Path to MouseBrain's 2_Data_Summary folder. Default: "
             "<mousebrain_pipeline_root>/3D_Cleared/2_Data_Summary, from "
             "`mousedb config --set mousebrain_pipeline_root <path>`")
    brain_parser.add_argument('--update', action='store_true',
        help="Replace each brain's stored counts even when its file has not changed "
             "(without it, only brains whose counts file changed are replaced)")
    brain_parser.add_argument('--dry-run', action='store_true',
        help='Validate without writing to database')
    brain_parser.set_defaults(func=cmd_import_brains)

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    try:
        rc = args.func(args)
    except ConfigError as e:  # WHY: the message already names the exact fix; a traceback hides it
        print("[FAIL] %s" % e)
        raise SystemExit(1)
    # A command that returns a non-zero number exits with it. WHY: this would otherwise
    # be dropped, so a command's "return 1" (a brain import that waited out the
    # database lock, or refused a brain) still exited 0, and the scheduler and
    # the "Update the database now" button -- both read the exit code --
    # showed success.
    if isinstance(rc, int) and not isinstance(rc, bool) and rc:
        raise SystemExit(rc)


# Entry points for pyproject.toml
def mousedb_status():
    sys.argv = ['mousedb', 'status'] + sys.argv[1:]
    main()

def mousedb_init():
    sys.argv = ['mousedb', 'init'] + sys.argv[1:]
    main()

def mousedb_new_cohort():
    sys.argv = ['mousedb', 'new-cohort'] + sys.argv[1:]
    main()

def mousedb_import():
    sys.argv = ['mousedb', 'import'] + sys.argv[1:]
    main()

def mousedb_import_brains():
    sys.argv = ['mousedb', 'import-brains'] + sys.argv[1:]
    main()

def mousedb_export():
    sys.argv = ['mousedb', 'export'] + sys.argv[1:]
    main()

def mousedb_entry():
    sys.argv = ['mousedb', 'entry'] + sys.argv[1:]
    main()

def mousedb_browse():
    sys.argv = ['mousedb', 'browse'] + sys.argv[1:]
    main()


def mousedb_check():
    sys.argv = ['mousedb', 'check'] + sys.argv[1:]
    main()


def mousedb_dump():
    sys.argv = ['mousedb', 'dump'] + sys.argv[1:]
    main()


def mousedb_video_status():
    sys.argv = ['mousedb', 'video-status'] + sys.argv[1:]
    main()


def mousedb_archive_status():
    sys.argv = ['mousedb', 'archive-status'] + sys.argv[1:]
    main()


if __name__ == '__main__':
    main()
