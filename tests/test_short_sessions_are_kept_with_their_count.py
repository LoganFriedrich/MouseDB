"""A video that shows fewer than 20 pellets is a session, exported with its count.

WHY: a tray holds 20 pellets, and the exports used to leave out every video
the pipeline had cut into any other number. But a video with FEWER is not an
error in the pellets it does show: the recording started late or ended early,
or a person marked a pellet as not usable, and every pellet that is in the
video was scored soundly. Left out, such a session was simply missing from
the analysis files. It is now kept: its measured count is its
pellets_presented, and the algorithm's percentages are out of that count (the
hand scores are of the tray itself, which held 20, so theirs stay out of 20).
MORE than 20 is still left out: a cut too many puts the wrong pellet number on
the reaches.

Two things must not come with it, and are pinned here:

* a session with all 20 pellets reads exactly as it did before;
* a video that is short because the COPY of its recording is damaged does not
  pass as a short session. The exports cannot see that from the video; they
  read the reaching pipeline's own record of a recording set aside (the
  snapshot's session_recording_status) and leave out the video cut from it.
"""
import sqlite3

import pandas as pd

from mousedb.exporters import export_exclusions as ee
from mousedb.exporters import odc_reaches as ox

SID = "PROJA_01_01"
DAY = "2025-07-10"
FULL = "20250710_PROJA0101_P1"      # all 20 pellets
SHORT = "20250710_PROJA0101_P2"     # the video ends after pellet 16
MANY = "20250710_PROJA0101_P3"      # cut into 21: a cut too many
RUNS = {FULL: 1, SHORT: 2, MANY: 3}


def _outcome(seg):
    return "retrieved" if seg <= 2 else "displaced_sa" if seg == 3 else "untouched"


def _reach_rows(videos):
    rows = []
    for v in videos:
        for seg in (1, 2, 3):
            rows.append({"subject_id": SID, "video_name": v, "session_date": DAY,
                         "tray_type": "P", "run_number": RUNS[v], "segment_num": seg,
                         "reach_id": len(rows) + 1, "reach_num": 1, "outcome": _outcome(seg),
                         "causal_reach": 1, "segment_outcome": _outcome(seg),
                         "start_frame": 10 * seg, "end_frame": 10 * seg + 5,
                         "attention_score": 4.0, "test_phase": "Pillar_Training",
                         "phase_group": "Training", "extended_features": "{}"})
    return pd.DataFrame(rows)


def _video_pellets(counts):
    return pd.DataFrame([
        {"video_name": v, "segment_num": s, "subject_id": SID, "session_date": DAY,
         "tray_type": "P", "run_number": RUNS[v], "outcome": _outcome(s)}
        for v, n in counts.items() for s in range(1, n + 1)])


def _hand_scores(videos):
    # The tray was scored at the bench whatever the video shows: 20 pellets,
    # 5 retrieved and 3 displaced.
    return pd.DataFrame([
        {"subject_id": SID, "session_date": DAY, "tray_type": "P", "tray_number": RUNS[v],
         "pellet_number": p, "score": 2 if p <= 5 else 1 if p <= 8 else 0,
         "test_phase": "Pillar_Training", "phase_group": "Training"}
        for v in videos for p in range(1, 21)])


def _sessions(tmp_path, counts, exclusions=None):
    """The sessions analysis file the exporter writes for these videos, by video."""
    subjects = pd.DataFrame([{"subject_id": SID, "sex": "F", "date_of_birth": None}])
    df, rows = ox.build_cohort("PROJA_01", _reach_rows(counts), subjects, None,
                               _hand_scores(counts), lambda s: {}, "lab-x",
                               video_pellets=_video_pellets(counts))
    ox.write_cohort(tmp_path, "PROJA_01", df, rows, exclusions=exclusions)
    f = next(tmp_path.rglob("sessions_PROJA_01_analysis.csv"))
    reaches = next(tmp_path.rglob("reaches_PROJA_01_analysis.csv"))
    read = lambda p: pd.read_csv(p, dtype=str, keep_default_na=False)
    return read(f).set_index("video_name"), read(reaches)


