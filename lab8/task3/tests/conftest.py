import pytest


@pytest.fixture
def env(tmp_path, monkeypatch):
    values = {
        "HOT_TO_WARM_SECONDS": "5", "WARM_TO_COLD_SECONDS": "12",
        "SCAN_INTERVAL_SECONDS": "1", "COLD_RESTORE_DELAY_SECONDS": "0.5",
        "RETRY_DELAY_SECONDS": "0.01", "START_ATTEMPTS": "3",
        "MOUNT_TIMEOUT_SECONDS": "4", "S3_TIMEOUT_SECONDS": "2", "S3_RETRIES": "2",
        "SQLITE_TIMEOUT_SECONDS": "4", "S3_HOST": "minio", "S3_PORT": "9000",
        "S3_REGION": "us-east-1", "S3_BUCKET": "example",
        "S3_ACCESS_KEY": "testkey", "S3_SECRET_KEY": "testsecret",
    }
    for name in ("HOT", "WARM", "COLD", "CATALOG", "EXCHANGE"):
        values[name + "_PATH"] = str(tmp_path / name)
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    return values


@pytest.fixture
def cfg(env):
    from hybrid.config import Settings
    return Settings.from_env()
