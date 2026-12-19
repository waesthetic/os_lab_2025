import errno
import os
import stat
import time

import pytest
from fuse import FuseOSError

from sqlitefs.operations import SQLiteFS
from sqlitefs.store import Store


@pytest.fixture
def fs(tmp_path, monkeypatch):
    # Вне запроса ядра libfuse не имеет контекста вызывающего процесса.
    monkeypatch.setattr("sqlitefs.operations.fuse_get_context", lambda: (12, 34, 56))
    db = Store(tmp_path / "test.db", 4096, 1)
    yield SQLiteFS(db)
    db.close()


def test_handle_survives_rename_and_recreation(fs):
    fh = fs.create("/old", 0o640)
    fs.write("/old", b"v1", 0, fh)
    other = fs.open("/old", os.O_RDWR)
    fs.rename("/old", "/new")
    new_fh = fs.create("/old", 0o600)
    fs.write("/old", b"v2", 0, new_fh)
    assert fs.read("/old", 2, 0, fh) == b"v1"
    assert fs.getattr("/old", other)["st_ino"] == fs.getattr("/new")["st_ino"]
    fs.write("/old", b"!", 2, other)
    assert fs.read("/new", 3, 0, fh) == b"v1!"
    assert fs.read("/old", 3, 0, new_fh) == b"v2"
    assert fs.release("/old", other) == 0


def test_attributes_and_directories(fs):
    fs.mkdir("/dir", 0o750)
    fs.create("/dir/f", 0o640)
    assert fs.readdir("/", 0) == [".", "..", "dir"]
    assert fs.readdir("/dir", 0) == [".", "..", "f"]
    before = fs.getattr("/dir/f")
    assert before["st_mode"] == stat.S_IFREG | 0o640
    assert (before["st_uid"], before["st_gid"]) == (12, 34)
    fs.chmod("/dir/f", 0o600)
    fs.chown("/dir/f", 99, -1)
    fs.utimens("/dir/f", (42.5, 1200))
    after = fs.getattr("/dir/f")
    assert after["st_mode"] == stat.S_IFREG | 0o600
    assert (after["st_uid"], after["st_gid"]) == (99, 34)
    assert (after["st_atime"], after["st_mtime"]) == (42.5, 1200)
    assert after["st_ctime"] >= before["st_ctime"]
    fs.chown("/dir/f", -1, 200)
    assert fs.getattr("/dir/f")["st_gid"] == 200
    start = time.time()
    fs.utimens("/dir/f", None)
    assert fs.getattr("/dir/f")["st_mtime"] >= start
    fs.unlink("/dir/f")
    fs.rmdir("/dir")
    assert fs.readdir("/", 0) == [".", ".."]


def test_read_write_and_truncate(fs):
    fh = fs.create("/f", 0o600)
    fs.utimens("/f", (1, 2))
    assert fs.write("/f", b"", 4096, fh) == 0
    assert fs.getattr("/f")["st_size"] == 0
    assert fs.getattr("/f")["st_mtime"] == 2
    assert fs.write("/f", b"abcd", 3, fh) == 4
    assert fs.getattr("/f")["st_mtime"] > 2
    assert fs.read("/f", 10, 0, fh) == b"\0\0\0abcd"
    assert fs.getattr("/f")["st_atime"] > 1
    assert fs.read("/f", 2, 4, fh) == b"bc"
    assert fs.read("/f", 1, 7, fh) == b""
    assert fs.read("/f", 1, 8, fh) == b""
    fs.truncate("/f", 4, fh)
    fs.truncate("/f", 7)
    assert fs.read("/f", 9, 3, fh) == b"a\0\0\0"
    fs.open("/f", os.O_RDWR | os.O_TRUNC)
    assert fs.getattr("/f")["st_size"] == 0


@pytest.mark.parametrize(("call", "code"), [
    (lambda fs: fs.open("/missing", os.O_RDONLY), errno.ENOENT),
    (lambda fs: fs.mkdir("/dir/f", 0o700), errno.EEXIST),
    (lambda fs: fs.readdir("/dir/f", 0), errno.ENOTDIR),
    (lambda fs: fs.open("/dir", os.O_RDONLY), errno.EISDIR),
    (lambda fs: fs.unlink("/dir"), errno.EISDIR),
    (lambda fs: fs.truncate("/dir", 0), errno.EISDIR),
    (lambda fs: fs.rmdir("/dir"), errno.ENOTEMPTY),
    (lambda fs: fs.rename("/dir", "/dir/b"), errno.EINVAL),
])
def test_kernel_errors(fs, call, code):
    fs.mkdir("/dir", 0o700)
    fs.create("/dir/f", 0o600)
    with pytest.raises(FuseOSError) as exc:
        call(fs)
    assert exc.value.errno == code
