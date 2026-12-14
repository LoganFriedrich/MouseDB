"""The sheets folder can be set by naming a folder ABOVE the sheets.

THE DEFECT. The setting accepted only the one folder that directly holds the
workbooks. After a reorganisation moved the sheets, the person had to find the
new place themselves and could not simply point at the top of the tree; the
"find it for me" option (``--discover``) saved whatever it found without being
asked, and walked into trash folders, where an old copy looked like the sheets.

THE RULE. ``mousedb cohort-sheets --set``, ``mousedb-sheets set-dir`` and the
Tracking Sheets tab's "Set sheets folder..." accept a parent folder and search
below it with the bounded walk discover uses:

  * the chosen folder itself holds sheets -> it is used, as always;
  * exactly one folder below it does      -> that one is used;
  * several do                            -> nothing is saved; a pick list shows
    each folder's cohort count and newest edit, newest first;
  * a snapshot, archive, backup or TRASH folder is never entered, and never
    the sheets folder;
  * ``--discover`` only reports; ``--save`` records the one folder found; it
    takes ``--root``;
  * ``--machine`` / "Set for whole computer..." record it for every login.

Every folder and workbook here is invented; no lab path is named, and the
settings files are the test's own (see conftest).
"""
import json
import os
import time
from pathlib import Path

import pytest

import mousedb.cohort_sheets as cs
import mousedb.sheet_sync as ss
from mousedb import config


def _sheet(folder: Path, n: int, age_days: float = 0.0) -> Path:
    """A file named as cohort n's tracking sheet, last edited age_days ago."""
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / ("Connectome_%02d_Animal_Tracking.xlsx" % n)
    p.write_bytes(b"x")
    t = time.time() - age_days * 86400
    os.utime(p, (t, t))
    return p


def _recorded(path=None):
    p = Path(path or cs.CONFIG_PATH)
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8")).get("cohort_sheets_dir")


@pytest.fixture(autouse=True)
def _private(tmp_path, monkeypatch):
    monkeypatch.setattr(cs, "CONFIG_PATH", tmp_path / "own" / "config.json")
    monkeypatch.setattr(config, "CONFIG_PATH", tmp_path / "own" / "config.json")
    monkeypatch.setenv(config.MACHINE_CONFIG_ENV, str(tmp_path / "machine" / "config.json"))
    monkeypatch.delenv(cs.ENV_VAR, raising=False)
    monkeypatch.setattr(ss, "LEDGER", tmp_path / "ledger.jsonl")


def _cohort_sheets(monkeypatch, *argv):
    import sys
    from mousedb import cli
    monkeypatch.setattr(sys, "argv", ["mousedb", "cohort-sheets"] + list(argv))
    try:
        cli.main()
    except SystemExit as e:
        return e.code or 0
    return 0


# ---------------------------------------------------------------------------
# the search
# ---------------------------------------------------------------------------

class TestTheSearchBelow:

    def test_the_folder_itself_wins_over_folders_below_it(self, tmp_path):
        _sheet(tmp_path / "top", 1)
        _sheet(tmp_path / "top" / "sub", 2)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "top")
        assert folder == tmp_path / "top" and not choices and why is None

    def test_one_folder_below_is_used(self, tmp_path):
        _sheet(tmp_path / "root" / "a" / "b" / "live", 1)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder == tmp_path / "root" / "a" / "b" / "live"
        assert not choices and why is None

    def test_several_folders_make_a_pick_list_newest_first(self, tmp_path):
        _sheet(tmp_path / "root" / "old", 1, age_days=30)
        _sheet(tmp_path / "root" / "new", 1, age_days=1)
        _sheet(tmp_path / "root" / "new", 2, age_days=2)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder is None and why
        assert [c.path.name for c in choices] == ["new", "old"]
        assert [len(c.cohorts) for c in choices] == [2, 1]
        assert choices[0].newest > choices[1].newest

    def test_nothing_below_says_so_and_keeps_the_old_wording(self, tmp_path):
        (tmp_path / "root" / "empty").mkdir(parents=True)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder is None and not choices
        assert "holds no tracking sheet" in why and "below it" in why

    def test_a_folder_that_is_not_there_is_refused(self, tmp_path):
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "nowhere")
        assert folder is None and "is not a folder" in why

    def test_the_search_is_bounded(self, tmp_path):
        deep = tmp_path / "root"
        for i in range(cs._DISCOVER_MAX_DEPTH + 2):
            deep = deep / ("d%d" % i)
        _sheet(deep, 1)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder is None and not choices

    @pytest.mark.parametrize("name", [
        "histrorical trash", "Trash", "trash_2024", "$RECYCLE.BIN", "Recycle Bin",
        "archive", "_archive", "Backup", "generated"])
    def test_snapshot_archive_backup_and_trash_folders_are_not_searched(self, tmp_path, name):
        _sheet(tmp_path / "root" / name, 1)
        _sheet(tmp_path / "root" / "live", 1)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder == tmp_path / "root" / "live", (folder, choices)

    def test_a_word_only_containing_the_letters_is_still_searched(self, tmp_path):
        _sheet(tmp_path / "root" / "Strashburg", 1)       # "trash" inside a word
        folder, _, _ = ss.resolve_sheets_folder(tmp_path / "root")
        assert folder == tmp_path / "root" / "Strashburg"

    def test_a_folder_chosen_inside_trash_is_refused(self, tmp_path):
        _sheet(tmp_path / "old trash" / "sheets", 1)
        folder, choices, why = ss.resolve_sheets_folder(tmp_path / "old trash" / "sheets")
        assert folder is None and "snapshot or archive folder" in why

    def test_discover_leaves_trash_out_too(self, tmp_path):
        _sheet(tmp_path / "root" / "trash", 1)
        live = _sheet(tmp_path / "root" / "live", 1).parent
        assert cs.discover(extra_roots=[tmp_path / "root"]) == [live]
        assert cs.is_stale_source(tmp_path / "root" / "trash" / "x.xlsx")