def _snapshot(tmp_path, counts, recording_status=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    _reach_rows(counts).to_parquet(tmp_path / "reach_data.parquet", index=False)
    _video_pellets(counts).to_parquet(tmp_path / "video_pellets.parquet", index=False)
    _hand_scores(counts).to_parquet(tmp_path / "pellet_scores.parquet", index=False)
    if recording_status is not None:
        pd.DataFrame(recording_status,
                     columns=["video_key", "status", "reason", "collage_name"]
                     ).to_parquet(tmp_path / "session_recording_status.parquet", index=False)
    return tmp_path


def _pipeline(tmp_path, recordings):
    pipeline = tmp_path / "pipe"
    pipeline.mkdir()
    con = sqlite3.connect(pipeline / "watcher.db")
    con.execute("CREATE TABLE collages (filename TEXT)")
    con.executemany("INSERT INTO collages VALUES (?)", [(r,) for r in recordings])
    con.commit()
    con.close()
    return pipeline


# ------------------------------------------------------------ the count check

def test_fewer_than_twenty_is_kept_and_more_than_twenty_is_still_left_out(tmp_path):
    ex = ee.compute(_snapshot(tmp_path, {FULL: 20, SHORT: 16, MANY: 21}, recording_status=[]))
    assert FULL not in ex.drop_videos
    assert SHORT not in ex.drop_videos, ex.drop_videos.get(SHORT)
    assert ex.drop_videos[MANY].startswith("pellet count")
    assert "found 21 pellets" in ex.drop_videos[MANY]
    assert SHORT not in ex.blank_fields, "its 20 hand scores are sound and stay"


# ------------------------------------------------- what the short session says

def test_a_short_session_is_exported_with_its_measured_count(tmp_path):
    counts = {FULL: 20, SHORT: 16}
    ex = ee.compute(_snapshot(tmp_path / "snap", counts, recording_status=[]))
    sessions, reaches = _sessions(tmp_path / "out", counts, exclusions=ex)
    s = sessions.loc[SHORT]
    assert s["session_pellets_ai"] == "16"
    assert s["session_pellets_presented"] == "16"
    assert s["session_untouched_ai"] == "13"              # 16 found, 3 contacted
    # The algorithm saw 2 retrieved and 1 displaced among the 16 pellets shown.
    assert s["session_percent_retrieved_ai"] == "12.5"
    assert s["session_percent_displaced_ai"] == "6.25"
    assert s["session_percent_contacted_ai"] == "18.75"
    assert s["session_percent_untouched_ai"] == "81.25"
    # The hand scores are of the tray, which held 20: 5 retrieved, 3 displaced.
    assert s["session_pellets_hand"] == "20"
    assert s["session_percent_retrieved_hand"] == "25"
    assert s["session_percent_displaced_hand"] == "15"
    assert s["session_percent_contacted_hand"] == "40"
    assert s["session_percent_untouched_hand"] == "60"
    assert SHORT in set(reaches["video_name"]), "its reaches are in the per-reach file"
    carried = reaches[reaches["video_name"] == SHORT]
    assert set(carried["session_pellets_presented"]) == {"16"}
    assert set(carried["session_percent_retrieved_ai"]) == {"12.5"}


def test_a_twenty_pellet_session_reads_as_it_always_did(tmp_path):
    """Beside a short session, and with the count measured, a full session's
    row is the row it had when every percentage was out of a fixed 20."""
    alone, alone_reaches = _sessions(tmp_path / "a", {FULL: 20})
    beside, beside_reaches = _sessions(tmp_path / "b", {FULL: 20, SHORT: 16})
    s = alone.loc[FULL]
    assert s["session_pellets_presented"] == "20" and s["session_pellets_ai"] == "20"
    assert [s["session_percent_%s_ai" % o] for o in
            ("retrieved", "displaced", "contacted", "untouched")] == ["10", "5", "15", "85"]
    assert [s["session_percent_%s_hand" % o] for o in
            ("retrieved", "displaced", "contacted", "untouched")] == ["25", "15", "40", "60"]
    same = [c for c in alone.columns if c not in ("entry_index",) and not c.startswith("day_")]
    assert list(beside.loc[FULL, same]) == list(s[same])
    full_rows = beside_reaches[beside_reaches["video_name"] == FULL]
    session_columns = [c for c in alone_reaches.columns if c.startswith("session_")]
    assert session_columns
    for c in session_columns:
        assert list(full_rows[c]) == list(alone_reaches[c]), c


def test_no_measured_count_still_means_the_tray(tmp_path):
    """A video with no per-pellet rows yet has no count to use: out of 20, as before."""
    subjects = pd.DataFrame([{"subject_id": SID, "sex": "F", "date_of_birth": None}])
    df, rows = ox.build_cohort("PROJA_01", _reach_rows({FULL: 20}), subjects, None,
                               _hand_scores({FULL: 20}), lambda s: {}, "lab-x")
    ox.write_cohort(tmp_path, "PROJA_01", df, rows)
    s = pd.read_csv(next(tmp_path.rglob("sessions_PROJA_01_analysis.csv")), dtype=str,
                    keep_default_na=False).iloc[0]
    assert s["session_pellets_ai"] == "NA"
    assert s["session_pellets_presented"] == "20"
    assert s["session_percent_retrieved_hand"] == "25"


def test_the_dictionary_says_what_each_percentage_is_out_of(tmp_path):
    from mousedb.exporters import analysis_sessions as asess
    presented = asess._DERIVED["pellets_presented"][2]
    assert "20" in presented and "fewer" in presented
    assert "pellets_presented" in asess._DERIVED["percent_retrieved_video"][2]
    assert "20 pellets the tray held" in asess._DERIVED["percent_retrieved_hand_scored"][2]


# ------------------------------------------- a damaged copy is not a short session

RECORDING = "20250710_PROJA0101,PROJA0102_P2"
RECUT_WAIT = "recording copy damaged, awaiting re-cut"


def _set_aside(video=SHORT, recording=RECORDING + ".mkv", reason=RECUT_WAIT):
    return [{"video_key": video, "status": "recording_failed", "reason": reason,
             "collage_name": recording}]


def test_a_video_cut_from_a_recording_set_aside_stays_out_with_the_reason(tmp_path):
    snap = _snapshot(tmp_path / "snap", {FULL: 20, SHORT: 16}, recording_status=_set_aside())
    ex = ee.compute(snap, pipeline_root=_pipeline(tmp_path, [RECORDING + ".mkv"]))
    assert FULL not in ex.drop_videos
    why = ex.drop_videos[SHORT]
    assert why.startswith("recording")
    assert RECUT_WAIT in why and RECORDING in why
    sessions, reaches = _sessions(tmp_path / "out", {FULL: 20, SHORT: 16}, exclusions=ex)
    assert set(sessions.index) == {FULL}
    assert set(reaches["video_name"]) == {FULL}


def test_it_stays_out_without_a_list_of_recordings_too(tmp_path):
    """No pipeline folder set: where the video was cut from is not known, and
    the record that its recording was set aside is all there is to go on."""
    snap = _snapshot(tmp_path, {SHORT: 16}, recording_status=_set_aside())
    assert ee.compute(snap).drop_videos[SHORT].startswith("recording")


def test_a_session_recorded_again_is_kept(tmp_path):
    """The failed recording was set aside and the session recorded again: the
    filed video comes from the second recording, which nothing is wrong with."""
    again = "20250710_PROJA0101,PROJA0103_P2.mkv"
    snap = _snapshot(tmp_path / "snap", {SHORT: 16}, recording_status=_set_aside())
    ex = ee.compute(snap, pipeline_root=_pipeline(tmp_path, [again]))
    assert SHORT not in ex.drop_videos


def test_a_record_for_a_session_with_no_filed_video_leaves_nothing_out(tmp_path):
    other = "20250711_PROJA0101_P1"
    snap = _snapshot(tmp_path, {FULL: 20}, recording_status=_set_aside(video=other))
    ex = ee.compute(snap)
    assert ex.drop_videos == {}


def test_the_session_comes_back_when_the_record_is_gone(tmp_path):
    marked = ee.compute(_snapshot(tmp_path / "a", {SHORT: 16}, recording_status=_set_aside()))
    cleared = ee.compute(_snapshot(tmp_path / "b", {SHORT: 16}, recording_status=[]))
    assert SHORT in marked.drop_videos and SHORT not in cleared.drop_videos


def test_a_snapshot_without_the_record_says_the_check_did_not_run(tmp_path):
    ex = ee.compute(_snapshot(tmp_path, {FULL: 20}))
    assert any("recording-issue check not run" in n for n in ex.notes)
    ex = ee.compute(_snapshot(tmp_path / "with", {FULL: 20}, recording_status=[]))
    assert not any("recording-issue check not run" in n for n in ex.notes)


def test_a_new_record_rebuilds_the_exports():
    """The skip signature covers the table, or a recording set aside on a night
    nothing else changed would leave its video in the files."""
    from mousedb.exporters.current import ODC_INPUT_TABLES
    assert "session_recording_status" in ODC_INPUT_TABLES
