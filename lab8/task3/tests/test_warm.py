import subprocess
from contextlib import contextmanager
from pathlib import Path

import pytest

from hybrid.manager import Manager
from hybrid.warm import WarmMount
from hybrid.worker import start


def test_mount_lost(cfg, monkeypatch):
    unmounted = cfg.warm
    unmounted.mkdir()
    warm = WarmMount(cfg)
    # Даже если S3 отвечает и предыдущая проверка была успешна, нужен именно FUSE.
    monkeypatch.setattr(warm, "check_bucket", lambda: None)
    now = [0]
    m = Manager(cfg, warm, clock=lambda: now[0])
    warm.ready.touch()
    (cfg.exchange / "input").write_bytes(b"hot")
    m.put("a", Path("input"))
    now[0] += 10
    status = m.status()
    assert status["warm_available"] is False
    assert "WARM" in m.migrate()[0]["error"]
    m.recover()
    assert not list(unmounted.iterdir())
    m.get("a", Path("result"))
    assert (cfg.exchange / "result").read_bytes() == b"hot"


def test_start_gives_up_on_failure(cfg, monkeypatch):
    warm = WarmMount(cfg)

    def offline():
        raise OSError("offline")

    monkeypatch.setattr(warm, "check_bucket", offline)
    pauses = []
    assert start(warm, cfg, wait=pauses.append) is False
    assert pauses == [0.01, 0.01]
    assert not warm.ready.exists()


def test_restore_without_warm_and_resume(cfg):
    class Removable:
        online = True

        @contextmanager
        def open(self):
            if not self.online:
                raise OSError("WARM отключён")
            yield cfg.warm

        def available(self):
            return self.online

    cfg.warm.mkdir()
    now = [0]
    warm = Removable()
    m = Manager(cfg, warm, clock=lambda: now[0], sleep=lambda _: None)
    (cfg.exchange / "in").write_bytes(b"safe")
    m.put("cold", Path("in"))
    now[0] += 6
    m.migrate()
    m.put("warm", Path("in"))
    now[0] += 7
    m.migrate()
    m.put("hot", Path("in"))
    now[0] += 6

    warm.online = False
    assert not m.status()["warm_available"]
    assert sum("error" in row for row in m.migrate()) == 2
    with pytest.raises(OSError, match="WARM"):
        m.get("warm", Path("out"))
    for name in ("cold", "hot"):
        m.get(name, Path("out"))
        assert (cfg.exchange / "out").read_bytes() == b"safe"
        assert m.status(name)["tier"] == "HOT"
    warm.online = True
    m.recover()
    m.migrate()
    assert m.status("warm")["tier"] == "COLD"


def test_stale_mountinfo_is_not_ready(cfg, monkeypatch):
    cfg.catalog.mkdir()
    warm = WarmMount(cfg)
    warm.ready.write_text("367")
    monkeypatch.setattr(warm, "mount_id", lambda: "367")
    monkeypatch.setattr(warm, "check_bucket", lambda: None)
    # Есть запись монтирования и отвечает S3, но корень FUSE уже недоступен.
    assert not warm.available()


def test_repeated_outages_do_not_grow_one_journal_entry(cfg):
    cfg.warm.mkdir()
    m = Manager(cfg, WarmMount(cfg), clock=lambda: 0)
    (cfg.exchange / "in").write_bytes(b"safe")
    m.put("a", Path("in"))
    later = Manager(cfg, WarmMount(cfg), clock=lambda: 7)
    assert "error" in later.migrate()[0]
    error = later.status()["errors"][0]["error"]
    later.recover()
    later.recover()
    assert later.status()["errors"][0]["error"] == error


@pytest.mark.parametrize("failure", [
    subprocess.CalledProcessError(1, ["fusermount", "-u"], stderr="Device or resource busy"),
    subprocess.TimeoutExpired(["fusermount", "-u"], timeout=4),
], ids=["busy", "timeout"])
def test_failed_unmount_keeps_warm_offline_for_retry(cfg, monkeypatch, failure):
    cfg.catalog.mkdir()
    warm = WarmMount(cfg)
    warm.ready.write_text("367")
    monkeypatch.setattr(warm, "mount_id", lambda: "367")

    def offline():
        raise OSError("MinIO offline")

    def refuse_unmount(cmd, **kwargs):
        if cmd[0] != "fusermount":
            pytest.fail("Повторное монтирование поверх занятой точки")
        raise failure

    monkeypatch.setattr(warm, "check_bucket", offline)
    monkeypatch.setattr(subprocess, "run", refuse_unmount)
    assert warm.ensure() is False
    assert not warm.ready.exists()
    # Возврат S3 при всё ещё занятой точке также не должен остановить worker.
    monkeypatch.setattr(warm, "check_bucket", lambda: None)
    assert warm.ensure() is False
    assert not warm.ready.exists()


def test_shutdown_failure_returns_error(cfg, monkeypatch, caplog):
    import hybrid.worker as worker
    stopped = worker.Event()
    stopped.set()

    def busy(cmd, **kwargs):
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr(worker, "Event", lambda: stopped)
    monkeypatch.setattr(worker.signal, "signal", lambda *args: None)
    monkeypatch.setattr(worker, "start", lambda *args: True)
    monkeypatch.setattr(WarmMount, "mount_id", lambda _: "367")
    monkeypatch.setattr(subprocess, "run", busy)
    assert worker.main() == 1
    assert "размонтирован" not in caplog.text
