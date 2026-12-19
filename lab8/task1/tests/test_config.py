import os
import subprocess
import sys

import pytest

from sqlitefs.config import Config


@pytest.fixture
def settings(tmp_path):
    return {
        "DATA_DIR": str(tmp_path / "data"),
        "DB_PATH": str(tmp_path / "data" / "fs.db"),
        "MOUNTPOINT": str(tmp_path / "mount"),
        "CHUNK_SIZE": "512",
        "SQLITE_TIMEOUT_SECONDS": "0.5",
        "HEALTH_INTERVAL_SECONDS": "5",
        "HEALTH_TIMEOUT_SECONDS": "2",
        "HEALTH_RETRIES": "3",
        "STOP_GRACE_SECONDS": "15",
    }


def test_use_environment(settings, tmp_path):
    config = Config.load(settings)
    assert config.database == tmp_path / "data" / "fs.db"
    assert config.mountpoint == tmp_path / "mount"
    assert config.chunk_size == 512
    assert config.timeout == 0.5


@pytest.mark.parametrize(("key", "value"), [
    ("DATA_DIR", "/data "),
    ("DB_PATH", " /data/fs.sqlite3"),
    ("MOUNTPOINT", "/mnt/sqlitefs\t"),
])
def test_reject_whitespace_around_paths(settings, key, value):
    # Compose сохраняет пробел в пути тома. Обрезка увела бы базу за его пределы.
    settings.update(DATA_DIR="/data", DB_PATH="/data/fs.sqlite3", MOUNTPOINT="/mnt/sqlitefs")
    settings[key] = value
    with pytest.raises(ValueError, match=f"T1_{key}"):
        Config.load(settings)


@pytest.mark.parametrize(("key", "value"), [
    ("CHUNK_SIZE", "0"),
    ("CHUNK_SIZE", "3.5"),
    ("CHUNK_SIZE", "1048577"),
    ("SQLITE_TIMEOUT_SECONDS", "nan"),
    ("SQLITE_TIMEOUT_SECONDS", "inf"),
    ("SQLITE_TIMEOUT_SECONDS", "0"),
    ("SQLITE_TIMEOUT_SECONDS", ""),
    ("HEALTH_INTERVAL_SECONDS", "0"),
    ("HEALTH_TIMEOUT_SECONDS", "0"),
    ("HEALTH_RETRIES", "-1"),
    ("STOP_GRACE_SECONDS", "0"),
    ("MOUNTPOINT", "/"),
    ("MOUNTPOINT", "relative"),
    ("DB_PATH", "/outside.db"),
])
def test_bad_setting_names_error(settings, key, value):
    settings[key] = value
    with pytest.raises(ValueError, match=f"T1_{key}"):
        Config.load(settings)


def test_missing_setting(settings):
    del settings["DB_PATH"]
    with pytest.raises(ValueError, match="T1_DB_PATH"):
        Config.load(settings)


@pytest.mark.parametrize("path", ["data", "data/files", ".", "alias"])
def test_overlapping_paths_rejected_before_writes(tmp_path, settings, path):
    (tmp_path / "alias").symlink_to(tmp_path / "data")
    settings["MOUNTPOINT"] = str(tmp_path / path)
    result = subprocess.run(
        [sys.executable, "-m", "sqlitefs"],
        env={**os.environ, **settings}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "T1_MOUNTPOINT" in result.stderr
    assert not (tmp_path / "data" / "fs.db").exists()


def test_healthcheck_rejects_plain_directory(tmp_path, settings):
    (tmp_path / "mount").mkdir()
    result = subprocess.run(
        [sys.executable, "-m", "sqlitefs", "--check"],
        env={**os.environ, **settings}, capture_output=True, text=True,
    )
    assert result.returncode != 0
    assert "T1_MOUNTPOINT" in result.stderr
    assert not (tmp_path / "data").exists()
