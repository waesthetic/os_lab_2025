from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from threading import Event

import pytest

from hybrid.catalog import Catalog
from hybrid.manager import Manager


class LocalWarm:
    """Для проверки транзакций без S3 здесь достаточно отдельной директории."""

    def __init__(self, path):
        self.path = path
        path.mkdir()

    def available(self):
        return True

    def open(self):
        return nullcontext(self.path)


@pytest.fixture
def storage(cfg):
    clock = [1_700_000_000.0]
    delays = []
    m = Manager(cfg, LocalWarm(cfg.warm), clock=lambda: clock[0], sleep=delays.append)
    (cfg.exchange / "in").write_bytes(b"0123456789\x00\xff")
    m.put("a", Path("in"))
    return m, clock, delays


@pytest.mark.parametrize("after_commit", [False, True])
def test_crash_recovery(storage, cfg, monkeypatch, after_commit):
    m, clock, _ = storage
    original = (cfg.exchange / "in").read_bytes()
    old_key = m.status("a")["key"]
    clock[0] += 6
    switch = Catalog.switch

    def crash(db, *args, **kwargs):
        if after_commit:
            switch(db, *args, **kwargs)
        raise SystemExit

    with monkeypatch.context() as patch:
        patch.setattr(Catalog, "switch", crash)
        with pytest.raises(SystemExit):
            m.migrate()
    new_key, = [p.name for p in cfg.warm.iterdir()]
    assert (cfg.hot / old_key).exists()
    expected_key = new_key if after_commit else old_key

    restarted = Manager(cfg, m.warm)
    restarted.recover()
    restarted.recover()
    active_key = restarted.status("a")["key"]
    assert active_key == expected_key
    assert len(list(cfg.hot.iterdir()) + list(cfg.warm.iterdir())) == 1
    restarted.get("a", Path("out"))
    restored_bytes = (cfg.exchange / "out").read_bytes()
    assert restored_bytes == original


@pytest.mark.parametrize("damage", [b"0", b"0123456789\xff\x00"])
def test_corrupt_new_copy_left_inactive(storage, cfg, monkeypatch, damage):
    import hybrid.manager as manager
    m, clock, _ = storage
    clock[0] += 20
    original = manager.copy

    def corrupt(src, dest):
        original(src, dest)
        dest.write_bytes(damage)

    monkeypatch.setattr(manager, "copy", corrupt)
    assert "error" in m.migrate()[0]
    item = m.status("a")
    assert item["tier"] == "HOT"
    assert (cfg.hot / item["key"]).read_bytes() == (cfg.exchange / "in").read_bytes()
    assert not list(cfg.warm.iterdir())
    assert m.status()["errors"]


def test_cold_restore_and_persistent_access(storage, cfg):
    m, clock, delays = storage
    start = m.status("a")
    assert start["reads"] == 0
    assert start["next"] == {"tier": "WARM", "after_seconds": 5}
    assert "skipped" in m.migrate()[0]
    clock[0] += 99
    assert m.migrate()[0]["to"] == "WARM"
    assert m.status("a")["age_seconds"] == 99
    assert m.migrate()[0]["to"] == "COLD"
    assert m.status()["tiers"]["COLD"] == {"files": 1, "bytes": 12}
    assert m.status("a")["accessed"] == start["accessed"]
    assert not delays
    m.get("a", Path("out"))
    assert delays == [0.5]
    assert (cfg.exchange / "out").read_bytes() == (cfg.exchange / "in").read_bytes()
    restarted = Manager(cfg, m.warm, clock=lambda: clock[0])
    item = restarted.status("a")
    assert item["tier"] == "HOT" and item["reads"] == 1
    assert item["age_seconds"] == 0
    assert item["created"] == start["created"]
    assert not list(cfg.cold.iterdir())


