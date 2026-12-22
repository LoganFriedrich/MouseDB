"""The quick paths through the per-cell steps give exactly what the slow ones gave.

WHY: writing one cohort's files spent about three quarters of its time asking,
cell by cell and character by character in Python, questions whose answer for
nearly every cell is "nothing to do": is there anything in this value a CSV
reader would trip on (csv_safety), is this cell empty (missing.fill). The
nightly export ran past its time limit on it. Both now ask the question once
per DISTINCT value, and csv_safety first asks the regular-expression engine
whether there is anything to change at all.

A quicker path is only acceptable if not one byte of any export changes. So
the previous implementations are kept here, word for word, as the reference,
and the current ones are compared with them on every kind of value an export
cell can hold and on a large number of generated ones.
"""
import random

import numpy as np
import pandas as pd
import pytest

from mousedb.exporters import csv_safety, missing


# ------------------------------------------------ the previous implementations

def _reference_safe_cell(value, allow_comma=False):
    if value is None:
        return ""
    text = str(value)
    for char, plain in csv_safety.ASCII_FOR.items():
        if char in text:
            text = text.replace(char, plain)
    if any(ord(c) > 126 or ord(c) < 32 for c in text):
        text = "".join(c if 32 <= ord(c) <= 126 else " " for c in text)
    text = text.replace('"', "'")
    if not allow_comma:
        text = text.replace(",", csv_safety.COMMA_REPLACEMENT)
    while "  " in text:
        text = text.replace("  ", " ")
    text = text.strip()
    if text[:1] in csv_safety.FORMULA_STARTS or (text[:1] == "-"
                                                 and not csv_safety._is_number(text)):
        text = "'" + text
    return text


def _reference_substitutions(frame, allow_comma=False):
    changed = {}
    for column in frame.columns:
        series = frame[column]
        if series.dtype != object:
            continue
        text = series.dropna().astype(str)
        if text.empty:
            continue
        reasons = []
        if not allow_comma and text.str.contains(",", regex=False).any():
            reasons.append("commas in this column's values were replaced with "
                           "semicolons so that the file cannot be split wrongly "
                           "by a reader that splits on commas")
        if text.str.contains('"', regex=False).any():
            reasons.append("double quotes were replaced with single quotes")
        if text.str.contains(r"[\n\r\t]", regex=True).any():
            reasons.append("line breaks and tabs within values were replaced "
                           "with single spaces")
        if text.map(lambda v: any(ord(c) > 126 for c in v)).any():
            reasons.append("characters outside plain ASCII were replaced with "
                           "their ASCII equivalent")
        if reasons:
            changed[column] = reasons
    return changed


def _reference_fill(series, reason):
    out = series.astype("object").where(~series.map(missing.is_blank), reason)
    return out.astype("object")


# --------------------------------------------------------------- the values

HAND_PICKED = [
    None, "", " ", "  ", "a", "plain words", " leading", "trailing ", "two  spaces",
    "a,b", 'say "hi"', "line\nbreak", "tab\there", "cr\rhere", "\x1fcontrol", "del\x7f",
    "=SUM(A1)", "+1", "@x", "-", "-5", "-5.25", "-1e-3", "-abc", "- 5", "-inf", "-nan",
    "5", "5.0", "1e9", "nan", "NaN", "None", "0", "3.638133375394476",
    "\u00b5m", "\u03bcm", "45\u00b0", "\u00b12", "3\u00d74", "a\u2013b", "a\u2014b",
    "\u2018q\u2019", "\u201cq\u201d", "wait\u2026", "a\u00a0b", "\u2192", "\u2190",
    "\u2264", "\u2265", "mm\u00b2", "mm\u00b3", "caf\u00e9", "\u4e2d\u6587", "\u2013lead",
    " \u00a0 ", "a ,b", ",", '"', "';", "~", "a\x00b", "\ufeffbom",
    0, 1, -1, 2.5, -2.5, 1e20, -1e-20, float("nan"), float("inf"), float("-inf"),
    True, False, np.int64(7), np.float64(-0.5), np.float64("nan"),
    pd.Timestamp("2025-07-10"), pd.NaT,
]

ALPHABET = ("abcXYZ019 ._-+=@,;\"'\n\t\r"
            "\u00b5\u00b0\u00b1\u2013\u2026\u00a0\u00e9\u4e2d\x7f\x01")


