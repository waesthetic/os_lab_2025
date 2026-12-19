"""Дерево каталогов. Путь нужен для поиска, стабильный ino — для открытого файла."""

import errno
import os
import sqlite3
import stat
import time
from contextlib import contextmanager
from pathlib import Path

from . import chunks


def fail(code: int):
    raise OSError(code, os.strerror(code))


class Store:
    ROOT = 1

    def __init__(self, path: Path, chunk_size: int, timeout: float):
        self.chunk_size = chunk_size
        self.db = sqlite3.connect(path, timeout=timeout, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys = ON")
            with self._transaction():
                self._init_schema()
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    @contextmanager
    def _transaction(self):
        # Блокируем запись до проверки условий. Контекст соединения делает
        # COMMIT либо ROLLBACK всей операции, включая обновление времён.
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            yield

    def _init_schema(self):
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS format (
                id INTEGER PRIMARY KEY CHECK(id = 1),
                chunk_size INTEGER NOT NULL CHECK(chunk_size > 0)
            )
        """)
        self.db.execute("INSERT OR IGNORE INTO format VALUES (1, ?)", (self.chunk_size,))
        stored_size = self.db.execute("SELECT chunk_size FROM format").fetchone()[0]
        if stored_size != self.chunk_size:
            raise ValueError(f"T1_CHUNK_SIZE={self.chunk_size}, в базе {stored_size}")

        self.db.execute("""
            CREATE TABLE IF NOT EXISTS nodes (
                ino INTEGER PRIMARY KEY AUTOINCREMENT,
                parent INTEGER REFERENCES nodes(ino),
                name TEXT NOT NULL,
                mode INTEGER NOT NULL,
                uid INTEGER NOT NULL,
                gid INTEGER NOT NULL,
                size INTEGER NOT NULL DEFAULT 0,
                atime REAL NOT NULL,
                mtime REAL NOT NULL,
                ctime REAL NOT NULL,
                CHECK ((ino = 1 AND parent IS NULL AND name = '') OR
                       (ino <> 1 AND parent IS NOT NULL AND name <> '')),
                UNIQUE(parent, name)
            )
        """)
        chunks.init(self.db)
        now = time.time()
        self.db.execute("""
            INSERT OR IGNORE INTO nodes (ino, parent, name, mode, uid, gid, atime, mtime, ctime)
            VALUES (1, NULL, '', ?, ?, ?, ?, ?, ?)
        """, (stat.S_IFDIR | 0o755, os.getuid(), os.getgid(), now, now, now))

    def _node(self, ino: int) -> sqlite3.Row:
        row = self.db.execute("SELECT * FROM nodes WHERE ino = ?", (ino,)).fetchone()
        if row is None:
            fail(errno.ENOENT)
        return row

    def _require_dir(self, ino: int):
        if not stat.S_ISDIR(self._node(ino)["mode"]):
            fail(errno.ENOTDIR)

    def _child(self, parent: int, name: str) -> int | None:
        self._require_dir(parent)
        if name in ("", ".", "..") or "\0" in name:
            fail(errno.EINVAL)
        if len(name.encode()) > 255:
            fail(errno.ENAMETOOLONG)
        row = self.db.execute(
            "SELECT ino FROM nodes WHERE parent = ? AND name = ?", (parent, name)
        ).fetchone()
        return row["ino"] if row else None

    def lookup(self, path: str) -> int:
        if path == "/":
            return self.ROOT
        if not path.startswith("/"):
            fail(errno.EINVAL)
        ino = self.ROOT
        for name in path[1:].split("/"):
            ino = self._child(ino, name)
            if ino is None:
                fail(errno.ENOENT)
        return ino

    def _split(self, path: str) -> tuple[int, str]:
        if path == "/":
            fail(errno.EBUSY)
        if not path.startswith("/"):
            fail(errno.EINVAL)
        parent, _, name = path.rpartition("/")
        return self.lookup(parent or "/"), name

    def stat(self, ino: int) -> dict:
        row = self._node(ino)
        links = 1
        if stat.S_ISDIR(row["mode"]):
            # У каталога есть «.» и вход из родителя. Каждый подкаталог
            # добавляет ещё одну ссылку «..».
            links = 2 + self.db.execute(
                "SELECT COUNT(*) FROM nodes WHERE parent = ? AND mode & ?",
                (ino, stat.S_IFDIR),
            ).fetchone()[0]
        fields = ("ino", "mode", "uid", "gid", "size", "atime", "mtime", "ctime")
        return {"st_nlink": links, **{f"st_{key}": row[key] for key in fields}}

    def children(self, ino: int) -> list[str]:
        self._require_dir(ino)
        return [r["name"] for r in self.db.execute(
            "SELECT name FROM nodes WHERE parent = ? ORDER BY name", (ino,)
        )]

    def _touch(self, parent: int, now: float):
        self.db.execute(
            "UPDATE nodes SET mtime = ?, ctime = ? WHERE ino = ?", (now, now, parent)
        )

    def create(self, path: str, mode: int, uid: int, gid: int) -> int:
        if not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
            fail(errno.EINVAL)
        with self._transaction():
            if path == "/":
                fail(errno.EEXIST)
            parent, name = self._split(path)
            if self._child(parent, name) is not None:
                fail(errno.EEXIST)
            now = time.time()
            cursor = self.db.execute("""
                INSERT INTO nodes (parent, name, mode, uid, gid, atime, mtime, ctime)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (parent, name, mode, uid, gid, now, now, now))
            self._touch(parent, now)
            return cursor.lastrowid

    def _discard(self, ino: int, directory: bool):
        is_dir = stat.S_ISDIR(self._node(ino)["mode"])
        if is_dir != directory:
            fail(errno.EISDIR if is_dir else errno.ENOTDIR)
        if is_dir and self.db.execute("SELECT 1 FROM nodes WHERE parent = ?", (ino,)).fetchone():
            fail(errno.ENOTEMPTY)
        self.db.execute("DELETE FROM nodes WHERE ino = ?", (ino,))

    def remove(self, path: str, directory: bool) -> None:
        with self._transaction():
            parent, _ = self._split(path)
            self._discard(self.lookup(path), directory)
            self._touch(parent, time.time())

    def rename(self, old: str, new: str) -> None:
        with self._transaction():
            ino = self.lookup(old)
            if ino == self.ROOT:
                fail(errno.EBUSY)
            source = self._node(ino)
            parent, name = self._split(new)
            target = self._child(parent, name)
            if target == ino:
                return
            directory = stat.S_ISDIR(source["mode"])
            if directory:
                ancestor = parent
                while ancestor is not None:
                    if ancestor == ino:
                        fail(errno.EINVAL)
                    ancestor = self._node(ancestor)["parent"]
            if target is not None:
                self._discard(target, directory)
            now = time.time()
            self.db.execute(
                "UPDATE nodes SET parent = ?, name = ?, ctime = ? WHERE ino = ?",
                (parent, name, now, ino),
            )
            for changed in {source["parent"], parent}:
                self._touch(changed, now)

    def _file_size(self, ino: int) -> int:
        node = self._node(ino)
        if stat.S_ISDIR(node["mode"]):
            fail(errno.EISDIR)
        return node["size"]

    def read(self, ino: int, offset: int, size: int) -> bytes:
        if offset < 0 or size < 0:
            fail(errno.EINVAL)
        with self._transaction():
            available = self._file_size(ino) - offset
            if size == 0 or available <= 0:
                return b""
            result = chunks.read(self.db, ino, self.chunk_size, offset, min(available, size))
            self.db.execute("UPDATE nodes SET atime = ? WHERE ino = ?", (time.time(), ino))
            return result

    def _resize(self, ino: int, size: int):
        now = time.time()
        self.db.execute(
            "UPDATE nodes SET size = ?, mtime = ?, ctime = ? WHERE ino = ?",
            (size, now, now, ino),
        )

    def write(self, ino: int, offset: int, data: bytes) -> int:
        if offset < 0:
            fail(errno.EINVAL)
        if offset + len(data) > 2**63 - 1:
            fail(errno.EFBIG)
        with self._transaction():
            old_size = self._file_size(ino)
            if data:
                chunks.write(self.db, ino, self.chunk_size, offset, data)
                self._resize(ino, max(old_size, offset + len(data)))
            return len(data)

    def truncate(self, ino: int, size: int) -> None:
        if size < 0:
            fail(errno.EINVAL)
        if size > 2**63 - 1:
            fail(errno.EFBIG)
        with self._transaction():
            if size < self._file_size(ino):
                chunks.truncate(self.db, ino, self.chunk_size, size)
            self._resize(ino, size)

    def set_attributes(self, ino: int, *, mode=None, uid=-1, gid=-1, times=None):
        with self._transaction():
            row = self._node(ino)
            if mode is None:
                mode = row["mode"]
            else:
                mode = stat.S_IFMT(row["mode"]) | stat.S_IMODE(mode)
            if uid == -1:
                uid = row["uid"]
            if gid == -1:
                gid = row["gid"]
            atime, mtime = times or (row["atime"], row["mtime"])
            self.db.execute("""
                UPDATE nodes SET mode = ?, uid = ?, gid = ?, atime = ?, mtime = ?, ctime = ?
                WHERE ino = ?
            """, (mode, uid, gid, atime, mtime, time.time(), ino))