def test_failed_read_keeps_age_and_output(storage, cfg):
    m, clock, _ = storage
    clock[0] += 7
    m.migrate()
    before = m.status("a")
    (cfg.warm / before["key"]).write_bytes(b"bad")
    out = cfg.exchange / "out"
    out.write_bytes(b"existing")
    with pytest.raises(OSError):
        m.get("a", Path("out"))
    assert m.status("a") == before
    assert out.read_bytes() == b"existing"


def test_duplicate_name(storage):
    m, _, _ = storage
    with pytest.raises(FileExistsError):
        m.put("a", Path("in"))


@pytest.mark.parametrize("path", ["../outside", "/etc/passwd", "link", "sub/file"])
def test_exchange_boundary(storage, cfg, path):
    m, _, _ = storage
    outside = cfg.exchange.parent / "outside"
    outside.write_bytes(b"untouched")
    (cfg.exchange / "link").symlink_to(outside)
    with pytest.raises((ValueError, OSError)):
        m.put("b", Path(path))
    with pytest.raises((ValueError, OSError)):
        m.get("a", Path(path))
    assert outside.read_bytes() == b"untouched"
    assert m.status("a")["reads"] == 0


def test_get_serialized_with_migration(storage, cfg, monkeypatch):
    m, clock, _ = storage
    second = Manager(cfg, m.warm, clock=lambda: clock[0])
    clock[0] += 6
    switching, release = Event(), Event()
    switch = Catalog.switch

    def slow_switch(db, *args, **kwargs):
        switching.set()
        assert release.wait(5)
        switch(db, *args, **kwargs)

    monkeypatch.setattr(Catalog, "switch", slow_switch)
    with ThreadPoolExecutor(2) as pool:
        migration = pool.submit(m.migrate)
        assert switching.wait(5)
        reader = pool.submit(second.get, "a", Path("out"))
        try:
            with pytest.raises(TimeoutError):
                reader.result(timeout=0.1)
        finally:
            release.set()
        assert migration.result()[0]["to"] == "WARM"
        reader.result()
    assert (cfg.exchange / "out").read_bytes() == (cfg.exchange / "in").read_bytes()
    assert m.status("a")["tier"] == "HOT"
    assert m.status("a")["reads"] == 1


def test_error_reported_after_commit_does_not_remove_active_copy(storage, cfg, monkeypatch):
    m, clock, _ = storage
    original = (cfg.exchange / "in").read_bytes()
    clock[0] += 6
    switch = Catalog.switch

    def lost_ack(db, *args, **kwargs):
        switch(db, *args, **kwargs)
        raise OSError("no acknowledgement")

    with monkeypatch.context() as patch:
        patch.setattr(Catalog, "switch", lost_ack)
        assert "error" in m.migrate()[0]
    m.recover()
    item = m.status("a")
    assert item["tier"] == "WARM"
    assert (cfg.warm / item["key"]).read_bytes() == original
    assert not list(cfg.hot.iterdir())


def test_failed_cleanup_retries_without_duplicating_errors(storage, cfg, monkeypatch):
    m, clock, _ = storage
    clock[0] += 6
    unlink = Path.unlink

    def deny(self, *args, **kwargs):
        if self.parent == cfg.hot:
            raise OSError("busy")
        unlink(self, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", deny)
        assert m.migrate()[0]["to"] == "WARM"
        m.recover()
        assert m.status()["errors"][0]["error"].count("busy") == 1
        assert list(cfg.hot.iterdir())
    m.recover()
    assert not list(cfg.hot.iterdir())
    m.get("a", Path("out"))
    assert (cfg.exchange / "out").read_bytes() == (cfg.exchange / "in").read_bytes()


def test_key_collision_preserves_existing_object(storage, cfg, monkeypatch):
    from uuid import UUID
    import hybrid.manager as manager
    m, _, _ = storage
    original = (cfg.exchange / "in").read_bytes()
    key = m.status("a")["key"]
    monkeypatch.setattr(manager, "uuid4", lambda: UUID(key))
    with pytest.raises(FileExistsError):
        m.put("b", Path("in"))
    m.recover()
    assert (cfg.hot / key).read_bytes() == original
