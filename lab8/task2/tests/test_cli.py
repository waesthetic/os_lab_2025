import json
from dataclasses import replace
from pathlib import Path

from benchmark.__main__ import run
from benchmark.config import load


def test_incomplete_run_keeps_diagnostic_without_credentials(tmp_path):
    env = dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
               if line.startswith("T2_"))
    cfg = replace(load(env), results=tmp_path, mounts={"s3fs": tmp_path})
    assert run(cfg, demo=True) != 0
    [raw] = tmp_path.glob("*/raw.json")
    data = json.loads(raw.read_text())
    assert not data["complete"] and data["errors"]
    for k in ("T2_ACCESS_KEY", "T2_SECRET_KEY"):
        assert k not in raw.read_text() and env[k] not in raw.read_text()
