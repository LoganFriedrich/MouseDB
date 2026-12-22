"""One file Windows will not let go of costs one cohort, not the night.

WHY: the nightly per-reach export builds every changed cohort (hours), then
renames each finished file onto its final name. Windows refuses that rename
while any other program has the final file open. One refusal used to end the
whole export: every cohort after it was not written, the combined files and
the ledger (which cohorts are up to date) were not saved, and the next night
did the same hours again -- and ran into the task's time limit, which ended it
the same way. For two weeks no night finished.

What is checked here:
  * a refused rename is tried again and the night finishes as if nothing had
    happened;
  * a rename refused for good fails THAT cohort: the others are written and
    recorded, the job is incomplete and names the cohort, and the next night
    rebuilds only it;
  * a run ended part way (the time limit) keeps the cohorts it finished: the
    next night does only the rest, and writes again every combined file the
    ended run had left older than its cohort files;
  * in every case the folder ends byte for byte equal to a full rebuild.
"""
import json
import os

import pytest

from mousedb.exporters import current, incremental, placing
from mousedb.exporters import odc_reaches as ox

from tests.test_incremental_export_equals_full_rebuild import (   # noqa: F401  (world: fixture)
    ALL, _identical_to_full, _kept, _new_video, _night, _phase_relabel, _rewritten, world)


@pytest.fixture
def waits(monkeypatch):
    """No test waits two minutes: the pauses between tries are recorded."""
    slept = []
    monkeypatch.setattr(placing, "_sleep", slept.append)
    return slept


def _refuse(monkeypatch, when, times=None):
    """os.replace refuses (PermissionError, as Windows does for a file another
    program has open) every rename whose target ``when`` accepts -- the first
    ``times`` of them, or all."""
    real = os.replace
    seen = {"n": 0}

    def replace(src, dst, *a, **k):
        if when(str(dst)) and (times is None or seen["n"] < times):
            seen["n"] += 1
            raise PermissionError(13, "The process cannot access the file because it is "
                                      "being used by another process", str(src))
        return real(src, dst, *a, **k)
    monkeypatch.setattr(placing.os, "replace", replace)
    return seen


def _live(out):
    """Renames onto the exports folder (not inside the local staging folder)."""
    return lambda dst: str(out) in dst


def _ledger(out):
    return json.loads((out / incremental.LEDGER_NAME).read_text(encoding="utf-8"))


# ------------------------------------------------------------ the retry itself

def test_a_refused_rename_is_tried_again(tmp_path, monkeypatch, waits):
    tmp, final = tmp_path / "a.csv.tmp", tmp_path / "a.csv"
    tmp.write_text("new")
    final.write_text("old")
    _refuse(monkeypatch, lambda dst: True, times=3)
    assert placing.replace_file(tmp, final) == 3
    assert final.read_text() == "new" and not tmp.exists()
    assert waits == list(placing.RETRY_WAITS[:3])


def test_the_retries_are_five_over_two_minutes():
    assert len(placing.RETRY_WAITS) == 5 and sum(placing.RETRY_WAITS) == 120


def test_a_rename_refused_for_good_is_raised_and_leaves_the_old_file(tmp_path, monkeypatch, waits):
    tmp, final = tmp_path / "a.csv.tmp", tmp_path / "a.csv"
    tmp.write_text("new")
    final.write_text("old")
    _refuse(monkeypatch, lambda dst: True)
    with pytest.raises(PermissionError):
        placing.replace_file(tmp, final)
    assert final.read_text() == "old"
    assert not tmp.exists()                      # no stray .tmp left beside the data
    assert len(waits) == 5


def test_another_kind_of_error_is_not_waited_for(tmp_path, waits):
    with pytest.raises(FileNotFoundError):
        placing.replace_file(tmp_path / "missing.tmp", tmp_path / "a.csv")
    assert waits == []


# ------------------------------------------------------- the nightly export

