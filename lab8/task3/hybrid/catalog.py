"""Каталог и журнал переносов. Время в БД — секунды Unix (UTC)."""
import fcntl
import sqlite3
from contextlib import closing, contextmanager

from .config import Settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
    name TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, tier TEXT NOT NULL,
    size INTEGER NOT NULL, sha256 TEXT NOT NULL,
    created REAL NOT NULL, accessed REAL NOT NULL, reads INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, started REAL NOT NULL,
    old_tier TEXT, old_key TEXT, new_tier TEXT NOT NULL, new_key TEXT NOT NULL,
    size INTEGER NOT NULL, state TEXT NOT NULL, duration REAL, error TEXT
);
CREATE INDEX IF NOT EXISTS journal_state ON journal(state);
CREATE UNIQUE INDEX IF NOT EXISTS journal_key ON journal(new_key);
"""


@contextmanager
def locked(cfg: Settings):
    """Файловая блокировка общая для CLI, миграций и обслуживания s3fs."""
    with (cfg.catalog / "storage.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


class Catalog:
    def __init__(self, conn):
        self.conn = conn

    @classmethod
    @contextmanager
    def open(cls, cfg):
        with locked(cfg), closing(sqlite3.connect(
            cfg.catalog / "storage.sqlite", timeout=cfg.sqlite_timeout
        )) as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript(SCHEMA)
            yield cls(conn)

    def files(self):
        return [dict(row) for row in self.conn.execute("SELECT * FROM files ORDER BY name")]

    def exists(self, name):
        return self.conn.execute("SELECT 1 FROM files WHERE name=?", (name,)).fetchone() is not None

    def find(self, name):
        row = self.conn.execute("SELECT * FROM files WHERE name=?", (name,)).fetchone()
        if row is None:
            raise FileNotFoundError(f"Файл {name!r} не найден")
        return dict(row)

    def start(self, item, tier, key, now):
        if self.conn.execute("SELECT 1 FROM journal WHERE new_key=?", (key,)).fetchone():
            raise FileExistsError("Внутренний ключ уже использован, повторите операцию")
        with self.conn:
            return self.conn.execute(
                """INSERT INTO journal
                   (name, started, old_tier, old_key, new_tier, new_key, size, state)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'copying')""",
                (item["name"], now, item.get("tier"), item.get("key"), tier, key, item["size"])
            ).lastrowid

    def switch(self, job, item, tier, key, now, read):
        """Переключение и смена фазы видны после одного и того же COMMIT."""
        with self.conn:
            if "key" not in item:
                self.conn.execute("INSERT INTO files VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                                  (item["name"], key, tier, item["size"], item["sha256"], now, now))
            else:
                self.conn.execute(
                    "UPDATE files SET tier=?, key=?, accessed=?, reads=reads+? WHERE name=?",
                    (tier, key, now if read else item["accessed"], int(read), item["name"]))
            self.conn.execute("UPDATE journal SET state='cleanup' WHERE id=?", (job,))

    def record_read(self, name, now):
        with self.conn:
            self.conn.execute("UPDATE files SET accessed=?, reads=reads+1 WHERE name=?", (now, name))

    def pending(self):
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM journal WHERE state IN ('copying','cleanup') ORDER BY id")]

    def finish(self, job, state, duration, error=None):
        with self.conn:
            self.conn.execute(
                "UPDATE journal SET state=?, duration=?, error=? WHERE id=?",
                (state, duration, error, job))

    def errors(self):
        return [dict(row) for row in self.conn.execute(
            "SELECT * FROM journal WHERE error IS NOT NULL ORDER BY id DESC LIMIT 10")]
