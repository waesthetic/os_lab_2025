from pathlib import Path
from types import SimpleNamespace
import pytest

from benchmark.runtime import probe


def test_probe_must_be_visible_through_sdk(tmp_path):
    cfg = SimpleNamespace(mounts={"s3fs": tmp_path})
    with pytest.raises(RuntimeError, match="FUSE"):
        probe(cfg, object())
    assert not list(tmp_path.iterdir())


def test_require_both_mounts(tmp_path):
    from benchmark.runtime import check
    assert not check(SimpleNamespace(mounts={"s3fs": tmp_path, "goofys": tmp_path}))


def test_sdk_context_and_deleted_object():
    from botocore.stub import Stubber
    from benchmark.clients import S3Client
    from benchmark.config import load
    from benchmark.runtime import sdk

    cfg = load(dict(line.split("=", 1) for line in Path(".env.example").read_text().splitlines()
                    if line.startswith("T2_")))
    with sdk(cfg) as s3, Stubber(s3) as stub:
        stub.add_client_error("head_object", service_error_code="404", http_status_code=404)
        with pytest.raises(FileNotFoundError):
            S3Client(s3, cfg.bucket).stat("deleted")
