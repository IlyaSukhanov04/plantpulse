import pytest

from plantpulse.historian import DeadbandFilter, Historian
from plantpulse.historian.trend import auto_resolution, downsample, mark_gaps
from plantpulse.tags import Quality, TagDef, TagValue


def sample(ts, value, quality=Quality.GOOD):
    return TagValue(value, quality, ts)


# -- compression --------------------------------------------------------------


def test_small_changes_are_not_stored():
    f = DeadbandFilter(1.0)
    assert f.offer(sample(0, 10)) == [sample(0, 10)]
    assert f.offer(sample(1, 10.9)) == []
    assert f.offer(sample(2, 9.1)) == []


def test_break_also_stores_the_last_quiet_sample():
    f = DeadbandFilter(1.0)
    f.offer(sample(0, 10))
    f.offer(sample(30, 10.2))
    assert f.offer(sample(31, 15)) == [sample(30, 10.2), sample(31, 15)]


def test_slow_creep_is_not_lost():
    """The band is around the stored value, so drift adds up until it breaks out."""
    f = DeadbandFilter(1.0)
    kept = [s for i in range(101) for s in f.offer(sample(i / 10, i * 0.1))]
    assert kept[-1].value == pytest.approx(10, abs=1.0)
    assert len(kept) < 25


def test_heartbeat_and_quality_change_force_a_write():
    f = DeadbandFilter(1.0, heartbeat=60)
    f.offer(sample(0, 10))
    assert f.offer(sample(59, 10)) == []
    assert f.offer(sample(60, 10)) == [sample(60, 10)]
    assert f.offer(sample(61, 10, Quality.UNCERTAIN))


# -- downsampling -------------------------------------------------------------


def test_average_is_weighted_by_time_held():
    # 10 for nine seconds, then a burst of samples at 20 in the last second.
    burst = [(9 + i / 10, 20.0) for i in range(10)]
    (point,) = downsample([(0, 10.0), *burst], 0, 10, 10)
    assert point.avg == pytest.approx(11)
    assert (point.min, point.max, point.last) == (10, 20, 20)


def test_quiet_buckets_carry_the_last_value():
    points = downsample([(0, 5.0), (25, 7.0)], 0, 40, 10)
    assert [p.ts for p in points] == [0, 10, 20, 30]
    assert [p.last for p in points] == [5, 5, 7, 7]
    assert points[2].avg == pytest.approx(6)


def test_value_in_force_at_the_start_comes_from_earlier_samples():
    points = downsample([(-5, 3.0)], 0, 10, 10)
    assert [p.avg for p in points] == [3]


def test_nothing_is_drawn_before_the_first_sample():
    points = downsample([(25, 7.0)], 0, 40, 10)
    assert [p.ts for p in points] == [20, 30]
    assert points[0].avg == 7


def test_recording_gap_leaves_a_hole():
    samples = mark_gaps([(0, 5.0), (100, 6.0)], end=110, max_hold=20)
    points = downsample(samples, 0, 110, 10)
    assert [p.ts for p in points] == [0, 10, 100]


@pytest.mark.parametrize(
    "window, expected", [(60, "1s"), (300, "1s"), (900, "5s"), (3600, "15s"), (86400, "5m")]
)
def test_auto_resolution(window, expected):
    assert auto_resolution(window) == expected


# -- storage ------------------------------------------------------------------

DEFS = [TagDef("A", "", "", 0, 100, 1.0), TagDef("B", "", "", 0, 100, 1.0)]


@pytest.fixture
def historian(tmp_path):
    h = Historian(str(tmp_path / "h.db"), DEFS)
    yield h
    h.close()


def test_records_and_reads_back(historian):
    for ts in range(100):
        historian.record({"A": sample(ts, 50 if ts < 50 else 80)}, ts)
    rows = historian.raw("A", 0, 100)
    assert [(r["ts"], r["value"]) for r in rows] == [(0, 50), (49, 50), (50, 80)]
    assert historian.raw("B", 0, 100) == []
    stats = historian.stats()
    assert (stats["rows"], stats["offered"], stats["stored"]) == (3, 100, 3)
    assert stats["compression_ratio"] == 33.3


def test_trend_uses_the_requested_resolution(historian):
    for ts in range(120):
        historian.record({"A": sample(ts, float(ts))}, ts)
    resolution, points = historian.trend("A", 0, 120, "1m")
    assert resolution == "1m"
    assert [p.ts for p in points] == [0, 60]
    assert points[1].avg == pytest.approx(89.5, abs=1)


def test_data_survives_reopening(historian, tmp_path):
    historian.record({"A": sample(1, 42)}, 1)
    historian.log_audit(1, "OP1", "rest", "write", "A", old_value=1, new_value=42)
    historian.close()
    reopened = Historian(historian.path, DEFS)
    assert reopened.last_sample_ts() == 1
    assert reopened.audit_log()[0]["new_value"] == "42"
    reopened.close()
    # The fixture closes its handle again, which must be harmless.
    historian.__init__(historian.path, DEFS)


def test_prune_only_touches_samples(historian):
    historian.record({"A": sample(1, 1)}, 1)
    historian.record({"A": sample(100, 50)}, 100)
    historian.log_audit(1, "OP1", "rest", "write", "A")
    assert historian.prune(before=50) == 1
    assert historian.last_sample_ts() == 100
    assert len(historian.audit_log()) == 1
