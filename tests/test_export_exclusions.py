"""An entry with a problem is left out of the analysis exports -- only that entry.

WHY THESE TESTS EXIST
---------------------
The database holds reaches filed under the wrong animal, dated after the
animal's death, and labeled with experiment phases that contradict the
cohort's own injury dates. The measurements are sound; their labels are not.
The importer cannot yet correct them, so the analysis exports leave them out,
at the smallest scope that contains the problem, until the source is fixed --
and the exclusion is recomputed on every export, so a fixed entry comes back
on its own.

Each check is chosen so that it does NOT rest on trusting hand-typed pellet
scores: a disagreement is never evidence, only a near-perfect match with a
DIFFERENT animal's scores is. These tests pin the thresholds, the scope (a
contested video takes with it the video of the animal whose scores it matches,
and no other video of its recording), the proven-death rule, the difference
between "not checked" and "contradicted" for the phase labels, and the cohort
being passed in rather than read off an animal id.
"""
import sqlite3

import pandas as pd
import pytest

from mousedb.exporters import export_exclusions as ee

DAY = "2026-03-10"


def _vector(seed, n=20):
    """A 20-pellet pattern with real variety, deterministic per seed.

    The multiplier on p must not be a multiple of 3, or every entry collapses
    to one value and the low-information guard (rightly) ignores the pattern.
    """
    return {p: (seed * 7 + p * 5) % 3 for p in range(1, n + 1)}


def _snapshot(tmp_path, videos, hand, records=None):
    """Write a minimal parquet snapshot.

    videos: list of (video_name, subject, date, tray_type, run_number, vector)
    hand:   list of (subject, date, tray_type, tray_number, vector)
    records: list of (subject, tab, record_no, {field: value})
    """
    rows = []
    for video, sid, d, tt, rn, vec in videos:
        for seg, code in vec.items():
            rows.append({"video_name": video, "subject_id": sid, "session_date": d,
                         "tray_type": tt, "run_number": rn, "segment_num": seg,
                         "segment_outcome": {0: "untouched", 1: "displaced_sa", 2: "retrieved"}[code]})
    pd.DataFrame(rows).to_parquet(tmp_path / "reach_data.parquet", index=False)
    prow = []
    for sid, d, tt, tn, vec in hand:
        for p, s in vec.items():
            prow.append({"subject_id": sid, "session_date": d, "tray_type": tt,
                         "tray_number": tn, "pellet_number": p, "score": s})
    pd.DataFrame(prow).to_parquet(tmp_path / "pellet_scores.parquet", index=False)
    arow = []
    for sid, tab, n, fields in (records or []):
        for f, v in fields.items():
            arow.append({"subject_id": sid, "source_tab": tab, "record_no": n,
                         "field": f, "value": v})
    pd.DataFrame(arow, columns=["subject_id", "source_tab", "record_no", "field", "value"]
                 ).to_parquet(tmp_path / "animal_records.parquet", index=False)
    return tmp_path


def _mismatch(vec, keep):
    """A vector agreeing with vec on `keep` of its entries."""
    out = dict(vec)
    for p in list(out)[keep:]:
        out[p] = (out[p] + 1) % 3
    return out


# ------------------------------------------------------------------ identity

def test_a_video_that_matches_another_animal_is_left_out(tmp_path):
    a, b = "CNT_01_01", "CNT_01_02"
    true_b = _vector(1)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, true_b)],
                     hand=[(a, DAY, "P", 1, _mismatch(true_b, 8)),
                           (b, DAY, "P", 1, true_b)])
    ex = ee.compute(snap)
    assert "20260310_CNT0101_P1" in ex.drop_videos
    assert ex.drop_videos["20260310_CNT0101_P1"].startswith("identity")
    assert b in ex.drop_videos["20260310_CNT0101_P1"]


def test_a_video_that_matches_its_own_animal_is_kept(tmp_path):
    a, b = "CNT_01_01", "CNT_01_02"
    own = _vector(2)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, own)],
                     hand=[(a, DAY, "P", 1, own), (b, DAY, "P", 1, _vector(5))])
    assert ee.compute(snap).drop_videos == {}


