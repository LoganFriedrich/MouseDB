"""Every hand-scored tray has a session row -- also a tray with no analysed video.

The hand scores are typed at the bench for every tray that is run. The sessions
document was built from the analysed videos only, so a tray whose video was
never recorded, was lost, was set aside as damaged or is not filed yet was left
out of it altogether, hand scores included. Now the exporter gives each such
tray one session-only row that only the sessions document keeps: the hand
scores filled, everything that comes from a video NA (never 0).
"""
import pandas as pd

from mousedb.exporters import export_exclusions as xe
from mousedb.exporters import odc_reaches as ox

SID = "PROJA_01_01"
OTHER = "PROJA_01_02"
DAY = "2025-07-10"
LATER = "2025-07-11"
REACHED = "20250710_PROJA0101_P1"
NO_VIDEO = "20250710_PROJA0101_P2"
NO_VIDEO_EASY = "20250711_PROJA0101_E1"
NO_VIDEO_OTHER = "20250711_PROJA0102_P1"
SHORT = "20250711_PROJA0102_P2"


def _reach_rows():
    rows = []
    for seg in (1, 2):
        rows.append({"subject_id": SID, "video_name": REACHED, "session_date": DAY,
                     "tray_type": "P", "run_number": 1, "segment_num": seg, "reach_id": seg,
                     "reach_num": 1, "outcome": "retrieved", "causal_reach": 1,
                     "segment_outcome": "retrieved", "start_frame": 10 * seg,
                     "end_frame": 10 * seg + 5, "attention_score": 4.0,
                     "test_phase": "Pillar_Training", "phase_group": "Training",
                     "session_flag": None, "session_flag_reason": None,
                     "session_flag_by": None, "session_flag_at": None,
                     "extended_features": "{}"})
    return pd.DataFrame(rows)


def _video_sessions():
    return pd.DataFrame([
        {"video_name": REACHED, "subject_id": SID, "session_date": DAY, "tray_type": "P",
         "run_number": 1, "n_segments": 20, "n_reaches": 2, "attention_score": 3.0,
         "attention_segments": 20, "extractor_version": "9.9.9", "session_flag": None,
         "session_flag_reason": None, "session_flag_by": None, "session_flag_at": None,
         "source_file": REACHED + "_features.json", "imported_at": "x",
         "total_frames": 6000, "frame_rate": 100}])


def _video_pellets():
    return pd.DataFrame([
        {"video_name": REACHED, "segment_num": s, "subject_id": SID, "session_date": DAY,
         "tray_type": "P", "run_number": 1,
         "outcome": "retrieved" if s <= 2 else "untouched"} for s in range(1, 21)])


def _hand_scores():
    """Five trays hand scored; only the first has a video."""
    rows = []
    trays = ((SID, DAY, "P", 1, 20, "Pillar_Training", "Training"),
             (SID, DAY, "P", 2, 20, "Pillar_Training", "Training"),
             (SID, LATER, "E", 1, 20, "Rehab_Easy", "Rehab"),
             (OTHER, LATER, "P", 1, 20, "Rehab_Easy", "Rehab"),
             (OTHER, LATER, "P", 2, 18, "Rehab_Easy", "Rehab"))
    for sid, day, tt, tn, n, phase, group in trays:
        for pn in range(1, n + 1):
            score = 0
            if (sid, tt, tn) == (SID, "P", 2):
                score = 2 if pn <= 3 else 1 if pn <= 8 else 0     # 3 retrieved, 5 displaced
            if (sid, tt, tn) == (SID, "E", 1):
                score = 2 if pn <= 10 else 0
            rows.append({"subject_id": sid, "session_date": day, "tray_type": tt,
                         "tray_number": tn, "pellet_number": pn, "score": score,
                         "test_phase": phase, "phase_group": group})
    return pd.DataFrame(rows)


def _build(hand=None):
    subjects = pd.DataFrame([{"subject_id": s, "sex": "F", "date_of_birth": None}
                             for s in (SID, OTHER)])
    return ox.build_cohort("PROJA_01", _reach_rows(), subjects, None,
                           _hand_scores() if hand is None else hand,
                           lambda s: {}, "lab-x", video_pellets=_video_pellets(),
                           video_sessions=_video_sessions())


def _written(tmp_path, exclusions=None, hand=None):
    df, rows = _build(hand)
    from mousedb.exporters import session_metrics
    sources = session_metrics.prepare("PROJA_01", _video_sessions(), _video_pellets(), None)
    entry, _ = ox.write_cohort(tmp_path, "PROJA_01", df, rows, exclusions=exclusions,
                               session_sources=sources)
    files = {p.name: p for p in tmp_path.rglob("*.csv")}
    read = lambda n: pd.read_csv(files[n], dtype=str, keep_default_na=False)
    return entry, read


