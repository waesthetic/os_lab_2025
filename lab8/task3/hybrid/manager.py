"""Операции с тремя уровнями под одной межпроцессной блокировкой."""
import hashlib
import logging
import os
import shutil
import stat
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .catalog import Catalog
from .config import Settings
from .policy import target, transition


@contextmanager
def source_file(path):
    # Не следуем за ссылкой, даже если имя подменили после проверки пути.
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise OSError("Ожидался обычный файл")
        yield src


def fingerprint(path):
    with source_file(path) as src:
        return os.fstat(src.fileno()).st_size, hashlib.file_digest(src, "sha256").hexdigest()


def copy(src, dest):
    with source_file(src) as source, dest.open("xb") as out:
        shutil.copyfileobj(source, out)
        out.flush()
        os.fsync(out.fileno())


def verify(path, item):
    if fingerprint(path) != (item["size"], item["sha256"]):
        raise OSError(f"Ошибка проверки длины или SHA-256 для {item['name']!r}")


def utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


class Manager:
    def __init__(self, cfg: Settings, warm, *, clock=time.time, sleep=time.sleep):
        self.cfg, self.warm = cfg, warm
        self.clock, self.sleep = clock, sleep
        for path in (cfg.catalog, cfg.hot, cfg.cold, cfg.exchange):
            path.mkdir(parents=True, exist_ok=True)

    def _exchange(self, path: Path) -> Path:
        if len(path.parts) != 1 or path.name in ("", ".."):
            raise ValueError("FILE — одно имя в каталоге обмена")
        full = self.cfg.exchange / path
        if full.is_symlink():
            raise ValueError("Ссылки в каталоге обмена запрещены")
        return full

    def _directory(self, tier):
        if tier == "WARM":
            return self.warm.open()
        return nullcontext({"HOT": self.cfg.hot, "COLD": self.cfg.cold}[tier])

    def _export(self, src, dest, item):
        tmp = self.cfg.exchange / (".get-" + uuid4().hex)
        try:
            copy(src, tmp)
            verify(tmp, item)
            tmp.replace(dest)
        finally:
            tmp.unlink(missing_ok=True)

    def put(self, name: str, source: Path) -> None:
        if not name.strip():
            raise ValueError("Укажите непустое имя")
        with Catalog.open(self.cfg) as db:
            if db.exists(name):
                raise FileExistsError(f"Файл {name!r} уже существует")
            src = self._exchange(source)
            size, sha = fingerprint(src)
            self._move(db, {"name": name, "size": size, "sha256": sha}, "HOT", src=src)

    def get(self, name: str, dest: Path) -> None:
        with Catalog.open(self.cfg) as db:
            item = db.find(name)
            out = self._exchange(dest)
            if item["tier"] == "HOT":
                self._export(self.cfg.hot / item["key"], out, item)
                db.record_read(name, self.clock())
            else:
                self._move(db, item, "HOT", dest=out)

    def _move(self, db, item, tier, *, src=None, dest=None):
        """Сначала журнал, затем запись по новому ключу и проверка, затем COMMIT."""
        old = item.get("tier")
        key = uuid4().hex
        started = self.clock()
        job = db.start(item, tier, key, started)
        origin = self._directory(old) if old else nullcontext()
        try:
            if old == "COLD":
                self.sleep(self.cfg.restore_delay)
            with origin as source, self._directory(tier) as folder:
                new = folder / key
                copy(src if src else source / item["key"], new)
                verify(new, item)
                if dest is not None:
                    self._export(new, dest, item)
        except OSError as exc:
            self._cleanup(db, job, "copying", tier, key, started, str(exc))
            raise
        # При неизвестном результате COMMIT только журнал решает, что можно удалять.
        db.switch(job, item, tier, key, self.clock(), dest is not None)
        self._cleanup(db, job, "cleanup", old, item.get("key"), started)
        logging.info("%s %s → %s %d байт %.3f с", key, old or "PUT", tier,
                     item["size"], self.clock() - started)

    def _cleanup(self, db, job, phase, tier, key, started, error=None):
        state = "failed" if phase == "copying" else "done"
        if key:
            try:
                with self._directory(tier) as folder:
                    (folder / key).unlink(missing_ok=True)
            except OSError as exc:
                # После переключения ошибка удаления не отменяет успешную операцию.
                state = phase
                warning = f"Очистка {tier}/{key} отложена: {exc}"
                error = error or warning
                logging.warning("%s", warning)
        db.finish(job, state, self.clock() - started, error)

    def recover(self) -> None:
        with Catalog.open(self.cfg) as db:
            for job in db.pending():
                if job["state"] == "copying":
                    tier, key = job["new_tier"], job["new_key"]
                    reason = job["error"] or "Копирование прервано"
                else:
                    tier, key = job["old_tier"], job["old_key"]
                    reason = None
                    active = db.find(job["name"])
                    try:
                        with self._directory(active["tier"]) as folder:
                            verify(folder / active["key"], active)
                    except OSError as exc:
                        logging.warning("Старая копия сохранена: %s", exc)
                        continue
                self._cleanup(db, job["id"], job["state"], tier, key, job["started"], reason)

    def migrate(self) -> list[dict]:
        results = []
        with Catalog.open(self.cfg) as db:
            for item in db.files():
                age = self.clock() - item["accessed"]
                old = item["tier"]
                tier = target(old, age, self.cfg)
                result = {"name": item["name"], "from": old}
                if tier == old:
                    result["skipped"] = "архив" if old == "COLD" else "порог не достигнут"
                else:
                    try:
                        self._move(db, item, tier)
                        result["to"] = tier
                    except OSError as exc:
                        result["error"] = str(exc)
                results.append(result)
        return results

    def status(self, name: str | None = None) -> dict:
        with Catalog.open(self.cfg) as db:
            if name is not None:
                item = db.find(name)
                age = max(0, self.clock() - item["accessed"])
                rule = transition(item["tier"], self.cfg)
                item["age_seconds"] = age
                item["next"] = {"tier": rule[0], "after_seconds": max(0, rule[1] - age)} if rule else None
                for field in ("created", "accessed"):
                    item[field] = utc(item[field])
                return item

            totals = {tier: {"files": 0, "bytes": 0} for tier in ("HOT", "WARM", "COLD")}
            for item in db.files():
                data = totals[item["tier"]]
                data["files"] += 1
                data["bytes"] += item["size"]
            return {"tiers": totals, "warm_available": self.warm.available(), "errors": db.errors(),
                    "hot_to_warm_seconds": self.cfg.hot_seconds,
                    "warm_to_cold_seconds": self.cfg.cold_seconds}
