"""Семь нагрузок с одинаковыми данными и отдельным прогревом."""
from contextlib import nullcontext
from random import Random
from time import perf_counter_ns

CLIENTS = ("s3fs", "goofys", "boto3")
WORKLOADS = ("write", "read", "random", "small", "stat", "create", "delete")


def order(repeat):
    shift = repeat % len(CLIENTS)
    return CLIENTS[shift:] + CLIENTS[:shift]


def _measure(workload, key, offset, expected, operation):
    sample = dict(operation=workload, key=key, expected_bytes=len(expected),
                  actual_bytes=0, status="ok", error=None)
    if offset is not None:
        sample["offset"] = offset
    start = perf_counter_ns()
    try:
        value = operation()
    except Exception as error:
        sample["duration_ns"] = perf_counter_ns() - start
        sample.update(status="error", error=type(error).__name__)
        return sample

    sample["duration_ns"] = perf_counter_ns() - start
    if workload == "stat":
        sample["actual_bytes"] = value
    elif workload in ("read", "random"):
        sample["actual_bytes"] = len(value)
        if value != expected:
            sample.update(status="mismatch", error="content")
    else:
        sample["actual_bytes"] = len(expected)
    if sample["actual_bytes"] != len(expected):
        sample.update(status="mismatch", error="length")
    return sample


def _check_writes(check, name, objects, samples):
    for sample in samples:
        if sample["status"] != "ok":
            continue
        key = sample["key"]
        try:
            if name == "delete":
                try:
                    check.stat(key)
                except (FileNotFoundError, KeyError):
                    continue
                sample.update(status="mismatch", error="still_exists")
            else:
                value = check.read(key)
                sample["actual_bytes"] = len(value)
                if value != objects[key]:
                    sample.update(status="mismatch", error="content")
        except Exception as error:
            sample.update(status="error", error=type(error).__name__)


def _pass(client, check, name, cfg, prefix, count, size, samples, errors):
    rng = Random(cfg.seed)
    random_read = name == "random"
    keys = [f"{prefix}-{i}" for i in range(1 if random_read else count)]
    objects = {key: rng.randbytes(size) for key in keys}
    offsets = [rng.randrange(size // cfg.block) * cfg.block for _ in range(count)] if random_read else []
    # Префикс уникален для запуска, клиента, повтора, серии и прогрева.
    created = set()
    try:
        if name in ("read", "random", "stat", "delete"):
            for key, data in objects.items():
                client.put(key, data)
                created.add(key)
        with client.reader(keys[0]) if random_read else nullcontext() as reader:
            for i in range(count):
                key = keys[0] if random_read else keys[i]
                expected = objects[key]
                offset = None
                if random_read:
                    offset = offsets[i]
                    expected = expected[offset:offset + cfg.block]
                    op = lambda: reader.read_at(offset, cfg.block)
                elif name in ("read", "stat", "delete"):
                    method = getattr(client, name)
                    op = lambda: method(key)
                else:
                    op = lambda: client.put(key, expected)
                sample = _measure(name, key, offset, expected, op)
                samples.append(sample)
                if name in ("create", "write", "small") and sample["status"] == "ok":
                    created.add(key)
        if name in ("create", "write", "small", "delete"):
            _check_writes(check, name, objects, samples)
            if name == "delete":
                created.difference_update(s["key"] for s in samples if s["status"] == "ok")
    except Exception as error:
        errors.append("setup/reader: " + type(error).__name__)
    finally:
        for key in sorted(created):
            try:
                check.delete(key)
            except Exception as error:
                errors.append("cleanup: " + type(error).__name__)


def run_series(client, workload: str, settings, prefix: str, *, verifier=None) -> dict:
    cfg = settings
    count, size = {
        "write": (cfg.count, cfg.size), "read": (cfg.count, cfg.size),
        "random": (cfg.reads, cfg.random_size), "small": (cfg.small_count, cfg.small_size),
        "stat": (cfg.meta_count, cfg.small_size), "create": (cfg.meta_count, 0),
        "delete": (cfg.meta_count, 0),
    }[workload]
    samples, warmup, errors = [], [], []
    check = verifier if verifier is not None else client
    if cfg.warmup:
        _pass(client, check, workload, cfg, prefix + "-warm", cfg.warmup, size, warmup, errors)
    if not errors and all(s["status"] == "ok" for s in warmup):
        _pass(client, check, workload, cfg, prefix, count, size, samples, errors)
    complete = not errors and len(samples) == count and all(s["status"] == "ok" for s in samples)
    return dict(workload=workload, samples=samples, warmup=warmup, errors=errors,
                elapsed_ns=sum(s["duration_ns"] for s in samples), complete=complete)
