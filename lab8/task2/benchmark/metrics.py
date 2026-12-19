"""Метрики логических операций, объединённых по паре клиент / серия."""
from __future__ import annotations

from math import ceil
from statistics import mean


def percentile(values: list[float], p: float) -> float | None:
    if not 0 < p <= 1:
        raise ValueError("p должен находиться в интервале (0, 1]")
    return sorted(values)[ceil(p * len(values)) - 1] if values else None


def summarize(samples: list[dict], elapsed_ns: int) -> dict:
    times = []
    transferred = mismatches = 0
    for s in samples:
        if s["status"] == "error":
            continue
        if s["status"] != "ok" or s["actual_bytes"] != s["expected_bytes"]:
            mismatches += 1
            continue
        times.append(s["duration_ns"] / 1e6)
        if s.get("operation") != "stat":
            transferred += s["actual_bytes"]
    seconds = elapsed_ns / 1e9
    return {
        "attempts": len(samples),
        "errors": len(samples) - len(times),
        "mismatches": mismatches,
        "successful_bytes": transferred,
        "mb_s": transferred / 1e6 / seconds if times and seconds else None,
        "iops": len(times) / seconds if times and seconds else None,
        "avg_ms": mean(times) if times else None,
        "p95_ms": percentile(times, .95),
        "p99_ms": percentile(times, .99),
    }


def aggregate(series: list[dict]) -> dict:
    return summarize(
        [sample for run in series for sample in run["samples"]],
        sum(run["elapsed_ns"] for run in series),
    )