# ---------------------------------------------------------------------------
# mousedb-sheets set-dir
# ---------------------------------------------------------------------------

class TestSetDir:

    def test_a_parent_with_one_folder_below_is_recorded_as_that_folder(self, tmp_path, capsys):
        live = _sheet(tmp_path / "root" / "x" / "live", 1).parent
        assert ss.main(["set-dir", str(tmp_path / "root")]) == 0
        assert _recorded() == str(live)
        assert "found the sheets in" in capsys.readouterr().out

    def test_a_parent_with_several_saves_nothing_and_lists_them(self, tmp_path, capsys):
        _sheet(tmp_path / "root" / "a", 1, age_days=9)
        _sheet(tmp_path / "root" / "b", 1, age_days=1)
        _sheet(tmp_path / "root" / "b", 2, age_days=1)
        assert ss.main(["set-dir", str(tmp_path / "root")]) == 1
        out = capsys.readouterr().out
        assert _recorded() is None
        assert "[1]" in out and "[2]" in out
        assert "2 cohorts" in out and "1 cohort," in out and "newest edit" in out
        assert out.index(str(tmp_path / "root" / "b")) < out.index(str(tmp_path / "root" / "a"))
        assert out.isascii()

    def test_for_the_whole_computer(self, tmp_path, capsys):
        live = _sheet(tmp_path / "root" / "live", 1).parent
        assert ss.main(["set-dir", str(tmp_path / "root"), "--machine"]) == 0
        assert _recorded(config.machine_config_path()) == str(live)
        assert _recorded() is None                      # the person's own file is untouched
        assert "every login" in capsys.readouterr().out
        assert cs.cohort_sheets_dir() == live            # and it is what is read

    def test_a_personal_setting_that_hides_the_computer_wide_one_is_said(self, tmp_path, capsys):
        mine = _sheet(tmp_path / "mine", 1).parent
        live = _sheet(tmp_path / "root" / "live", 1).parent
        assert ss.main(["set-dir", str(mine)]) == 0
        capsys.readouterr()
        assert ss.main(["set-dir", str(live), "--machine"]) == 0
        out = capsys.readouterr().out
        assert "your own settings file" in out and str(mine) in out

    def test_an_unwritable_machine_file_is_one_line_and_nothing_is_saved(
            self, tmp_path, capsys, monkeypatch):
        live = _sheet(tmp_path / "root" / "live", 1).parent

        def refuse(*a, **k):
            raise PermissionError("access denied")
        monkeypatch.setattr(config, "update_settings_file", refuse)
        assert ss.main(["set-dir", str(live), "--machine"]) == 1
        out = capsys.readouterr().out
        assert "administrator" in out and "Traceback" not in out
        assert _recorded(config.machine_config_path()) is None


# ---------------------------------------------------------------------------
# mousedb cohort-sheets --set / --discover
# ---------------------------------------------------------------------------

