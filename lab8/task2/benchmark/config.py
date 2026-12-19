"""Все значения стенда поступают из .env через Compose."""
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Experiment:
    seed: int
    count: int
    size: int
    small_count: int
    small_size: int
    random_size: int
    block: int
    reads: int
    meta_count: int
    repeats: int
    warmup: int


@dataclass(frozen=True)
class Config:
    full: Experiment
    demo: Experiment
    endpoint: str
    bucket: str
    region: str
    mounts: dict
    results: Path
    start_timeout: int
    stop_timeout: int
    poll_interval: float
    io_timeout: int
    sdk_attempts: int
    s3fs_retries: int
    s3fs_stat_ttl: int
    goofys_stat_ttl: int
    goofys_type_ttl: int
    public: dict
    access: str = field(repr=False)
    secret: str = field(repr=False)


def load(env=os.environ) -> Config:
    public = {}

    def text(key, pattern=r"[a-zA-Z0-9._:/-]+", private=False):
        name = "T2_" + key
        value = env.get(name, "")
        if not re.fullmatch(pattern, value):
            raise ValueError(f"{name} отсутствует или имеет неверный формат")
        if not private:
            public[name] = value
        return value

    def number(key, low=1, high=1_000_000, kind=int):
        try:
            value = kind(text(key))
            if math.isfinite(value) and low <= value <= high:
                return value
        except (ValueError, OverflowError):
            pass
        raise ValueError(f"T2_{key} должно быть в диапазоне {low}…{high}")

    def experiment(prefix):
        def n(k, *args):
            return number(prefix + k, *args)

        cap = 512 * 1024**2
        random_size = n("RANDOM_SIZE", 1, cap)
        cfg = Experiment(
            number("SEED", 0, 2**64 - 1), n("COUNT"), n("SIZE", 1, cap),
            n("SMALL_COUNT"), n("SMALL_SIZE", 1, cap), random_size,
            n("BLOCK", 1, random_size), n("READS"), n("META_COUNT"),
            n("REPEATS", 1, 100), n("WARMUP", 0),
        )
        if max(cfg.count, cfg.warmup) * cfg.size > cap:
            raise ValueError(f"T2_{prefix}SIZE × число объектов превышает 512 МиБ")
        if max(cfg.small_count, cfg.meta_count, cfg.warmup) * cfg.small_size > cap:
            raise ValueError(f"T2_{prefix}SMALL_SIZE × число объектов превышает 512 МиБ")
        return cfg

    for key in ("PROJECT", "GO_IMAGE", "MINIO_IMAGE", "PYTHON_IMAGE", "GOOFYS_VERSION", "S3FS_VERSION"):
        text(key)
    for key in ("HEALTH_INTERVAL", "HEALTH_TIMEOUT", "HEALTH_RETRIES"):
        number(key)
    volume = text("MINIO_VOLUME", r"/bitnami/minio/[\w-]+")
    text("MINIO_PATH", re.escape(volume) + r"/[\w-]+")
    text("ARCHIVE", r"/app/[\w-]+")
    if text("RUNS_HOST", r"\./[\w-]+") == text("ARCHIVE_HOST", r"\./[\w-]+"):
        raise ValueError("T2_RUNS_HOST совпадает с T2_ARCHIVE_HOST")
    mounts = {client: Path(text(client.upper() + "_MOUNT", r"/mnt/[\w-]+"))
              for client in ("s3fs", "goofys")}
    if mounts["s3fs"] == mounts["goofys"]:
        raise ValueError("T2_GOOFYS_MOUNT совпадает с T2_S3FS_MOUNT")
    host = text("HOST", r"[a-z0-9][a-z0-9-]*")
    port = number("PORT", 1, 65535)
    return Config(
        full=experiment(""), demo=experiment("DEMO_"),
        endpoint=f"http://{host}:{port}", bucket=text("BUCKET", r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]"),
        region=text("REGION", r"[a-z0-9-]+"), mounts=mounts,
        results=Path(text("RESULTS", r"/data/[\w-]+")),
        start_timeout=number("START_TIMEOUT"), stop_timeout=number("STOP_TIMEOUT"),
        poll_interval=number("POLL_INTERVAL", .001, 3600, float),
        io_timeout=number("IO_TIMEOUT"), sdk_attempts=number("SDK_ATTEMPTS", 1, 100),
        s3fs_retries=number("S3FS_RETRIES", 1, 100), s3fs_stat_ttl=number("S3FS_STAT_TTL", 0),
        goofys_stat_ttl=number("GOOFYS_STAT_TTL", 0), goofys_type_ttl=number("GOOFYS_TYPE_TTL", 0),
        public=public, access=text("ACCESS_KEY", r"[a-zA-Z0-9_-]{3,64}", True),
        secret=text("SECRET_KEY", r"[a-zA-Z0-9._+=/-]{8,128}", True),
    )