def test_every_hand_scored_tray_has_a_session_row_and_the_reach_files_only_reaches(tmp_path):
    entry, read = _written(tmp_path)
    sessions = read("sessions_PROJA_01_analysis.csv").set_index("video_name")
    assert set(sessions.index) == {REACHED, NO_VIDEO, NO_VIDEO_EASY, NO_VIDEO_OTHER, SHORT}
    assert entry["session_rows_hand_scored_only"] == 4
    assert entry["session_rows_without_reaches"] == 0          # those are FILED trays
    for name in ("ODC_reaches_PROJA_01.csv", "reaches_PROJA_01_summary.csv",
                 "reaches_PROJA_01_analysis.csv"):
        f = read(name)
        col = "video_name" if "video_name" in f.columns else "session_video"
        assert set(f[col]) == {REACHED} and len(f) == 2, name


def test_the_row_holds_the_hand_scores_and_nothing_from_a_video(tmp_path):
    _, read = _written(tmp_path)
    s = read("sessions_PROJA_01_analysis.csv").set_index("video_name").loc[NO_VIDEO]
    # who, when, which tray, which phase
    assert s["subject_id"] == SID and s["test_date"] == DAY and s["tray_id"] == "P2"
    assert s["tray_type"] == "P" and s["test_type"] == "Pillar_Training"
    # the hand scores
    assert s["session_pellets_hand"] == "20" and s["session_retrieved_hand"] == "3"
    assert s["session_displaced_hand"] == "5" and s["session_contacted_hand"] == "8"
    assert s["session_percent_retrieved_hand"] == "15"
    assert s["session_percent_contacted_hand"] == "40"
    assert s["session_percent_retrieved_of_contacted_hand"] == "37.5"
    # nothing was measured from a video: NA, never 0
    for column in ("session_reaches_ai", "session_attention_ai", "session_pellets_ai",
                   "session_retrieved_ai", "session_displaced_ai", "session_contacted_ai",
                   "session_untouched_ai", "session_percent_retrieved_ai",
                   "session_pellets_reached_for", "session_reaches_that_decided_a_pellet",
                   "session_reaches_after_the_pellet_was_gone", "day_pillar_reaches_ai",
                   "session_duration_sec", "session_reaches_per_minute", "day_reaches_ai"):
        assert s[column] == "NA", column
    kinematics = [c for c in s.index if c.startswith(("session_median_reach_", "session_n_reach_"))]
    assert kinematics and set(s[kinematics]) == {"NA"}


def test_an_easy_tray_with_no_video_keeps_its_hand_scores(tmp_path):
    _, read = _written(tmp_path)
    s = read("sessions_PROJA_01_analysis.csv").set_index("video_name").loc[NO_VIDEO_EASY]
    assert s["tray_type"] == "E" and s["test_date"] == LATER
    assert s["session_retrieved_hand"] == "10" and s["session_percent_retrieved_hand"] == "50"
    assert s["session_reaches_ai"] == "NA" and s["session_pellets_reached_for"] == "NA"


def test_a_day_with_a_tray_that_has_no_video_is_not_complete(tmp_path):
    _, read = _written(tmp_path)
    sessions = read("sessions_PROJA_01_analysis.csv").set_index("video_name")
    assert set(sessions["day_complete"]) == {"no"}
    assert sessions.loc[REACHED, "day_reaches_ai"] == "NA"
    reaches = read("reaches_PROJA_01_analysis.csv")
    assert set(reaches["day_complete"]) == {"no"}


def test_the_filed_trays_row_reads_as_it_did_without_the_new_rows(tmp_path):
    """A tray with a video reads the same whether or not other trays got a
    hand-scored-only row."""
    hand = _hand_scores()
    only_filed = hand[(hand["subject_id"] == SID) & (hand["tray_type"] == "P")
                      & (hand["tray_number"] == 1)]
    a = _written(tmp_path / "a")[1]("sessions_PROJA_01_analysis.csv").set_index("video_name")
    b = _written(tmp_path / "b", hand=only_filed)[1](
        "sessions_PROJA_01_analysis.csv").set_index("video_name")
    assert list(b.index) == [REACHED] and len(a) == 5
    # the day's own columns do change: the day now has a tray with no video
    drop = ["entry_index"] + [c for c in a.columns if c.startswith("day_")]
    assert b.loc[REACHED, "session_duration_sec"] == "60"
    assert a.loc[REACHED].drop(drop).equals(b.loc[REACHED].drop(drop))
    assert a.loc[NO_VIDEO, "session_duration_sec"] == "NA"


def test_the_new_rows_do_not_change_how_the_other_rows_numbers_are_written():
    """A column's numbers are written together: with a decimal in it and no
    absent value, a whole number reads 674.0. A hand-scored-only row is absent
    in most columns, and must not turn every other session's 674.0 into 674."""
    import io
    from mousedb.exporters import analysis_reaches as ar
    from mousedb.exporters import analysis_sessions as asn

    def cells(series):
        buffer = io.StringIO()
        pd.DataFrame({"x": series}).to_csv(buffer, index=False)
        return buffer.getvalue().split()[1:]

    filed = pd.Series([674.0, 12.5])
    assert cells(ar.write_column("session_duration_sec", filed)) == ["674.0", "12.5"]
    with_gap = pd.Series([674.0, 12.5, float("nan")])
    rows = pd.Series([False, False, True])
    assert cells(asn._written_apart("session_duration_sec", with_gap, rows)) == [
        "674.0", "12.5", "NA"]
    # a value on the new row takes the column's form
    with_value = pd.Series([674.0, 12.5, 23.0])
    assert cells(asn._written_apart("body_weight_g", with_value, rows)) == [
        "674.0", "12.5", "23.0"]
    # a column of whole numbers stays whole
    whole = pd.Series([20.0, 18.0, 20.0])
    assert cells(asn._written_apart("pellets_hand_scored", whole, rows)) == ["20", "18", "20"]


