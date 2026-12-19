"""Один автономный прогон бенчмарка."""
import argparse
import fcntl
import json
import platform
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime, timezone
from importlib.metadata import version
from uuid import uuid4

from .clients import FileClient, S3Client
from .config import load
from .report import render
from .runtime import check, probe, sdk
from .workloads import WORKLOADS, order, run_series


def save(raw, data):
    temporary = raw.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    temporary.replace(raw)


def measure(cfg, exp, data, raw):
    if not check(cfg):
        raise RuntimeError("Стенд не готов. Проверьте монтирования FUSE.")
    with sdk(cfg) as s3:
        probe(cfg, S3Client(s3, cfg.bucket))
    for repeat, names in enumerate(data["orders"], start=1):
        for workload in WORKLOADS:
            for name in names:
                if not check(cfg):
                    raise RuntimeError("Потеряно монтирование FUSE")
                prefix = f'{data["run_id"]}-{name}-{repeat}-{workload}'
                with sdk(cfg) as s3:
                    verifier = S3Client(s3, cfg.bucket)
                    adapter = nullcontext(verifier) if name == "boto3" else FileClient(cfg.mounts[name])
                    with adapter as client:
                        result = run_series(client, workload, exp, prefix, verifier=verifier)
                data["series"].append(dict(result, repeat=repeat, client=name))
                ok = result["complete"]
                print(repeat, workload, name, "OK" if ok else "ОШИБКА", flush=True)
                if not ok:
                    save(raw, data)
        save(raw, data)
    data["complete"] = all(s["complete"] for s in data["series"]) and check(cfg)


def run(cfg, demo):
    mode, exp = ("demo", cfg.demo) if demo else ("full", cfg.full)
    run_id = datetime.now(timezone.utc).strftime(f"{mode}-%Y%m%dT%H%M%SZ-") + uuid4().hex
    output = cfg.results / run_id
    output.mkdir(parents=True)
    raw = output / "raw.json"
    versions = {pkg: version(pkg) for pkg in ("boto3", "botocore", "matplotlib", "numpy")}
    versions.update(python=platform.python_version(), system=platform.platform())
    data = dict(run_id=run_id, mode=mode, parameters=cfg.public, workload=asdict(exp),
                orders=[order(i) for i in range(exp.repeats)], versions=versions,
                series=[], complete=False, errors=[],
                units=dict(duration="ns", latency="ms", throughput="MB/s (10^6 B/s)", iops="ops/s"))
    print(f"Результаты: {output}", flush=True)
    try:
        measure(cfg, exp, data, raw)
    except (Exception, KeyboardInterrupt) as error:
        detail = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        data["errors"].append(detail)
        print(f"Опыт прерван: {detail}")
    finally:
        save(raw, data)
    if data["series"]:
        render(raw, output)
    return 0 if data["complete"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="короткий прогон")
    args = parser.parse_args()
    cfg = load()
    with open("/run/benchmark.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("В этом контейнере уже выполняется опыт")
        return run(cfg, args.demo)


if __name__ == "__main__":
    raise SystemExit(main())