def _generated(n=20000, seed=20261221):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        kind = rng.random()
        if kind < 0.25:
            out.append(repr(rng.uniform(-1000, 1000)))
        elif kind < 0.35:
            out.append(str(rng.randint(-50, 50)))
        else:
            out.append("".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 9))))
    return out


@pytest.mark.parametrize("allow_comma", [False, True])
def test_safe_cell_is_unchanged_for_every_kind_of_value(allow_comma):
    for value in HAND_PICKED + _generated():
        assert csv_safety.safe_cell(value, allow_comma) == _reference_safe_cell(
            value, allow_comma), repr(value)


def test_a_value_the_quick_path_returns_is_the_very_same_text():
    """What needs no change comes back as it went in -- and is safe."""
    for value in ("retrieved", "12", "12.5", "-12.5", "CNT_05_01", "a b"):
        assert csv_safety.safe_cell(value) == value
        assert csv_safety.unsafe(value) == ()


def _frames():
    values = HAND_PICKED + _generated(3000, seed=7)
    rng = random.Random(11)
    frames = []
    for width in (1, 4, 9):
        data = {"c%d" % i: [rng.choice(values) for _ in range(400)] for i in range(width)}
        frames.append(pd.DataFrame(data, dtype=object))
    # Columns of one plain type, an all-empty column, and a numeric dtype.
    frames.append(pd.DataFrame({
        "words": pd.Series(["retrieved", "missed", None, "displaced, far"] * 25, dtype=object),
        "numbers_as_text": pd.Series(["1", "2.5", "-3", ""] * 25, dtype=object),
        "floats_in_object": pd.Series([1.5, -2.0, float("nan"), 3] * 25, dtype=object),
        "all_none": pd.Series([None] * 100, dtype=object),
        "real_floats": pd.Series([1.5, -2.0, float("nan"), 3.0] * 25),
        "ints": pd.Series([1, 2, 3, 4] * 25),
    }))
    frames.append(pd.DataFrame({"a": pd.Series([], dtype=object)}))
    return frames


@pytest.mark.parametrize("allow_comma", [False, True])
def test_the_report_of_what_was_changed_is_unchanged(allow_comma):
    for frame in _frames():
        assert csv_safety.substitutions(frame, allow_comma) == _reference_substitutions(
            frame, allow_comma)


def test_a_frame_made_safe_is_unchanged_and_writes_the_same_bytes():
    for frame in _frames():
        got, changes = csv_safety.make_frame_safe(frame)
        assert changes == _reference_substitutions(frame)
        for column in frame.columns:
            if frame[column].dtype == object:
                want = [_reference_safe_cell(v) for v in frame[column]]
                assert list(got[column]) == want, column
        expected = frame.copy()
        for column in expected.columns:
            if expected[column].dtype == object:
                expected[column] = [_reference_safe_cell(v) for v in expected[column]]
        assert got.to_csv(index=False) == expected.to_csv(index=False)


def test_a_column_of_values_that_cannot_be_hashed_is_still_reported():
    frame = pd.DataFrame({"x": pd.Series([["a,b"], ["c"]], dtype=object)})
    assert csv_safety.substitutions(frame) == _reference_substitutions(frame)


def _series_for_fill():
    values = HAND_PICKED + ["   ", "\t", "\n", "Not recorded", pd.NA]
    rng = random.Random(3)
    yield pd.Series([rng.choice(values) for _ in range(2000)], dtype=object)
    yield pd.Series([1.5, float("nan"), 3.0, None] * 10)
    yield pd.Series([1, 2, 3] * 10)
    yield pd.Series(pd.array([1, None, 3] * 10, dtype="Int64"))
    yield pd.Series(["", " ", "x", None] * 10, dtype=object)
    yield pd.Series([], dtype=object)
    yield pd.Series([None, None], dtype=object)
    yield pd.Series(pd.to_datetime(["2025-07-10", None, "2025-07-11"]))


def test_fill_is_unchanged_for_every_kind_of_column():
    for series in _series_for_fill():
        got = missing.fill(series, missing.NOT_RECORDED)
        want = _reference_fill(series, missing.NOT_RECORDED)
        assert got.dtype == want.dtype
        assert [repr(v) for v in got] == [repr(v) for v in want], series.dtype
        assert list(missing.blank_mask(series)) == list(series.map(missing.is_blank))


def test_fill_still_works_when_the_values_cannot_be_hashed():
    series = pd.Series([["a"], None, ""], dtype=object)
    assert list(missing.blank_mask(series)) == [False, True, True]
