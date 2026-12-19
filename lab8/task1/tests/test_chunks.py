import errno
import sqlite3
import stat

import pytest

from sqlitefs.store import Store


@pytest.fixture
def file(tmp_path):
    db = Store(tmp_path / "fs.db", 4096, 1)
    ino = db.create("/x", stat.S_IFREG | 0o600, 1, 2)
    yield db, ino
    db.close()


def test_truncate_regrow(file):
    db, ino = file

    def read_at(offset, size):
        return db.read(ino, offset, size)

    assert db.write(ino, 4095, b"ABC") == 3
    db.truncate(ino, 4096)
    assert read_at(4095, 3) == b"A"
    db.truncate(ino, 4098)
    assert read_at(4095, 3) == b"A\x00\x00"


def test_regrow_inside_chunk_and_beyond_eof(file):
    db, ino = file
    db.write(ino, 0, b"abc" * 3000)
    db.truncate(ino, 4)
    db.write(ino, 9, b"!")
    assert db.read(ino, 0, 100) == b"abca" + bytes(5) + b"!"
    db.truncate(ino, 0)
    db.truncate(ino, 9000)
    assert db.read(ino, 0, 9999) == bytes(9000)


def test_overwrite_keeps_neighbors_and_holes(file):
    db, ino = file
    data = bytes(range(256)) * 40
    db.write(ino, 0, data)
    db.write(ino, 4094, b"Hello")
    assert db.read(ino, 0, len(data)) == data[:4094] + b"Hello" + data[4099:]
    db.write(ino, 10**9, b"end")
    assert db.read(ino, 10**9 - 5000, 5010) == bytes(5000) + b"end"
    assert db.stat(ino)["st_size"] == 10**9 + 3
    assert db.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 4


def test_chunk_size_and_contents_survive_reopen(tmp_path):
    path = tmp_path / "fs.db"
    db = Store(path, 512, 1)
    ino = db.create("/x", stat.S_IFREG, 0, 0)
    db.write(ino, 511, b"XY")
    db.close()
    reopened = Store(path, 512, 1)
    try:
        assert reopened.read(reopened.lookup("/x"), 510, 5) == b"\0XY"
        reopened.remove("/x", directory=False)
        assert reopened.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
    finally:
        reopened.close()


def test_metadata_failure_rolls_back_bytes(file):
    db, ino = file
    db.write(ino, 0, b"abc")
    db.db.execute("""
        CREATE TRIGGER reject_size BEFORE UPDATE OF size ON nodes
        BEGIN SELECT RAISE(ABORT, 'no size change'); END
    """)
    with pytest.raises(sqlite3.IntegrityError):
        db.write(ino, 0, b"replaced")
    assert db.read(ino, 0, 10) == b"abc"
    assert db.stat(ino)["st_size"] == 3


@pytest.mark.parametrize("operation", [
    lambda db, ino: db.read(ino, -1, 1),
    lambda db, ino: db.read(ino, 0, -1),
    lambda db, ino: db.write(ino, -1, b"x"),
    lambda db, ino: db.truncate(ino, -2),
])
def test_negative_range_is_invalid(file, operation):
    with pytest.raises(OSError) as exc:
        operation(*file)
    assert exc.value.errno == errno.EINVAL