class TestCohortSheetsCommand:

    def test_set_takes_a_parent(self, tmp_path, monkeypatch, capsys):
        live = _sheet(tmp_path / "root" / "deep" / "live", 1).parent
        assert _cohort_sheets(monkeypatch, "--set", str(tmp_path / "root")) == 0
        assert _recorded() == str(live)
        assert "CNT_01" in capsys.readouterr().out

    def test_set_with_several_below_lists_them_and_saves_nothing(
            self, tmp_path, monkeypatch, capsys):
        _sheet(tmp_path / "root" / "a", 1)
        _sheet(tmp_path / "root" / "b", 3)
        assert _cohort_sheets(monkeypatch, "--set", str(tmp_path / "root")) == 1
        out = capsys.readouterr().out
        assert "[1]" in out and "[2]" in out and "nothing was saved" in out
        assert _recorded() is None

    def test_set_machine_writes_the_computer_wide_file(self, tmp_path, monkeypatch, capsys):
        live = _sheet(tmp_path / "root" / "live", 1).parent
        assert _cohort_sheets(monkeypatch, "--set", str(tmp_path / "root"), "--machine") == 0
        assert _recorded(config.machine_config_path()) == str(live)
        assert _recorded() is None
        assert "every login on this computer" in capsys.readouterr().out

    def test_discover_only_reports(self, tmp_path, monkeypatch, capsys):
        live = _sheet(tmp_path / "root" / "live", 1).parent
        assert _cohort_sheets(monkeypatch, "--discover", "--root", str(tmp_path / "root")) == 0
        out = capsys.readouterr().out
        assert str(live) in out and "Nothing was saved" in out
        assert _recorded() is None

    def test_discover_with_save_records_the_one_folder(self, tmp_path, monkeypatch, capsys):
        live = _sheet(tmp_path / "root" / "live", 1).parent
        _sheet(tmp_path / "root" / "trash", 1)                # never counted
        assert _cohort_sheets(monkeypatch, "--discover", "--save",
                              "--root", str(tmp_path / "root")) == 0
        assert _recorded() == str(live)

    def test_discover_with_save_and_several_saves_nothing(self, tmp_path, monkeypatch, capsys):
        _sheet(tmp_path / "root" / "a", 1)
        _sheet(tmp_path / "root" / "b", 1)
        assert _cohort_sheets(monkeypatch, "--discover", "--save",
                              "--root", str(tmp_path / "root")) == 1
        assert _recorded() is None
        assert "nothing was saved" in capsys.readouterr().out

    def test_discover_root_looks_only_below_that_root(self, tmp_path, monkeypatch, capsys):
        _sheet(tmp_path / "elsewhere", 1)
        (tmp_path / "root").mkdir()
        monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
        monkeypatch.setenv("USERPROFILE", str(tmp_path / "elsewhere"))
        assert _cohort_sheets(monkeypatch, "--discover", "--root", str(tmp_path / "root")) == 1
        assert "Found none" in capsys.readouterr().out

    def test_save_and_root_need_discover(self, tmp_path, monkeypatch):
        assert _cohort_sheets(monkeypatch, "--save") == 2
        assert _cohort_sheets(monkeypatch, "--root", str(tmp_path)) == 2


# ---------------------------------------------------------------------------
# the button
# ---------------------------------------------------------------------------

pytest.importorskip("PyQt5")
from tests.test_new_sheet_never_overwrites import (  # noqa: E402  (fixtures)
    qapp, ui, make_tab, _folder_status, _click)


class TestTheButtons:

    def test_a_parent_with_several_asks_which_and_records_the_pick(
            self, tmp_path, make_tab, ui):
        _sheet(tmp_path / "root" / "old", 1, age_days=20)
        keep = _sheet(tmp_path / "root" / "new", 1, age_days=1).parent
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(tmp_path / "root")
        # The fixture answers from `items`: choose the NEWEST folder's line.
        ui.items = [cs.describe_sheet_folder(cs.sheet_folders_below(tmp_path / "root")[0])]
        _click(tab, "Set sheets folder...")
        assert any(str(keep) in o for o in ui.offered)
        assert len(ui.offered) == 2
        assert _recorded() == str(keep)

    def test_cancelling_the_pick_changes_nothing(self, tmp_path, make_tab, ui):
        _sheet(tmp_path / "root" / "a", 1)
        _sheet(tmp_path / "root" / "b", 1)
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(tmp_path / "root")
        _click(tab, "Set sheets folder...")     # no answer queued = cancelled
        assert _recorded() is None

    def test_a_parent_with_one_below_is_used_without_asking(self, tmp_path, make_tab, ui):
        live = _sheet(tmp_path / "root" / "x" / "live", 1).parent
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(tmp_path / "root")
        _click(tab, "Set sheets folder...")
        assert ui.asked == [] and _recorded() == str(live)

    def test_set_for_the_whole_computer(self, tmp_path, make_tab, ui):
        live = _sheet(tmp_path / "root" / "live", 1).parent
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(live)
        _click(tab, "Set for whole computer...")
        assert _recorded(config.machine_config_path()) == str(live)
        assert _recorded() is None

    def test_a_personal_setting_that_would_hide_it_is_said_in_a_box(self, tmp_path, make_tab, ui):
        mine = _sheet(tmp_path / "mine", 1).parent
        live = _sheet(tmp_path / "root" / "live", 1).parent
        cs.set_cohort_sheets_dir(mine)
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(live)
        _click(tab, "Set for whole computer...")
        assert [b[0] for b in ui.boxes] == ["warning"]
        assert str(mine) in ui.boxes[0][2] and "own setting" in ui.boxes[0][1]

    def test_an_unwritable_computer_file_is_said_in_a_box(self, tmp_path, make_tab, ui,
                                                          monkeypatch):
        live = _sheet(tmp_path / "root" / "live", 1).parent

        def refuse(*a, **k):
            raise PermissionError("access denied")
        monkeypatch.setattr(config, "update_settings_file", refuse)
        tab = make_tab(_folder_status(tmp_path))
        ui.folder = str(live)
        _click(tab, "Set for whole computer...")
        assert [b[0] for b in ui.boxes] == ["warning"]
        assert "administrator" in ui.boxes[0][2] or "looks after" in ui.boxes[0][2]
        assert _recorded(config.machine_config_path()) is None