def test_the_per_reach_files_are_byte_for_byte_what_they_were(tmp_path):
    """Hand-scored-only rows never change a per-reach file: not a value, not how
    a number is written."""
    hand = _hand_scores()
    one = hand[(hand["subject_id"] == SID) & (hand["tray_number"] == 1)
               & (hand["tray_type"] == "P")]
    # ... plus trays with no video on ANOTHER day and of another animal, so no
    # value of the reach rows' own day changes
    two = hand[((hand["subject_id"] == SID) & (hand["tray_number"] == 1))
               | (hand["subject_id"] == OTHER)]
    reach_types = _reach_rows().dtypes
    assert str(reach_types["segment_num"]) == "int64"
    texts = []
    for i, h in enumerate((one, two)):
        _written(tmp_path / str(i), hand=h)
        texts.append({p.name: p.read_bytes() for p in (tmp_path / str(i)).rglob("*.csv")
                      if not p.name.startswith("sessions_")})
    assert texts[0].keys() == texts[1].keys() and len(texts[0]) == 3
    for name in texts[0]:
        assert texts[0][name] == texts[1][name], name


def test_a_video_left_out_by_name_does_not_take_the_hand_scored_row_with_it(tmp_path):
    ex = xe.Exclusions()
    ex.drop(NO_VIDEO, "archive: test")
    ex.drop(REACHED, "archive: test")
    entry, read = _written(tmp_path, exclusions=ex)
    sessions = read("sessions_PROJA_01_analysis.csv")
    assert NO_VIDEO in set(sessions["video_name"])           # bench record: kept
    assert REACHED not in set(sessions["video_name"])        # the video: left out
    assert [r["video_name"] for r in entry["_exclusion_report"]
            if r["left_out"] != "columns"] == [REACHED]


def test_a_tray_with_other_than_20_hand_scores_has_them_blanked_on_its_row(tmp_path):
    ex = xe.Exclusions()
    ex.blank(SHORT, xe.MANUAL_FIELDS, "hand-score count: this tray has 18 pellets hand "
                                      "scored, not 20")
    _, read = _written(tmp_path, exclusions=ex)
    s = read("sessions_PROJA_01_analysis.csv").set_index("video_name")
    assert s.loc[SHORT, "session_pellets_hand"] == "NA"
    assert s.loc[SHORT, "session_percent_retrieved_hand"] == "NA"
    assert s.loc[NO_VIDEO_OTHER, "session_pellets_hand"] == "20"


def test_the_exclusion_checks_blank_a_short_hand_scored_tray_with_no_video(tmp_path):
    snap = tmp_path / "snap"
    snap.mkdir()
    _hand_scores().to_parquet(snap / "pellet_scores.parquet")
    _reach_rows().to_parquet(snap / "reach_data.parquet")
    ex = xe.compute(snap)
    assert SHORT in ex.blank_fields and "18" in ex.blank_fields[SHORT]["manual_retrieved"]
    assert NO_VIDEO not in ex.blank_fields and REACHED not in ex.blank_fields


def test_the_row_goes_when_the_video_is_filed(tmp_path):
    reach = _reach_rows()
    filed = reach.assign(video_name=NO_VIDEO, run_number=2)
    subjects = pd.DataFrame([{"subject_id": SID, "sex": "F", "date_of_birth": None}])
    hand = _hand_scores()
    df, _ = ox.build_cohort("PROJA_01", pd.concat([reach, filed], ignore_index=True), subjects,
                            None, hand[hand["subject_id"] == SID], lambda s: {}, "lab-x")
    assert NO_VIDEO not in set(df.attrs.get(ox.HAND_ONLY_ATTR) or ())
    assert set(df.attrs[ox.HAND_ONLY_ATTR]) == {NO_VIDEO_EASY}
    assert (df["video_name"] == NO_VIDEO).sum() == 2          # its reach rows, no extra row


def test_the_dictionary_says_what_such_a_row_holds(tmp_path):
    entry, _ = _written(tmp_path)
    named = {r["VariableName"]: r for r in entry["_sessions_dictionary"]}
    where = "hand scored but has no analysed video"
    assert where in named["session_reaches_ai"]["Comments"]
    assert "NA: it comes from the video" in named["session_reaches_ai"]["Comments"]
    assert "filled as on any other tray" in named["session_retrieved_hand"]["Comments"]
    assert "NA: it comes from the video" in named["session_attention_ai"]["Comments"]
