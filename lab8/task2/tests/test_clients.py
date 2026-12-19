from contextlib import contextmanager
from io import BytesIO
from types import SimpleNamespace

import pytest

from benchmark.clients import FileClient, S3Client
from benchmark.workloads import run_series, order


class Memory:
    def __init__(self):
        self.data = {"foreign": b"keep", "test-other": b"ok"}
        self.writes = []

    def put(self, key, data):
        self.data[key] = data
        self.writes.append(key)

    def read(self, key):
        return self.data[key]

    def stat(self, key):
        return len(self.data[key])

    def delete(self, key):
        del self.data[key]

    @contextmanager
    def reader(self, key):
        def read_at(offset, size):
            return self.data[key][offset:offset + size]
        yield SimpleNamespace(read_at=read_at)


settings = SimpleNamespace(seed=10, warmup=2, count=3, size=48, small_count=4,
                           small_size=8, random_size=56, block=4, reads=12, meta_count=5)


def test_missing_mount(tmp_path):
    path = tmp_path / "mount"
    path.mkdir()
    with pytest.raises(RuntimeError, match="FUSE"):
        with FileClient(path) as client:
            client.put("test", b"failure")
    assert not list(path.iterdir())


def test_range_and_close():
    stream = BytesIO(b"abcd")
    def get(**params):
        assert params == {"Bucket": "demo", "Key": "x", "Range": "bytes=10-13"}
        return {"Body": stream}
    client = S3Client(SimpleNamespace(get_object=get), "demo")
    with client.reader("x") as reader:
        assert reader.read_at(10, 4) == b"abcd"
        assert stream.closed


def test_same_offsets():
    offsets_a, offsets_b = [
        [s["offset"] for s in run_series(Memory(), "random", settings, p)["samples"]]
        for p in ("client-a", "client-b")
    ]
    assert offsets_a == offsets_b
    assert len(set(offsets_a)) > 1 and len(offsets_a) == 12
    assert all(0 <= n <= 52 and n % 4 == 0 for n in offsets_a)


@pytest.mark.parametrize("name,n", [("write", 3), ("read", 3), ("random", 12), ("small", 4),
                                   ("stat", 5), ("create", 5), ("delete", 5)])
def test_series_and_safe_cleanup(name, n):
    client = Memory()
    series = run_series(client, name, settings, "test")
    assert len(series["samples"]) == n
    assert series["complete"]
    assert all(s["status"] == "ok" for s in series["samples"])
    assert series["elapsed_ns"] == sum(s["duration_ns"] for s in series["samples"])
    assert len(set(client.writes)) == (2 if name == "random" else n + 2)
    assert client.data == {"foreign": b"keep", "test-other": b"ok"}


@pytest.mark.parametrize("name", ["read", "write", "small"])
def test_corrupt_content_is_a_failure(name):
    client = Memory()
    client.read = lambda key: bytes(len(client.data[key]))
    config = SimpleNamespace(**{**vars(settings), "warmup": 0})
    result = run_series(client, name, config, "test")
    assert not result["complete"]
    assert all(s["status"] == "mismatch" for s in result["samples"])


def test_short_read_in_series():
    client = Memory()
    client.read = lambda key: client.data[key][:-1]
    config = SimpleNamespace(**{**vars(settings), "warmup": 0})
    result = run_series(client, "read", config, "test")
    assert not result["complete"]
    assert result["samples"][0]["actual_bytes"] == 47


def test_rotation():
    orders = [order(i) for i in range(3)]
    assert all(set(a) == {"s3fs", "goofys", "boto3"} for a in zip(*orders))