def test_a_disagreement_with_the_hand_scores_alone_is_never_evidence(tmp_path):
    """Hand scores are wrong routinely; only a near-perfect match elsewhere counts."""
    a, b = "CNT_01_01", "CNT_01_02"
    vec = _vector(3)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, vec)],
                     hand=[(a, DAY, "P", 1, _mismatch(vec, 5)),      # own: poor
                           (b, DAY, "P", 1, _mismatch(vec, 12))])    # other: also poor
    assert ee.compute(snap).drop_videos == {}


def test_a_low_information_pattern_is_never_used(tmp_path):
    """Twenty untouched pellets match every other all-zero tray; that proves nothing."""
    a, b = "CNT_01_01", "CNT_01_02"
    zeros = {p: 0 for p in range(1, 21)}
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, zeros)],
                     hand=[(a, DAY, "P", 1, _vector(4)), (b, DAY, "P", 1, zeros)])
    assert ee.compute(snap).drop_videos == {}


def _one_recording(tmp_path, name):
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(pipeline / "watcher.db")
    con.execute("CREATE TABLE collages (filename TEXT)")
    con.execute("INSERT INTO collages VALUES (?)", (name,))
    con.commit()
    con.close()
    return pipeline


def test_a_contested_video_does_not_take_its_recording_with_it(tmp_path):
    """A video of the same recording that reproduces its OWN animal's scores
    has shown it is rightly named, so a cagemate's mismatch does not take it."""
    a, b, c = "CNT_01_01", "CNT_01_02", "CNT_01_03"
    # seeds 6 and 7 give different patterns; 6 and 9 would not (7*6 and 7*9
    # are both multiples of 3), and an identical cagemate pattern would make
    # the match ambiguous -- which the guard is right to refuse
    true_b = _vector(6)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, true_b),
                             ("20260310_CNT0103_P1", c, DAY, "P", 1, _vector(7))],
                     hand=[(a, DAY, "P", 1, _mismatch(true_b, 6)),
                           (b, DAY, "P", 1, true_b),
                           (c, DAY, "P", 1, _vector(7))])
    ex = ee.compute(snap, pipeline_root=_one_recording(
        tmp_path, "20260310_CNT0101,CNT0102,CNT0103_P1.mkv"))
    assert ex.drop_videos["20260310_CNT0101_P1"].startswith("identity")
    assert "20260310_CNT0103_P1" not in ex.drop_videos, "it matches its own hand scores"


def test_another_video_of_a_contested_recording_must_match_its_own_scores(tmp_path):
    """The recording's name list is in doubt, so its other videos are kept
    only on their own evidence: one that agrees poorly with its own hand
    scores, one with no hand scores and one with a pattern that says nothing
    are left out, each with a reason; one that agrees stays; and a video of
    the same day that is not from that recording is not touched."""
    a, b, c, d, e, f, g = ("CNT_01_0%d" % i for i in range(1, 8))
    # _vector has only three distinct patterns; six unrelated ones are needed
    import random

    def pattern(seed):
        r = random.Random(seed)
        return {p: r.randrange(3) for p in range(1, 21)}
    true_b = pattern(2)
    untouched = {p: 0 for p in range(1, 21)}
    few = {p: v for p, v in pattern(9).items() if p <= 10}
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, true_b),
                             ("20260310_CNT0103_P1", c, DAY, "P", 1, pattern(7)),
                             ("20260310_CNT0104_P1", d, DAY, "P", 1, pattern(8)),
                             ("20260310_CNT0105_P1", e, DAY, "P", 1, pattern(10)),
                             ("20260310_CNT0106_P1", f, DAY, "P", 1, few),
                             ("20260310_CNT0107_P1", g, DAY, "P", 1, pattern(11))],
                     hand=[(a, DAY, "P", 1, _mismatch(true_b, 6)),
                           (b, DAY, "P", 1, true_b),
                           (c, DAY, "P", 1, pattern(7)),
                           (d, DAY, "P", 1, _mismatch(pattern(8), 8)),
                           (f, DAY, "P", 1, pattern(9)),
                           (g, DAY, "P", 1, _mismatch(pattern(11), 8))])
    ex = ee.compute(snap, pipeline_root=_one_recording(
        tmp_path, "20260310_CNT0101,CNT0102,CNT0103,CNT0104,CNT0105,CNT0106_P1.mkv"))
    assert ex.drop_videos["20260310_CNT0101_P1"].startswith("identity: pellets match")
    assert "20260310_CNT0103_P1" not in ex.drop_videos, "it matches its own hand scores"
    poor = ex.drop_videos["20260310_CNT0104_P1"]
    assert poor.startswith("identity") and "match its own hand scores only 40%" in poor
    assert "20260310_CNT0101_P1" in poor
    for name in ("20260310_CNT0105_P1", "20260310_CNT0106_P1"):
        assert "too few to compare" in ex.drop_videos[name], name
    assert "20260310_CNT0107_P1" not in ex.drop_videos, "not cut from that recording"


