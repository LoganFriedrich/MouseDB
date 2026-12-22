"""A pellet a person said was not filmed counts nowhere: no pellet row, no reach row."""
from pathlib import Path

from mousedb import import_reaches as ir

DATA = {"video_name": "20250101_ABC0101_P1", "segments": [
    {"segment_num": 1, "outcome": "no_pellet", "reaches": [{"reach_id": 1}]},
    {"segment_num": 2, "outcome": "retrieved", "reaches": [{"reach_id": 2}]}]}


def test_unfilmed_pellets_are_not_imported(tmp_path):
    rows = ir.pellet_rows(DATA, DATA["video_name"], "ABC_01_01", "now", "f.json")
    assert [r["segment_num"] for r in rows] == [2]
    _, reaches = ir.flatten(Path(tmp_path / "20250101_ABC0101_P1_features.json"), "ABC_01_01",
                            "now", data=DATA)
    assert [r["segment_num"] for r in reaches] == [2]
