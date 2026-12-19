from pathlib import Path
import pytest

from benchmark.config import load


@pytest.fixture
def env():
    return dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
                if line.startswith("T2_"))


@pytest.mark.parametrize("name,value", [
    ("T2_COUNT", "0"), ("T2_DEMO_WARMUP", "-1"), ("T2_SIZE", "1.5"),
    ("T2_POLL_INTERVAL", "inf"), ("T2_IO_TIMEOUT", "nan"), ("T2_PORT", "65536"),
    ("T2_BLOCK", "90000000"), ("T2_DEMO_BLOCK", "2097152"),
    ("T2_BUCKET", ""), ("T2_S3FS_MOUNT", "/mnt/../tmp"), ("T2_RESULTS", "/"),
    ("T2_GOOFYS_MOUNT", "/mnt/s3fs"), ("T2_SDK_ATTEMPTS", "0"),
    ("T2_SECRET_KEY", "bad"), ("T2_HOST", "user:pass@minio"),
])
def test_bad_value(env, name, value):
    env[name] = value
    with pytest.raises(ValueError, match=name):
        load(env)


def test_disable_warmup_and_demo_distinct(env):
    env.update(T2_DEMO_WARMUP="0", T2_DEMO_COUNT="7", T2_COUNT="11")
    assert load(env).demo.warmup == 0
    assert load(env).demo.count == 7 and load(env).full.count == 11


def test_separate_run_and_archive_directories(env):
    env["T2_RUNS_HOST"] = env["T2_ARCHIVE_HOST"]
    with pytest.raises(ValueError, match="T2_RUNS_HOST"):
        load(env)


@pytest.mark.parametrize("path", [
    "/tmp/objects", "/bitnami/minio/data/../objects", "/bitnami/minio/data/objects/nested",
    "/bitnami/minio/data-other/objects",
])
def test_separate_volume_and_object_paths(env, path):
    env["T2_MINIO_PATH"] = path
    with pytest.raises(ValueError, match="T2_MINIO_PATH"):
        load(env)
