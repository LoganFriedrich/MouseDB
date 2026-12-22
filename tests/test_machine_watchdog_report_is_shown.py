"""A machine watchdog's report beside the health report shows on the status screen.

The watchdog is a lab's own script, not part of this tool. It writes a report in
the health report's shape; the screen shows each thing it found, says so when the
watchdog itself has gone silent, and says nothing when a lab has no watchdog.
"""
import datetime
import json

from mousedb import data_status

NOW = datetime.datetime(2026, 1, 10, 9, 0, 0)


def _write(tmp_path, **report):
    path = tmp_path / data_status.WATCHDOG_REPORT_NAME
    base = {"checked_at": "2026-01-10T08:53:00", "failing": False, "detail": [], "alarms": []}
    base.update(report)
    path.write_text(json.dumps(base), encoding="utf-8")
    return path


def test_a_lab_without_a_watchdog_gets_no_line(tmp_path):
    assert data_status.watchdog_problems(tmp_path / "absent.json", now=NOW) == []


def test_a_fresh_report_with_nothing_wrong_gets_no_line(tmp_path):
    assert data_status.watchdog_problems(_write(tmp_path), now=NOW) == []


def test_each_alarm_is_one_line(tmp_path):
    path = _write(tmp_path, failing=True, alarms=[
        {"key": "status:PC_A", "text": "PC_A has reported nothing since 2026-01-10 02:10",
         "evidence": "PC_A.json"},
        {"key": "space:C:", "text": "Drive C: has 12 GB free"}])
    lines = data_status.watchdog_problems(path, now=NOW)
    assert lines == ["machine watchdog: PC_A has reported nothing since 2026-01-10 02:10",
                     "machine watchdog: Drive C: has 12 GB free"]


def test_many_alarms_are_cut_short_and_counted(tmp_path):
    path = _write(tmp_path, failing=True,
                  alarms=[{"text": "fault %d" % i} for i in range(8)])
    lines = data_status.watchdog_problems(path, now=NOW)
    assert len(lines) == data_status.WATCHDOG_LINES_SHOWN + 1
    assert "and 3 more" in lines[-1]


def test_the_watchdogs_own_channel_being_down_is_shown(tmp_path):
    path = _write(tmp_path, failing=True, alarms=[], detail=[
        "Lab watchdog: its alarm channel is down since 2026-01-10T08:00:00 | clone | push failed"])
    lines = data_status.watchdog_problems(path, now=NOW)
    assert len(lines) == 1 and "alarm channel is down" in lines[0]


def test_a_silent_watchdog_is_called_out(tmp_path):
    """Silence must never read as 'everything is fine'."""
    path = _write(tmp_path, checked_at="2026-01-10T05:00:00")
    lines = data_status.watchdog_problems(path, now=NOW)
    assert len(lines) == 1 and "nothing is currently watching the machines" in lines[0]


def test_an_unreadable_report_is_itself_a_line(tmp_path):
    path = tmp_path / data_status.WATCHDOG_REPORT_NAME
    path.write_text("{ not json", encoding="utf-8")
    lines = data_status.watchdog_problems(path, now=NOW)
    assert len(lines) == 1 and "could not be read" in lines[0]


def test_a_report_written_with_a_byte_order_mark_is_read(tmp_path):
    path = tmp_path / data_status.WATCHDOG_REPORT_NAME
    path.write_text(json.dumps({"checked_at": "2026-01-10T08:53:00", "failing": True,
                                "alarms": [{"text": "fault"}]}), encoding="utf-8-sig")
    assert data_status.watchdog_problems(path, now=NOW) == ["machine watchdog: fault"]