def test_a_file_briefly_held_does_not_show_in_the_result(world, monkeypatch, waits):
    out = world.tmp / "inc" / "current"
    _night(world, out)
    _new_video(world)
    world.write()
    seen = _refuse(monkeypatch, lambda dst: dst.endswith("reaches_PROJA_01_summary.csv")
                   and str(out) in dst, times=2)
    m = _night(world, out)
    assert seen["n"] == 2 and len(waits) == 2
    assert m["complete"] is True
    assert _rewritten(m) == {"PROJA_01"} and m["incremental"]["cohorts_failed"] == []
    _identical_to_full(world, out, "held_briefly")


def test_a_file_held_for_good_fails_its_cohort_only(world, monkeypatch, waits):
    out = world.tmp / "inc" / "current"
    _night(world, out)
    _new_video(world)                    # PROJA_01
    _phase_relabel(world)                # PROJA_02
    world.write()
    held = "reaches_PROJA_01_summary.csv"
    with monkeypatch.context() as mp:
        _refuse(mp, lambda dst: dst.endswith(held) and str(out) in dst)
        m = current.refresh_current(world.snap, out, db_ok=False,
                                    lock_dir=world.tmp / "locks")

    # The job says so, and says which cohort and which file.
    assert m["complete"] is False
    assert m["incremental"]["cohorts_failed"] == ["PROJA_01"]
    assert [f for f in m["failures"] if "PROJA_01" in f and held in f]
    assert "tried again for two minutes" in "".join(m["failures"])
    # The other changed cohort was written and is recorded; the failed one is not.
    assert "PROJA_02" in _rewritten(m)
    led = _ledger(out)
    assert "PROJA_02" in led["cohorts"] and "PROJB_01" in led["cohorts"]
    assert "PROJA_01" not in led["cohorts"]
    # Nothing of the failed cohort is left half-copied under a temporary name.
    assert not list(out.rglob("*.tmp"))

    # The next night, with the file free again: only that cohort is rebuilt.
    m = _night(world, out)
    assert _rewritten(m) == {"PROJA_01"}, m["incremental"]
    assert _kept(m) == {"PROJA_02", "PROJB_01"}
    assert m["complete"] is True
    _identical_to_full(world, out, "held_for_good")


def test_a_shared_file_held_for_good_does_not_cost_the_cohorts(world, monkeypatch, waits):
    """A dictionary open in a viewer: that file is reported, the cohorts and
    the ledger are still written, and the next night rebuilds no cohort."""
    out = world.tmp / "inc" / "current"
    _night(world, out)
    _new_video(world)
    world.write()
    # The report must really be rewritten for the rename to be tried.
    world.drop["20250910_PROJA0201_P1"] = "a reason found tonight"
    with monkeypatch.context() as mp:
        _refuse(mp, lambda dst: dst.endswith("analysis_EXCLUSIONS.csv") and str(out) in dst)
        m = current.refresh_current(world.snap, out, db_ok=False,
                                    lock_dir=world.tmp / "locks")
    assert m["complete"] is False
    assert [f for f in m["failures"] if f.startswith("analysis_EXCLUSIONS.csv could not be put")]
    assert m["incremental"]["cohorts_failed"] == []
    assert {"PROJA_01", "PROJA_02"} <= set(_ledger(out)["cohorts"])

    m = _night(world, out)
    assert _rewritten(m) == set(), m["incremental"]
    assert m["complete"] is True
    _identical_to_full(world, out, "shared_held")


class _Ended(BaseException):
    """The job being ended from outside (the task's time limit): not an
    Exception, so nothing in the export catches it -- as nothing can catch a
    process being stopped."""


def _a_night_ended_at(world, out, monkeypatch, cohort=None, before_combined=False):
    """One nightly export that is ended when it starts to write ``cohort``
    (or, ``before_combined``, when it starts on the combined files)."""
    from mousedb.exporters import layout
    real = ox.write_cohort

    def write_cohort(out_dir, cohort_id, *a, **k):
        if cohort_id == cohort:
            raise _Ended(cohort)
        return real(out_dir, cohort_id, *a, **k)

    def ended(*a, **k):
        raise _Ended("before the combined files")
    with monkeypatch.context() as mp:
        mp.setattr(ox, "write_cohort", write_cohort)
        if before_combined:
            mp.setattr(layout, "combine_all", ended)
        with pytest.raises(_Ended):
            current.refresh_current(world.snap, out, db_ok=False,
                                    lock_dir=world.tmp / "locks")


