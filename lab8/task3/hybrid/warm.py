"""Жизненный цикл s3fs. Содержимое обычного каталога под WARM не используется."""
import logging
import os
import subprocess
import sys
from contextlib import contextmanager
from functools import cached_property
from pathlib import Path
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .config import Settings


class WarmMount:
    def __init__(self, cfg: Settings):
        self.cfg = cfg
        self.ready = cfg.catalog / "warm.ready"

    @cached_property
    def s3(self):
        cfg = self.cfg
        return boto3.client(
            "s3", endpoint_url=cfg.endpoint, region_name=cfg.region,
            aws_access_key_id=cfg.access_key, aws_secret_access_key=cfg.secret_key,
            config=Config(
                connect_timeout=cfg.s3_timeout, read_timeout=cfg.s3_timeout,
                retries={"mode": "standard", "total_max_attempts": cfg.s3_retries},
                s3={"addressing_style": "path"},
            ),
        )

    def check_bucket(self):
        self.s3.head_bucket(Bucket=self.cfg.bucket)

    def mount_id(self):
        """ID реального s3fs из таблицы монтирований текущего контейнера."""
        path = str(self.cfg.warm).replace(" ", r"\040")
        proc = Path("/proc/self/mountinfo")
        if not proc.is_file():
            return None
        with proc.open() as info:
            for line in info:
                fields = line.split()
                if fields[4] == path and " - fuse.s3fs " in line:
                    return fields[0]
        return None

    def available(self) -> bool:
        try:
            with self.open():
                return True
        except OSError:
            return False

    @contextmanager
    def open(self, *, probe=False):
        try:
            mounted = self.mount_id()
            if not mounted or (not probe and self.ready.read_text() != mounted):
                raise OSError("Монтирование не проверено")
            self.check_bucket()
            fd = os.open(self.cfg.warm, os.O_DIRECTORY | os.O_NOFOLLOW)
        except (OSError, ClientError, BotoCoreError) as exc:
            raise OSError("WARM недоступен") from exc
        # Дескриптор закрепляет именно это монтирование. Проверяем его mnt_id
        # после open, чтобы даже при umount в соседнем процессе не писать под него.
        try:
            os.fstat(fd)
            fields = Path(f"/proc/self/fdinfo/{fd}").read_text().split()
            if fields[fields.index("mnt_id:") + 1] != mounted:
                raise OSError("WARM не смонтирован через s3fs")
            yield Path(f"/proc/self/fd/{fd}")
        finally:
            os.close(fd)

    def probe(self):
        with self.open(probe=True) as root:
            data = os.urandom(64)
            path = root / ("probe-" + uuid4().hex)
            try:
                path.write_bytes(data)
                if path.read_bytes() != data:
                    raise OSError("Проверка чтения через s3fs не прошла")
                response = self.s3.get_object(Bucket=self.cfg.bucket, Key=path.name)
                with response["Body"] as body:
                    if body.read() != data:
                        raise OSError("Проверка пробного объекта в S3 не прошла")
            finally:
                path.unlink(missing_ok=True)

    def ensure(self) -> bool:
        cfg = self.cfg
        # Занятая точка и оставшееся после ENOTCONN монтирование требуют
        # успешного снятия перед новой попыткой подключения.
        if not self.try_close():
            return False
        try:
            try:
                self.check_bucket()
            except ClientError as exc:
                if exc.response["ResponseMetadata"]["HTTPStatusCode"] != 404:
                    raise
                self.s3.create_bucket(Bucket=cfg.bucket)
                self.check_bucket()
            cfg.warm.mkdir(parents=True, exist_ok=True)
            subprocess.run([
                "s3fs", cfg.bucket, str(cfg.warm), "-o", "use_path_request_style",
                "-o", f"url={cfg.endpoint}", "-o", f"endpoint={cfg.region}",
                "-o", f"connect_timeout={cfg.s3_timeout}", "-o", f"retries={cfg.s3_retries}",
                "-o", f"readwrite_timeout={cfg.s3_timeout}",
            ], check=True, timeout=cfg.mount_timeout,
                env=dict(os.environ, AWSACCESSKEYID=cfg.access_key, AWSSECRETACCESSKEY=cfg.secret_key))
            mounted = self.mount_id()
            if not mounted:
                raise OSError("s3fs не создал монтирование")
            subprocess.run([sys.executable, "-m", "hybrid.warm", "probe"],
                           check=True, timeout=cfg.mount_timeout)
            if self.mount_id() != mounted:
                raise OSError("WARM исчез во время проверки")
            self.ready.write_text(mounted)
            logging.info("WARM смонтирован, чтение проверено через s3fs и S3")
            return True
        except (OSError, ClientError, BotoCoreError, subprocess.SubprocessError) as exc:
            logging.warning("Проверка WARM не прошла (%s)", type(exc).__name__)
            self.try_close()
            return False

    def try_close(self) -> bool:
        try:
            self.close()
        except (OSError, subprocess.SubprocessError) as exc:
            logging.warning("Не удалось размонтировать WARM: %s", exc)
            return False
        return True

    def close(self) -> None:
        self.ready.unlink(missing_ok=True)
        if self.mount_id():
            subprocess.run(["fusermount", "-u", str(self.cfg.warm)],
                           check=True, timeout=self.cfg.mount_timeout)
            if self.mount_id():
                raise OSError("Точка WARM всё ещё смонтирована")
            logging.info("WARM размонтирован")


if __name__ == "__main__":
    mount = WarmMount(Settings.from_env())
    if sys.argv[1:] == ["health"]:
        sys.exit(0 if mount.available() else 1)
    if sys.argv[1:] == ["probe"]:
        mount.probe()