def test_the_video_of_the_animal_whose_scores_were_matched_is_left_out_too(tmp_path):
    """Two videos, one set of hand scores: which video is that animal's is in
    doubt for both. The matched animal's own video is left out even when its
    pellets say nothing by themselves (all untouched: a pattern never used as
    evidence), and the third animal of the recording stays."""
    a, b, c = "CNT_01_01", "CNT_01_02", "CNT_01_03"
    true_b = _vector(6)
    untouched = {p: 0 for p in range(1, 21)}
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, true_b),
                             ("20260310_CNT0102_P1", b, DAY, "P", 1, untouched),
                             ("20260310_CNT0103_P1", c, DAY, "P", 1, _vector(7))],
                     hand=[(a, DAY, "P", 1, untouched),
                           (b, DAY, "P", 1, true_b),
                           (c, DAY, "P", 1, _vector(7))])
    ex = ee.compute(snap, pipeline_root=_one_recording(
        tmp_path, "20260310_CNT0101,CNT0102,CNT0103_P1.mkv"))
    assert set(ex.drop_videos) == {"20260310_CNT0101_P1", "20260310_CNT0102_P1"}
    other = ex.drop_videos["20260310_CNT0102_P1"]
    assert other.startswith("identity") and "20260310_CNT0101_P1" in other


def test_the_matched_animals_video_stays_when_it_matches_its_own_scores(tmp_path):
    """Two videos reproduce one set of hand scores, and one of them is filed
    for that very animal: the scores are its own, so only the other is out."""
    a, b = "CNT_01_01", "CNT_01_02"
    true_b = _vector(6)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, true_b),
                             ("20260310_CNT0102_P1", b, DAY, "P", 1, _mismatch(true_b, 18))],
                     hand=[(a, DAY, "P", 1, _mismatch(true_b, 6)),
                           (b, DAY, "P", 1, true_b)])
    ex = ee.compute(snap)
    assert set(ex.drop_videos) == {"20260310_CNT0101_P1"}


def test_two_videos_that_match_each_others_scores_are_both_left_out(tmp_path):
    """An exchange: each video reproduces the other animal's hand scores."""
    a, b, c = "CNT_01_01", "CNT_01_02", "CNT_01_03"
    va, vb = _vector(6), _vector(7)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, vb),
                             ("20260310_CNT0102_P1", b, DAY, "P", 1, va),
                             ("20260310_CNT0103_P1", c, DAY, "P", 1, _vector(8))],
                     hand=[(a, DAY, "P", 1, va), (b, DAY, "P", 1, vb),
                           (c, DAY, "P", 1, _vector(8))])
    ex = ee.compute(snap)
    assert set(ex.drop_videos) == {"20260310_CNT0101_P1", "20260310_CNT0102_P1"}
    assert all(r.startswith("identity") for r in ex.drop_videos.values())


# ---------------------------------------------------------------------- tray