def test_a_run_ended_part_way_keeps_the_cohorts_it_finished(world, monkeypatch):
    out = world.tmp / "inc" / "current"
    _night(world, out)
    _new_video(world)                    # PROJA_01
    _phase_relabel(world)                # PROJA_02
    world.write()
    _a_night_ended_at(world, out, monkeypatch, "PROJA_02")

    led = _ledger(out)
    assert led.get("part_way") is True
    assert set(led["cohorts"]) == ALL            # PROJA_01 new; the other two as before
    # PROJA's combined files are now older than PROJA_01's files: not recorded.
    assert not [name for name in led["combined"] if name.startswith("PROJA/")]
    assert [name for name in led["combined"] if name.startswith("PROJB/")]

    m = _night(world, out)
    assert _rewritten(m) == {"PROJA_02"}, m["incremental"]
    assert _kept(m) == {"PROJA_01", "PROJB_01"}
    assert [n for n in m["incremental"]["combined_rewritten"] if n.startswith("PROJA/")]
    assert "part_way" not in _ledger(out)
    _identical_to_full(world, out, "ended_part_way")


def test_a_run_ended_after_its_only_changed_cohort_still_gets_its_combined_files(
        world, monkeypatch):
    """Ended after the one changed cohort was in place and before the combined
    files: the next night has no cohort to rebuild, and must still write the
    project's combined files again."""
    out = world.tmp / "inc" / "current"
    _night(world, out)
    _new_video(world)                    # PROJA_01 only
    world.write()
    _a_night_ended_at(world, out, monkeypatch, before_combined=True)

    m = _night(world, out)
    assert _rewritten(m) == set(), m["incremental"]
    assert _kept(m) == ALL
    assert [n for n in m["incremental"]["combined_rewritten"] if n.startswith("PROJA/")]
    assert [n for n in m["incremental"]["combined_kept"] if n.startswith("PROJB/")]
    _identical_to_full(world, out, "ended_before_combined")


def test_a_first_full_rebuild_ended_part_way_is_finished_the_next_night(world, monkeypatch):
    """No ledger at all (or new exporter code): everything is rebuilt, which can
    take longer than one night allows. What the first night finished must
    count, or no night ever finishes."""
    out = world.tmp / "inc" / "current"
    _a_night_ended_at(world, out, monkeypatch, "PROJB_01")     # the last cohort of three
    assert set(_ledger(out)["cohorts"]) == {"PROJA_01", "PROJA_02"}

    m = _night(world, out)
    assert m["incremental"]["mode"] == "incremental"
    assert _rewritten(m) == {"PROJB_01"} and _kept(m) == {"PROJA_01", "PROJA_02"}
    _identical_to_full(world, out, "first_night_ended")


def test_a_run_ended_part_way_is_not_skipped_when_the_inputs_go_back(world, monkeypatch):
    """The night's change is undone the next day, so the inputs are again
    exactly those of the last finished export -- but one cohort's files on
    disk are from the ended run. The export must run, not be skipped."""
    out = world.tmp / "inc" / "current"
    _night(world, out)
    before = list(world.reach), list(world.pellets)
    _new_video(world)                    # PROJA_01
    _phase_relabel(world)                # PROJA_02
    world.write()
    _a_night_ended_at(world, out, monkeypatch, "PROJA_02")
    world.reach, world.pellets = [dict(r) for r in before[0]], before[1]
    for r in world.reach:                # the relabel edited the rows in place: undo it
        if r["subject_id"].startswith("PROJA_02_"):
            r["test_phase"], r["phase_group"] = "Pre-Injury_Test_Pillar", "Baseline"
    world.write()
    m = _night(world, out)
    assert "odc_reaches_skipped" not in m
    assert "PROJA_01" in _rewritten(m)
    _identical_to_full(world, out, "inputs_went_back")
