"""Адаптер fusepy. В fh хранится неизменный номер узла SQLite."""

import errno
import os
import sqlite3
import stat
import time
from functools import wraps

from fuse import FuseOSError, Operations, fuse_get_context

from .store import Store


def fuse_errors(operation):
    @wraps(operation)
    def call(*args, **kwargs):
        try:
            return operation(*args, **kwargs)
        except OSError as exc:
            raise FuseOSError(exc.errno) from exc
        except sqlite3.Error as exc:
            code = {
                sqlite3.SQLITE_FULL: errno.ENOSPC,
                sqlite3.SQLITE_BUSY: errno.EBUSY,
                sqlite3.SQLITE_LOCKED: errno.EBUSY,
            }.get(exc.sqlite_errorcode, errno.EIO)
            raise FuseOSError(code) from exc

    return call


class SQLiteFS(Operations):
    def __init__(self, store: Store):
        self.store = store

    def _ino(self, path, fh):
        return fh if fh is not None else self.store.lookup(path)

    @fuse_errors
    def getattr(self, path, fh=None):
        return self.store.stat(self._ino(path, fh))

    @fuse_errors
    def readdir(self, path, fh):
        return [".", "..", *self.store.children(self.store.lookup(path))]

    @fuse_errors
    def mkdir(self, path, mode):
        uid, gid, _ = fuse_get_context()
        self.store.create(path, stat.S_IFDIR | stat.S_IMODE(mode), uid, gid)
        return 0

    @fuse_errors
    def create(self, path, mode, fi=None):
        uid, gid, _ = fuse_get_context()
        return self.store.create(path, stat.S_IFREG | stat.S_IMODE(mode), uid, gid)

    @fuse_errors
    def open(self, path, flags):
        ino = self.store.lookup(path)
        if stat.S_ISDIR(self.store.stat(ino)["st_mode"]):
            raise FuseOSError(errno.EISDIR)
        if flags & os.O_TRUNC:
            self.store.truncate(ino, 0)
        return ino

    def release(self, path, fh):
        # Нет отдельного ресурса на открытый файл. Запись уже зафиксирована.
        return 0

    @fuse_errors
    def read(self, path, size, offset, fh):
        return self.store.read(self._ino(path, fh), offset, size)

    @fuse_errors
    def write(self, path, data, offset, fh):
        return self.store.write(self._ino(path, fh), offset, data)

    @fuse_errors
    def truncate(self, path, length, fh=None):
        self.store.truncate(self._ino(path, fh), length)
        return 0

    @fuse_errors
    def unlink(self, path):
        self.store.remove(path, directory=False)
        return 0

    @fuse_errors
    def rmdir(self, path):
        self.store.remove(path, directory=True)
        return 0

    @fuse_errors
    def rename(self, old, new):
        self.store.rename(old, new)
        return 0

    @fuse_errors
    def chmod(self, path, mode):
        self.store.set_attributes(self.store.lookup(path), mode=mode)
        return 0

    @fuse_errors
    def chown(self, path, uid, gid):
        self.store.set_attributes(self.store.lookup(path), uid=uid, gid=gid)
        return 0

    @fuse_errors
    def utimens(self, path, times=None):
        if times is None:
            now = time.time()
            times = (now, now)
        self.store.set_attributes(self.store.lookup(path), times=times)
        return 0
