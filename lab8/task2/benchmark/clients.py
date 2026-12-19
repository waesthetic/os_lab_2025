"""Два адаптера. Все имена объектов — плоские, с префиксом прогона."""
import os
from contextlib import closing, contextmanager
from pathlib import Path


def mounted(path: Path, fd: int) -> bool:
    # Проверяем именно открытый каталог. При размонтировании старый fd
    # не перенаправит запись в локальный каталог под точкой монтирования.
    info = Path(f"/proc/self/fdinfo/{fd}")
    if not info.exists():
        return False
    mount_id = next(line.split()[1] for line in info.read_text().splitlines()
                    if line.startswith("mnt_id:"))
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, fs = line.split(" - ", 1)
        if fields.split()[0] == mount_id and fields.split()[4] == str(path):
            return fs.split()[0].split(".")[0] == "fuse"
    return False


class FileClient:
    def __init__(self, path: Path):
        self.path = path

    def __enter__(self):
        self.fd = os.open(self.path, os.O_DIRECTORY)
        try:
            if not mounted(self.path, self.fd):
                raise RuntimeError(f"Нет монтирования FUSE в {self.path}")
        except BaseException:
            os.close(self.fd)
            raise
        return self

    def __exit__(self, *exc):
        os.close(self.fd)

    def put(self, key: str, data: bytes) -> None:
        fd = os.open(key, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=self.fd)
        with os.fdopen(fd, "wb") as file:
            if file.write(data) != len(data):
                raise IOError("Короткая запись")

    def read(self, key: str) -> bytes:
        with os.fdopen(os.open(key, os.O_RDONLY, dir_fd=self.fd), "rb") as file:
            return file.read()

    def stat(self, key: str) -> int:
        return os.stat(key, dir_fd=self.fd).st_size

    def delete(self, key: str) -> None:
        os.unlink(key, dir_fd=self.fd)

    @contextmanager
    def reader(self, key: str):
        fd = os.open(key, os.O_RDONLY, dir_fd=self.fd)
        try:
            class Reader:
                def read_at(self, offset: int, size: int) -> bytes:
                    return os.pread(fd, size, offset)
            yield Reader()
        finally:
            os.close(fd)


class S3Client:
    def __init__(self, s3, bucket: str):
        self.s3 = s3
        self.bucket = bucket

    def put(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data)

    def read(self, key: str, **params) -> bytes:
        reply = self.s3.get_object(Bucket=self.bucket, Key=key, **params)
        with closing(reply["Body"]) as stream:
            return stream.read()

    def stat(self, key: str) -> int:
        try:
            return self.s3.head_object(Bucket=self.bucket, Key=key)["ContentLength"]
        except self.s3.exceptions.ClientError as error:
            if error.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
                raise FileNotFoundError(key) from error
            raise

    def delete(self, key: str) -> None:
        self.s3.delete_object(Bucket=self.bucket, Key=key)

    @contextmanager
    def reader(self, key: str):
        client = self

        class Reader:
            def read_at(self, offset: int, size: int) -> bytes:
                return client.read(key, Range=f"bytes={offset}-{offset + size - 1}")
        yield Reader()
