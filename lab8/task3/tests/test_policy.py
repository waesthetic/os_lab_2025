import pytest

from hybrid.config import Settings
from hybrid.policy import target


def test_thresholds(cfg):
    hot, cold = 5, 12
    assert target("HOT", hot - 0.001, cfg) == "HOT"
    assert target("HOT", hot, cfg) == "WARM"
    assert target("HOT", hot + 0.001, cfg) == "WARM"
    assert target("HOT", 1e12, cfg) == "WARM"
    assert target("WARM", cold - 0.001, cfg) == "WARM"
    assert target("WARM", cold, cfg) == "COLD"
    assert target("WARM", cold + 0.001, cfg) == "COLD"
    assert target("COLD", 1e12, cfg) == "COLD"


@pytest.mark.parametrize("name,value", [
    ("HOT_TO_WARM_SECONDS", "12"), ("HOT_TO_WARM_SECONDS", "13"),
    ("HOT_TO_WARM_SECONDS", "0"), ("WARM_TO_COLD_SECONDS", "nan"),
    ("SCAN_INTERVAL_SECONDS", "inf"), ("SCAN_INTERVAL_SECONDS", "-1"),
    ("COLD_RESTORE_DELAY_SECONDS", "-0.1"), ("S3_TIMEOUT_SECONDS", "0"),
    ("START_ATTEMPTS", "1.1"), ("S3_PORT", "65536"),
    ("S3_BUCKET", "  "), ("S3_HOST", "http://host"), ("HOT_PATH", "relative"),
    ("S3_SECRET_KEY", None), ("MOUNT_TIMEOUT_SECONDS", None),
])
def test_reject_invalid_settings_before_writing(env, monkeypatch, tmp_path, name, value):
    if value is None:
        monkeypatch.delenv(name)
    else:
        monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        Settings.from_env()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("suffix", ["", "/nested"])
def test_disjoint_directories(env, monkeypatch, tmp_path, suffix):
    monkeypatch.setenv("COLD_PATH", env["EXCHANGE_PATH"] + suffix)
    with pytest.raises(ValueError, match="COLD_PATH"):
        Settings.from_env()
    assert not list(tmp_path.iterdir())


def test_zero_restore_delay_and_sanitized_log(env, monkeypatch):
    monkeypatch.setenv("COLD_RESTORE_DELAY_SECONDS", "0")
    cfg = Settings.from_env()
    assert cfg.restore_delay == 0
    assert "testsecret" not in repr(cfg)
    assert "testkey" not in repr(cfg)


def test_directory_aliases_are_rejected(env, monkeypatch, tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path / "HOT", target_is_directory=True)
    monkeypatch.setenv("COLD_PATH", str(alias / "archive"))
    with pytest.raises(ValueError, match="COLD_PATH"):
        Settings.from_env()
    assert not (tmp_path / "HOT").exists()


def test_s3_credentials_with_punctuation_hidden_in_logs(env, monkeypatch):
    monkeypatch.setenv("S3_ACCESS_KEY", "demo-user")
    monkeypatch.setenv("S3_SECRET_KEY", "not/a+real=key!")
    cfg = Settings.from_env()
    assert "demo-user" not in repr(cfg)
    assert "not/a+real=key!" not in repr(cfg)
