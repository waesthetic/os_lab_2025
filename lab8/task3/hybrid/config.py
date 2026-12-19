"""Проверка всех настроек до создания каталога и монтирования."""
import math
import os
import re
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path


def required(name: str) -> str:
    value = os.environ.get(name)
    if not value or value.strip() != value:
        raise ValueError(f"{name}: требуется значение без пробелов по краям")
    return value


def seconds(name: str, *, allow_zero=False) -> float:
    raw = required(name)
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name}: требуется число секунд") from None
    if not math.isfinite(value) or value < 0 or value > 2**31 - 1 or (not value and not allow_zero):
        raise ValueError(f"{name}: недопустимое время")
    return value


def positive(name: str, maximum=2**31 - 1) -> int:
    raw = required(name)
    if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= maximum:
        raise ValueError(f"{name}: требуется целое число от 1 до {maximum}")
    return int(raw)


def validated(name: str, pattern: str) -> str:
    value = required(name)
    if not re.fullmatch(pattern, value):
        raise ValueError(f"{name}: неверный формат")
    return value


def directories() -> dict[str, Path]:
    paths = {}
    for key in ("hot", "warm", "cold", "catalog", "exchange"):
        name = key.upper() + "_PATH"
        path = Path(required(name))
        if not path.is_absolute() or path == Path("/") or ".." in path.parts:
            raise ValueError(f"{name}: укажите абсолютный путь к отдельному каталогу")
        # realpath без strict допускает ещё не созданные каталоги и отключённый FUSE.
        if Path(os.path.realpath(path)) != path:
            raise ValueError(f"{name}: символические ссылки в пути запрещены")
        paths[key] = path
    for a, b in combinations(paths, 2):
        if paths[a].is_relative_to(paths[b]) or paths[b].is_relative_to(paths[a]):
            raise ValueError(f"{a.upper()}_PATH и {b.upper()}_PATH пересекаются")
    return paths


@dataclass(frozen=True)
class Settings:
    hot: Path
    warm: Path
    cold: Path
    catalog: Path
    exchange: Path
    hot_seconds: float
    cold_seconds: float
    scan: float
    restore_delay: float
    retry_delay: float
    attempts: int
    mount_timeout: float
    sqlite_timeout: float
    s3_timeout: int
    s3_retries: int
    endpoint: str
    bucket: str
    region: str
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)

    @classmethod
    def from_env(cls) -> "Settings":
        hot = seconds("HOT_TO_WARM_SECONDS")
        cold = seconds("WARM_TO_COLD_SECONDS")
        if hot >= cold:
            raise ValueError("HOT_TO_WARM_SECONDS должен быть меньше WARM_TO_COLD_SECONDS")
        host = validated("S3_HOST", r"[a-zA-Z0-9][a-zA-Z0-9.-]*")
        port = positive("S3_PORT", 65535)
        return cls(
            **directories(),
            hot_seconds=hot, cold_seconds=cold, scan=seconds("SCAN_INTERVAL_SECONDS"),
            restore_delay=seconds("COLD_RESTORE_DELAY_SECONDS", allow_zero=True),
            retry_delay=seconds("RETRY_DELAY_SECONDS"), attempts=positive("START_ATTEMPTS"),
            mount_timeout=seconds("MOUNT_TIMEOUT_SECONDS"),
            sqlite_timeout=seconds("SQLITE_TIMEOUT_SECONDS"),
            s3_timeout=positive("S3_TIMEOUT_SECONDS"), s3_retries=positive("S3_RETRIES"),
            endpoint=f"http://{host}:{port}",
            bucket=validated("S3_BUCKET", r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]"),
            region=validated("S3_REGION", r"[a-z0-9-]+"),
            access_key=validated("S3_ACCESS_KEY", r"[A-Za-z0-9._-]{3,}"),
            secret_key=validated("S3_SECRET_KEY", r"[!-~]{8,}"),
        )
