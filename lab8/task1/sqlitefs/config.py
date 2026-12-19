"""Настройки внутри контейнера. В .env к именам добавлен префикс T1_."""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    database: Path
    mountpoint: Path
    chunk_size: int
    timeout: float
    health_interval_seconds: int
    health_timeout_seconds: int
    health_retries: int
    stop_grace_seconds: int

    @classmethod
    def load(cls, env: Mapping[str, str]):
        def required(key):
            value = env.get(key, "")
            if not value.strip():
                raise ValueError(f"T1_{key} не задан")
            return value

        def path(key):
            raw = required(key)
            if raw != raw.strip():
                raise ValueError(f"T1_{key} содержит пробельные символы по краям пути")
            value = Path(raw)
            if not value.is_absolute() or value == Path("/") or ".." in value.parts:
                raise ValueError(f"T1_{key} должен быть абсолютным путём ниже / без ..")
            if value.resolve() != value:
                raise ValueError(f"T1_{key} не должен содержать символических ссылок")
            return value

        data = path("DATA_DIR")
        database = path("DB_PATH")
        mountpoint = path("MOUNTPOINT")
        if data not in database.parents or database.is_dir():
            raise ValueError("T1_DB_PATH должен указывать на файл внутри T1_DATA_DIR")
        if data.is_relative_to(mountpoint) or mountpoint.is_relative_to(data):
            raise ValueError("T1_DATA_DIR и T1_MOUNTPOINT не должны пересекаться")

        def positive_int(key, maximum=2**31 - 1):
            try:
                num = int(required(key))
            except ValueError as exc:
                raise ValueError(f"T1_{key} должен быть целым числом") from exc
            if not 1 <= num <= maximum:
                raise ValueError(f"T1_{key} должен быть в диапазоне 1…{maximum}")
            return num

        try:
            timeout = float(required("SQLITE_TIMEOUT_SECONDS"))
        except ValueError as exc:
            raise ValueError("T1_SQLITE_TIMEOUT_SECONDS должен быть числом") from exc
        # SQLite принимает время ожидания в миллисекундах как знаковый int.
        if not math.isfinite(timeout) or not 1 <= timeout * 1000 <= 2**31 - 1:
            raise ValueError("T1_SQLITE_TIMEOUT_SECONDS вне диапазона 0.001…2147483.647")
        return cls(
            database, mountpoint, positive_int("CHUNK_SIZE", 1024**2), timeout,
            positive_int("HEALTH_INTERVAL_SECONDS"),
            positive_int("HEALTH_TIMEOUT_SECONDS"),
            positive_int("HEALTH_RETRIES"),
            positive_int("STOP_GRACE_SECONDS"),
        )