def test_hand_scores_attached_to_the_wrong_tray_are_blanked_not_dropped(tmp_path):
    a = "CNT_01_01"
    t2 = _vector(7)
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, t2)],
                     hand=[(a, DAY, "P", 1, _mismatch(t2, 7)), (a, DAY, "P", 2, t2)])
    ex = ee.compute(snap)
    assert ex.drop_videos == {}
    assert set(ex.blank_fields["20260310_CNT0101_P1"]) == set(ee.MANUAL_FIELDS)


# ----------------------------------------------------------------- collision

def test_one_video_name_from_two_recordings_is_left_out(tmp_path):
    a = "CNT_01_01"
    snap = _snapshot(tmp_path, videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))])
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(pipeline / "watcher.db")
    con.execute("CREATE TABLE collages (filename TEXT)")
    con.executemany("INSERT INTO collages VALUES (?)",
                    [("20260310_CNT0101,CNT0102_P1.mkv",), ("20260310_CNT0101,CNT0105_P1.mkv",)])
    con.commit()
    con.close()
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos["20260310_CNT0101_P1"].startswith("collision")


def _two_names(tmp_path):
    """A recording renamed by a correction: the watcher database keeps the old
    name (box 1 / box 8 swapped) as well as the corrected one."""
    a = "CNT_01_13"
    snap = _snapshot(tmp_path, videos=[("20260310_CNT0113_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))])
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(pipeline / "watcher.db")
    con.execute("CREATE TABLE collages (filename TEXT)")
    con.executemany("INSERT INTO collages VALUES (?)",
                    [("20260310_CNT0001,CNT0002,CNT0113_P1.mkv",),
                     ("20260310_CNT0113,CNT0002,CNT0001_P1.mkv",)])
    con.commit()
    con.close()
    return snap, pipeline


def _correction(pipeline, files, folder="2026-03-11_name_typos"):
    import json
    d = pipeline / "Archive" / "manual_corrections" / folder
    d.mkdir(parents=True)
    (d / "record.json").write_text(json.dumps({"what": "box 1 / box 8 swapped",
                                               "files": files}), encoding="utf-8")


def test_without_a_correction_record_the_two_names_collide(tmp_path):
    snap, pipeline = _two_names(tmp_path)
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos["20260310_CNT0113_P1"].startswith("collision")


def test_a_recorded_name_correction_resolves_the_identity(tmp_path):
    # The corrected name wins; the old name is history, so the video is one
    # recording's and nothing is left out.
    snap, pipeline = _two_names(tmp_path)
    _correction(pipeline, [{"original_name": "20260310_CNT0001,CNT0002,CNT0113_P1.mkv",
                            "corrected_name": "20260310_CNT0113,CNT0002,CNT0001_P1.mkv"}])
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos == {}
    single_to_rec, _ = ee.collage_members(pipeline)
    assert single_to_rec["20260310_CNT0113_P1"] == {"20260310_CNT0113,CNT0002,CNT0001_P1"}


def test_a_correction_changes_the_skip_signature(tmp_path):
    snap, pipeline = _two_names(tmp_path)
    before = ee.input_signature(pipeline_root=pipeline)["name_corrections"]
    _correction(pipeline, [{"original_name": "20260310_CNT0001,CNT0002,CNT0113_P1.mkv",
                            "corrected_name": "20260310_CNT0113,CNT0002,CNT0001_P1.mkv"}])
    assert ee.input_signature(pipeline_root=pipeline)["name_corrections"] != before


def test_an_unreadable_correction_record_stops_the_checks(tmp_path):
    snap, pipeline = _two_names(tmp_path)
    d = pipeline / "Archive" / "manual_corrections" / "broken"
    d.mkdir(parents=True)
    (d / "record.json").write_text("{ not json", encoding="utf-8")
    with pytest.raises(ee.ExclusionInputUnreadable, match="name-correction record"):
        ee.compute(snap, pipeline_root=pipeline)


def test_a_correction_folder_without_a_record_is_ignored(tmp_path):
    snap, pipeline = _two_names(tmp_path)
    (pipeline / "Archive" / "manual_corrections" / "notes_only").mkdir(parents=True)
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos["20260310_CNT0113_P1"].startswith("collision")


# ------------------------------------------------------------------- archive

def test_a_recording_the_archive_cuts_name_differently_is_left_out_whole(tmp_path):
    # MouseReach's name audit found the archive's own cut of a seat named for
    # an animal the recording's name does not list: every video of that
    # recording is left out, whatever its pellets say.
    import json
    a = "ASPA_12_09"
    snap = _snapshot(tmp_path, videos=[("20221209_ASPA1209_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))])
    pipeline = tmp_path / "pipe"
    (pipeline / "pipeline_records").mkdir(parents=True)
    rec = "20221209_ASPA1209,ASPA1214,ASPA0003,ASPA0004,ASPA0005,ASPA0006,ASPA0007,ASPA0008_P1"
    (pipeline / "pipeline_records" / "archive_name_conflicts.json").write_text(json.dumps(
        {"conflicts": [{"recording": "20221209_L09,L14,003,004,005,006,007,008_P1.mkv",
                        "pipeline_recordings": [rec],
                        "cuts_named_differently": [{"animal": "L13"}]}]}), encoding="utf-8")
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos["20221209_ASPA1209_P1"].startswith("archive")
    assert "named L13" in ex.drop_videos["20221209_ASPA1214_P1"]


def test_without_a_name_audit_record_the_archive_check_says_it_did_not_run(tmp_path):
    a = "CNT_01_01"
    snap = _snapshot(tmp_path, videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))])
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    ex = ee.compute(snap, pipeline_root=pipeline)
    assert ex.drop_videos == {}
    assert any("archive-name check not run" in n for n in ex.notes)


# --------------------------------------------------------------------- death

def _contusion(sid, date, grams, survived):
    fields = {"Surgery_Date": date, "Survived": survived}
    if grams is not None:
        fields["Subject_Weight (g)"] = str(grams)
    return (sid, "4_Contusion_Injury_Details", 1, fields)


def test_reaches_after_a_proven_death_are_left_out(tmp_path):
    a = "CNT_01_01"
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))],
                     records=[_contusion(a, "2026-03-01", 22.4, "N")])
    ex = ee.compute(snap)
    assert ex.drop_videos["20260310_CNT0101_P1"].startswith("death")


