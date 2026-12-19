from benchmark.metrics import aggregate, percentile, summarize


def sample(size=1_000_000, ms=1):
    return dict(duration_ns=ms * 1_000_000, expected_bytes=size, actual_bytes=size, status="ok")


def test_nearest_rank():
    assert percentile(list(range(1, 101)), .95) == 95
    assert percentile(list(range(100, 0, -1)), .99) == 99
    assert percentile([3, 5, 1], .5) == 3
    assert percentile([], .99) is None


def test_short_read():
    short = dict(sample(4096), actual_bytes=4095)
    summary = summarize([short], 100_000_000)
    assert summary["errors"] == 1
    assert summary["successful_bytes"] == 0
    assert summary["mismatches"] == 1
    assert all(summary[k] is None for k in ("mb_s", "iops", "avg_ms", "p95_ms", "p99_ms"))


def test_rates_include_failed_time():
    bad = dict(sample(ms=1500), status="error")
    s = summarize([sample(), bad, sample(ms=3)], 2_000_000_000)
    assert s["mb_s"] == s["iops"] == 1
    assert s["attempts"] == 3 and s["errors"] == 1 and s["mismatches"] == 0
    assert s["avg_ms"] == 2 and s["p99_ms"] == 3


def test_stat_is_not_a_transfer():
    assert summarize([dict(sample(), operation="stat")], 100_000_000)["successful_bytes"] == 0


def test_pooled_observations_and_total_time():
    summary = aggregate([
        dict(samples=[sample(ms=7)], elapsed_ns=2_000_000_000),
        dict(samples=[sample(ms=1), sample(ms=1)], elapsed_ns=1_000_000_000),
    ])
    assert summary["mb_s"] == summary["iops"] == 1
    assert summary["avg_ms"] == 3
    assert summary["p95_ms"] == summary["p99_ms"] == 7
