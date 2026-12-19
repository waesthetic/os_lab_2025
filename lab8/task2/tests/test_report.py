import json
from pathlib import Path

from benchmark.config import load
from benchmark.report import render


def test_replay(tmp_path):
    env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
               if line.startswith("T2_"))
    sample = dict(operation="read", expected_bytes=1000000, actual_bytes=1000000,
                  duration_ns=2000000, status="ok")
    series = dict(client="s3fs", workload="read", repeat=1,
                  samples=[sample], elapsed_ns=2000000, complete=True)
    data = dict(run_id="replay", parameters=load(env).public, mode="demo", series=[series],
                complete=False, versions={}, orders=[])
    raw = tmp_path / "raw.json"
    raw.write_text(json.dumps(data))
    for k in ("T2_ACCESS_KEY", "T2_SECRET_KEY"):
        assert k not in raw.read_text() and env[k] not in raw.read_text()
    render(raw, tmp_path)
    original = (tmp_path / "summary.md").read_text()
    assert "500.000" in original
    render(raw, tmp_path / "replay")
    rebuilt = (tmp_path / "replay" / "summary.md").read_text()
    assert rebuilt == original
    assert {p.stem for p in tmp_path.glob("*.png")} == {"mb_s", "iops", "avg_ms", "p95_ms", "p99_ms"}