def test_a_death_on_a_planned_surgery_proves_nothing(tmp_path):
    """Survived is pre-filled on planned rows and carried over by copying."""
    a = "CNT_01_01"
    snap = _snapshot(tmp_path,
                     videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))],
                     records=[_contusion(a, "2026-03-01", None, "N")])
    assert ee.compute(snap).drop_videos == {}


def test_a_proven_injury_date_is_collected_and_the_cohort_becomes_checkable(tmp_path):
    a = "CNT_01_01"
    snap = _snapshot(tmp_path, videos=[("20260310_CNT0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))],
                     records=[_contusion(a, "2026-03-01", 22.4, "Y")])
    ex = ee.compute(snap)
    assert ex.proven_injury[a] == "2026-03-01"
    assert "CNT_01" in ex.surgery_checkable


# --------------------------------------------------------------------- phase

def _analysis(rows):
    frame = pd.DataFrame(rows)
    frame.insert(0, "entry_index", range(1, len(frame) + 1))
    return frame


def test_phase_labels_are_blanked_only_where_they_contradict_proven_injury(tmp_path):
    ex = ee.Exclusions(proven_injury={"CNT_01_01": "2026-03-01"},
                       surgery_checkable={"CNT_01"})
    frame = _analysis([
        {"video_name": "v1", "subject_id": "CNT_01_01", "test_date": "2026-02-20",
         "experiment_stage": "After injury", "test_type_grouped": "Post_Injury_1",
         "test_type": "Post_Injury_1"},
    ])
    out, report = ee.apply(frame, ex, cohort_id="CNT_01")
    assert (out[ee.PHASE_FIELDS] == "NA").all().all()
    assert report[0]["left_out"] == "columns" and report[0]["cohort"] == "CNT_01"


def test_a_cohort_whose_workbook_cannot_be_checked_keeps_its_labels(tmp_path):
    """Not checked is not the same as contradicted -- the error that blanked
    every ASPA cohort's phases on the first real run."""
    ex = ee.Exclusions(surgery_checkable={"CNT_01"})
    frame = _analysis([
        {"video_name": "v1", "subject_id": "F01", "test_date": "2022-03-24",
         "experiment_stage": "After injury", "test_type_grouped": "Post_Injury_1",
         "test_type": "Post_Injury_1"},
    ])
    out, report = ee.apply(frame, ex, cohort_id="ASPA_06")
    assert out["experiment_stage"].iloc[0] == "After injury"
    assert report == []
    assert any("ASPA_06" in n and "not checked" in n for n in ex.notes)


def test_the_cohort_is_the_one_passed_in_never_read_off_an_animal_id(tmp_path):
    """Decoded ids like F01 carry no cohort; splitting them made every animal
    a cohort of its own."""
    ex = ee.Exclusions(proven_injury={}, surgery_checkable={"ASPA_06"})
    frame = _analysis([
        {"video_name": "v1", "subject_id": "F01", "test_date": "2022-03-24",
         "experiment_stage": "Before injury", "test_type_grouped": "Baseline",
         "test_type": "Pillar"},
        {"video_name": "v2", "subject_id": "F02", "test_date": "2022-03-24",
         "experiment_stage": "Before injury", "test_type_grouped": "Training",
         "test_type": "Pillar_Training"},
    ])
    out, report = ee.apply(frame, ex, cohort_id="ASPA_06")
    # a baseline label with no proven injury contradicts: the WHOLE cohort is
    # blanked, both animals, in one report line keyed by the cohort
    assert (out["experiment_stage"] == "NA").all()
    assert len(report) == 1 and report[0]["cohort"] == "ASPA_06"
    assert report[0]["subject_id"] == "ASPA_06"


# --------------------------------------------------------------------- apply

def test_dropped_videos_vanish_and_the_counter_is_renumbered():
    ex = ee.Exclusions(drop_videos={"v2": "identity: test"})
    frame = _analysis([
        {"video_name": "v1", "subject_id": "CNT_01_01", "test_date": DAY, "experiment_stage": "x"},
        {"video_name": "v2", "subject_id": "CNT_01_01", "test_date": DAY, "experiment_stage": "x"},
        {"video_name": "v3", "subject_id": "CNT_01_01", "test_date": DAY, "experiment_stage": "x"},
    ])
    out, report = ee.apply(frame, ex, cohort_id="CNT_01")
    assert list(out["video_name"]) == ["v1", "v3"]
    assert list(out["entry_index"]) == [1, 2]
    assert report[0]["rows"] == 1 and report[0]["video_name"] == "v2"


def test_blanked_columns_read_as_the_absent_word_and_the_row_stays():
    ex = ee.Exclusions(blank_fields={"v1": {"manual_retrieved": "tray: test"}})
    frame = _analysis([{"video_name": "v1", "subject_id": "CNT_01_01", "test_date": DAY,
                        "experiment_stage": "x", "manual_retrieved": 7.0}])
    out, report = ee.apply(frame, ex, cohort_id="CNT_01")
    assert len(out) == 1 and out["manual_retrieved"].iloc[0] == "NA"
    assert report[0]["fields"] == "manual_retrieved"


def test_thresholds_are_what_the_documentation_says():
    assert ee.BEST_AT_LEAST >= 0.95
    assert ee.OWN_AT_MOST <= 0.75
    assert ee.MIN_COMPARABLE >= 15


def test_dropping_then_blanking_raises_no_pandas_copy_warning():
    """Every nightly export log carried SettingWithCopyWarning: rows were
    dropped into a filtered view and columns then assigned on it."""
    import warnings
    from pandas.errors import SettingWithCopyWarning
    # surgery_checkable sends apply() through the phase check, which keeps a
    # reference to the frame -- the condition under which pandas warns.
    ex = ee.Exclusions(drop_videos={"v2": "test"},
                       blank_fields={"v1": {"manual_retrieved": "tray: test"}},
                       surgery_checkable={"CNT_01"})
    frame = _analysis([{"video_name": v, "subject_id": "CNT_01_01", "test_date": DAY,
                        "experiment_stage": "x", "manual_retrieved": 7.0}
                       for v in ("v1", "v2", "v1")])
    with warnings.catch_warnings():
        warnings.simplefilter("error", SettingWithCopyWarning)
        out, _ = ee.apply(frame, ex, cohort_id="CNT_01")
    assert list(out["entry_index"]) == [1, 2]
    assert list(out["manual_retrieved"]) == ["NA", "NA"]


# ------------------------------------------- an input that cannot be read

# WHY: a check whose input EXISTS but cannot be read tonight would otherwise be
# skipped (with a note, or for a collage database with nothing at all), so
# the entries it would have left out went into the analysis files and the
# nightly job stayed green. Such an input now stops the checks, so the
# analysis files are not written (last night's stay) and the export says it
# is incomplete. An input that does not exist is still only a note.

def _one_video(tmp_path):
    a = "PROJ_01_01"
    return _snapshot(tmp_path, videos=[("20250310_PROJ0101_P1", a, DAY, "P", 1, _vector(1))],
                     hand=[(a, DAY, "P", 1, _vector(1))])


def _refuses(snap, names, **inputs):
    """compute() must REFUSE, naming the input -- not run the checks without it.

    Written as an assertion on what compute() does, so the old behavior (the
    check skipped and compute() returning as if all were well) fails here
    with the notes it returned, not with a missing name."""
    try:
        ex = ee.compute(snap, **inputs)
    except Exception as e:                      # noqa: BLE001 -- judged below
        assert type(e).__name__ == "ExclusionInputUnreadable", repr(e)
        assert names in str(e), str(e)
        return
    pytest.fail("the checks ran without an input that exists but cannot be read; "
                "they returned drop_videos=%r notes=%r" % (sorted(ex.drop_videos), ex.notes))


def test_a_collage_database_that_cannot_be_read_stops_the_checks(tmp_path):
    snap = _one_video(tmp_path)
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    (pipeline / "watcher.db").write_bytes(b"this is not a database file at all" * 40)
    _refuses(snap, "watcher.db", pipeline_root=pipeline)


def test_a_collage_database_without_its_table_stops_the_checks(tmp_path):
    """A database that opens but has no collage table cannot say which
    recordings exist either: refused, not treated as "no recordings"."""
    snap = _one_video(tmp_path)
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(str(pipeline / "watcher.db"))
    con.execute("CREATE TABLE something_else (x)")
    con.commit()
    con.close()
    _refuses(snap, "no such table", pipeline_root=pipeline)


def test_a_briefly_locked_collage_database_is_waited_for(tmp_path, monkeypatch):
    """A watcher writing at that moment holds a short write lock. One busy
    answer is not "unreadable": the read is tried again before giving up."""
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(str(pipeline / "watcher.db"))
    con.execute("CREATE TABLE collages (filename TEXT)")
    con.execute("INSERT INTO collages VALUES ('20250310_PROJ0101_PROJ0102_P1.mp4')")
    con.commit()
    con.close()
    real_connect = sqlite3.connect
    tries = []

    def busy_once(*a, **k):
        tries.append(1)
        if len(tries) == 1:
            raise sqlite3.OperationalError("database is locked")
        return real_connect(*a, **k)
    monkeypatch.setattr(ee.sqlite3, "connect", busy_once)
    monkeypatch.setattr(ee, "COLLAGE_RETRY_SECONDS", 0, raising=False)
    listing = ee.collage_listing(pipeline)
    assert listing["watcher.db"] == ["20250310_PROJ0101_PROJ0102_P1.mp4"], listing


def test_a_name_audit_record_that_does_not_parse_stops_the_checks(tmp_path):
    snap = _one_video(tmp_path)
    pipeline = tmp_path / "pipe"
    (pipeline / "pipeline_records").mkdir(parents=True)
    (pipeline / "pipeline_records" / "archive_name_conflicts.json").write_text(
        '{"conflicts": [{"recording": ', encoding="utf-8")   # cut off mid-write
    _refuses(snap, "name-audit record", pipeline_root=pipeline)


def test_a_sheet_folder_that_is_set_but_gone_stops_the_checks(tmp_path):
    snap = _one_video(tmp_path)
    _refuses(snap, "tracking-sheet folder", sheets_dir=tmp_path / "moved_away")


def test_a_pipeline_folder_that_is_set_but_gone_stops_the_checks(tmp_path):
    """Set but not reachable tonight (share dropped, folder moved): every
    watcher database in it would read "absent", the recording checks would run
    with no recording list, and a contested video would be left out alone
    while the other animals of its recording went into the analysis files.
    The same case as a sheet folder that is set but gone: refused."""
    snap = _one_video(tmp_path)
    _refuses(snap, "pipeline folder", pipeline_root=tmp_path / "share_not_mounted")


def test_an_unreachable_pipeline_folder_is_its_own_signature(tmp_path):
    """The day it can be reached again the signature must change, so the
    skipped per-reach files are rebuilt."""
    gone = ee.input_signature(tmp_path / "share_not_mounted", None)
    (tmp_path / "share_not_mounted").mkdir()
    back = ee.input_signature(tmp_path / "share_not_mounted", None)
    assert gone != back


def test_inputs_that_do_not_exist_are_notes_not_failures(tmp_path):
    snap = _one_video(tmp_path)
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    ex = ee.compute(snap, pipeline_root=pipeline, sheets_dir=None)
    assert any("archive-name check not run" in n for n in ex.notes)
    assert any("no-sheet check not run" in n for n in ex.notes)
    # The central watcher database is where most recordings are known: its
    # absence is said, not silent.
    assert any("watcher_central.db" in n for n in ex.notes)


def test_the_export_writes_no_analysis_file_when_an_input_cannot_be_read(tmp_path, monkeypatch):
    """End to end: with readable inputs the analysis file IS written (the
    control, so the second half cannot pass by accident); with a sheet folder
    that is set but gone, no per-reach file is rewritten and the export lists
    a failure, so it is incomplete."""
    from mousedb.exporters import odc_reaches
    (tmp_path / "s").mkdir()
    snap = _one_video(tmp_path / "s")
    reach = pd.read_parquet(snap / "reach_data.parquet")
    # The columns a cohort's analysis file is built from.
    reach["reach_id"] = range(1, len(reach) + 1)
    reach["reach_num"] = 1
    reach["attention_score"] = 0.5
    reach["test_phase"] = "Pillar"
    reach["phase_group"] = "Baseline"
    reach["extended_features"] = "{}"
    reach.to_parquet(snap / "reach_data.parquet", index=False)
    pd.DataFrame([{"subject_id": "PROJ_01_01", "sex": "F", "date_of_birth": None}]
                 ).to_parquet(snap / "subjects.parquet", index=False)
    monkeypatch.setattr(odc_reaches, "load_snapshot", lambda d: {
        "reach": pd.read_parquet(snap / "reach_data.parquet"),
        "subjects": pd.read_parquet(snap / "subjects.parquet"),
        "pellets": None, "records": pd.DataFrame(), "video_pellets": None})

    control = tmp_path / "control"
    m = odc_reaches.export(snap, control)
    assert not m.get("failures"), m.get("failures")
    assert list(control.rglob("reaches_*_analysis.csv")), "control wrote no analysis file"

    monkeypatch.setenv("MOUSEDB_COHORT_SHEETS", str(tmp_path / "moved_away"))
    out = tmp_path / "out"
    m = odc_reaches.export(snap, out)
    assert m.get("failures") and "tracking-sheet folder" in m["failures"][0]
    assert not list(out.rglob("*.csv")), sorted(p.name for p in out.rglob("*.csv"))
