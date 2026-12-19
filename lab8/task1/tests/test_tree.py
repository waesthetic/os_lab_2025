import errno
import stat

import pytest

from sqlitefs.store import Store

DIR = stat.S_IFDIR | 0o750
FILE = stat.S_IFREG | 0o640


@pytest.fixture
def db(tmp_path):
    store = Store(tmp_path / "fs.db", 4096, 1)
    yield store
    store.close()


def test_single_root(db):
    root = db.lookup("/")
    assert stat.S_ISDIR(db.stat(root)["st_mode"])
    assert db.stat(root)["st_nlink"] == 2
    with pytest.raises(FileExistsError):
        db.create("/", DIR, 1, 2)
    with pytest.raises(OSError) as exc:
        db.remove("/", directory=True)
    assert exc.value.errno == errno.EBUSY
    assert db.children(root) == []


def test_names_and_links(db):
    root = db.lookup("/")
    folder = db.create("/a", DIR, 3, 5)
    file = db.create("/file", FILE, 10, 11)
    assert db.create("/a/file", FILE, 3, 5) != file
    with pytest.raises(FileExistsError):
        db.create("/file", DIR, 3, 5)
    with pytest.raises(FileExistsError):
        db.create("/a", FILE, 3, 5)
    assert db.children(root) == ["a", "file"]
    assert db.children(folder) == ["file"]
    assert db.stat(root)["st_nlink"] == 3
    assert db.stat(folder)["st_nlink"] == 2
    assert db.stat(file)["st_nlink"] == 1
    assert db.stat(file)["st_uid"] == 10
    assert db.stat(file)["st_gid"] == 11
    assert db.stat(file)["st_mode"] == FILE
    with pytest.raises(NotADirectoryError):
        db.lookup("/file/x")
    with pytest.raises(FileNotFoundError):
        db.create("/absent/x", FILE, 0, 0)


def test_empty_directory_only(db):
    db.create("/a", DIR, 1, 2)
    db.create("/a/x", FILE, 1, 2)
    with pytest.raises(OSError) as exc:
        db.remove("/a", directory=True)
    assert exc.value.errno == errno.ENOTEMPTY
    with pytest.raises(IsADirectoryError):
        db.remove("/a", directory=False)
    with pytest.raises(NotADirectoryError):
        db.remove("/a/x", directory=True)
    db.remove("/a/x", directory=False)
    db.remove("/a", directory=True)
    assert db.stat(db.lookup("/"))["st_nlink"] == 2


def test_cycle_rollback(db):
    db.create("/a", DIR, 1, 2)
    before = db.create("/a/b", DIR, 1, 2)
    with pytest.raises(OSError) as error:
        db.rename("/a", "/a/b/c")
    assert error.value.errno == errno.EINVAL
    assert db.lookup("/a/b") == before
    assert db.children(before) == []


def test_move_tree_and_replace_empty_dir(db):
    db.create("/a", DIR, 1, 2)
    sub = db.create("/a/b", DIR, 1, 2)
    leaf = db.create("/a/b/c", FILE, 1, 2)
    target = db.create("/target", DIR, 3, 4)
    db.create("/target/b", DIR, 3, 4)
    db.rename("/a/b", "/target/b")
    assert db.lookup("/target/b") == sub
    assert db.lookup("/target/b/c") == leaf
    assert db.stat(target)["st_nlink"] == 3
    assert db.stat(db.lookup("/a"))["st_nlink"] == 2
    with pytest.raises(FileNotFoundError):
        db.lookup("/a/b")


def test_rename_checks_both_types_and_contents(db):
    db.create("/a", DIR, 1, 2)
    db.create("/b", DIR, 1, 2)
    file = db.create("/a/x", FILE, 1, 2)
    with pytest.raises(NotADirectoryError):
        db.rename("/b", "/a/x")
    with pytest.raises(IsADirectoryError):
        db.rename("/a/x", "/b")
    with pytest.raises(OSError) as exc:
        db.rename("/b", "/a")
    assert exc.value.errno == errno.ENOTEMPTY
    assert db.lookup("/a/x") == file
    assert db.children(db.lookup("/b")) == []


def test_rename_file_over_file(db):
    src = db.create("/src", FILE, 10, 11)
    dst = db.create("/dst", FILE, 3, 5)
    db.rename("/src", "/src")
    db.rename("/src", "/dst")
    assert db.lookup("/dst") == src
    assert db.children(db.lookup("/")) == ["dst"]
    with pytest.raises(FileNotFoundError):
        db.stat(dst)


def test_reopen_and_reject_wrong_chunk_size(tmp_path):
    path = tmp_path / "fs.db"
    db = Store(path, 4096, 1)
    root = db.lookup("/")
    file = db.create("/x", FILE, 3, 4)
    db.close()
    with pytest.raises(ValueError, match="CHUNK_SIZE"):
        Store(path, 8192, 1)
    reopened = Store(path, 4096, 1)
    try:
        assert reopened.lookup("/") == root
        assert reopened.lookup("/x") == file
        assert reopened.stat(file)["st_mode"] == FILE
    finally:
        reopened.close()
