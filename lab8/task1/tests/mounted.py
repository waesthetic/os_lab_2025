"""Два этапа сквозной проверки с пересозданием контейнера между ними."""

import argparse
import errno
import hashlib
import os
import stat
from pathlib import Path


def check_attributes(path, size):
    attrs = path.stat()
    assert stat.S_ISREG(attrs.st_mode)
    assert stat.S_IMODE(attrs.st_mode) == 0o640
    assert (attrs.st_uid, attrs.st_gid) == (1234, 2345)
    assert (attrs.st_atime, attrs.st_mtime) == (1_600_000_000, 1_600_000_100)
    assert attrs.st_size == size


def main():
    if not __debug__:
        raise SystemExit(
            "Запустите Python без оптимизации (-O, -OO, PYTHONOPTIMIZE), "
            "чтобы работали проверки assert."
        )

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["write", "verify"])
    args = parser.parse_args()
    root = Path(os.environ["MOUNTPOINT"])
    assert os.path.ismount(root), f"{root} не смонтирован"
    block = int(os.environ["CHUNK_SIZE"])
    original = bytes(range(256)) * (block // 256 + 2)
    boundary = block - 1
    expected = original[:boundary] + b"A\0B" + original[boundary + 3:] + b"END"
    expected += bytes(block * 2) + b"!"
    area = root / ".sqlitefs-check"
    moved = area / "moved"
    path = moved / "sub" / "data.bin"

    if args.mode == "write":
        area.mkdir()  # Не перезаписываем данные, оставшиеся после прерванной проверки.
        old = area / "original"
        (old / "sub").mkdir(parents=True)
        with (old / "sub" / "data.bin").open("x+b", buffering=0) as stream:
            assert stream.write(original) == len(original)
            assert os.pread(stream.fileno(), len(original), 0) == original
            assert os.pwrite(stream.fileno(), b"A\0B", boundary) == 3
            old.rename(moved)
            # У открытого файла поменялся путь, но остался тот же дескриптор.
            assert os.pread(stream.fileno(), 3, boundary) == b"A\0B"
            assert stream.fileno() >= 0 and os.fstat(stream.fileno()).st_ino == path.stat().st_ino
        with path.open("ab") as stream:
            stream.write(b"END")
        with path.open("r+b") as stream:
            stream.seek(2 * block, os.SEEK_END)
            stream.write(b"!")
        try:
            path.parent.rmdir()
        except OSError as exc:
            assert exc.errno == errno.ENOTEMPTY
        else:
            raise AssertionError("rmdir удалил непустой каталог")
        path.chmod(0o640)
        os.chown(path, 1234, 2345)
        os.utime(path, (1_600_000_000, 1_600_000_100))

    check_attributes(path, len(expected))
    data = path.read_bytes()
    assert data == expected
    print(f"{args.mode} OK · {len(data)} байт · SHA-256 {hashlib.sha256(data).hexdigest()}")

    if args.mode == "write":
        # Вернуть исходный atime после чтения для проверки на новом монтировании.
        os.utime(path, (1_600_000_000, 1_600_000_100))
    else:
        os.truncate(path, block)
        os.truncate(path, block + 2)
        assert path.read_bytes() == expected[:block] + b"\0\0"
        path.unlink()
        path.parent.rmdir()
        moved.rmdir()
        area.rmdir()
        assert not area.exists()
        print("truncate, unlink, rmdir OK")


if __name__ == "__main__":
    main()
