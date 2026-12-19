"""Жизненный цикл двух монтирований внутри контейнера."""
import json
import os
import signal
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from .clients import FileClient, S3Client
from .config import load

READY = Path("/run/benchmark-ready")


def sdk(cfg):
    import boto3
    from botocore.config import Config

    s3 = boto3.client(
        "s3", endpoint_url=cfg.endpoint, region_name=cfg.region,
        aws_access_key_id=cfg.access, aws_secret_access_key=cfg.secret,
        config=Config(
            s3={"addressing_style": "path"}, connect_timeout=cfg.io_timeout,
            read_timeout=cfg.io_timeout, retries={"total_max_attempts": cfg.sdk_attempts},
        ),
    )
    return closing(s3)


def ensure_bucket(s3, bucket, interval):
    from botocore.exceptions import ClientError, ConnectionError, HTTPClientError

    # Общий предел старта действует также на монтирование и пробу.
    while True:
        try:
            s3.head_bucket(Bucket=bucket)
            return
        except ClientError as error:
            status = error.response["ResponseMetadata"]["HTTPStatusCode"]
            if status == 404:
                s3.create_bucket(Bucket=bucket)
                return
            if status < 500:
                raise
        except (ConnectionError, HTTPClientError):
            pass
        time.sleep(interval)


def available(path):
    try:
        with FileClient(path):
            return True
    except (OSError, RuntimeError):
        return False


def check(cfg):
    return READY.exists() and all(available(path) for path in cfg.mounts.values())


def probe(cfg, s3):
    for name, path in cfg.mounts.items():
        key = f"probe-{name}-{uuid4().hex}"
        data = os.urandom(256)
        with FileClient(path) as client:
            client.put(key, data)
            try:
                if client.read(key) != data or s3.read(key) != data:
                    raise RuntimeError(f"Данные {name} не совпадают с S3")
            finally:
                s3.delete(key)


def commands(cfg):
    return {
        "s3fs": [
            "s3fs", cfg.bucket, str(cfg.mounts["s3fs"]), "-f",
            "-o", f"url={cfg.endpoint},use_path_request_style,endpoint={cfg.region}",
            "-o", f"stat_cache_expire={cfg.s3fs_stat_ttl},retries={cfg.s3fs_retries}",
            "-o", f"connect_timeout={cfg.io_timeout},readwrite_timeout={cfg.io_timeout}",
        ],
        "goofys": [
            "goofys", "-f", "--endpoint", cfg.endpoint, "--region", cfg.region,
            "--stat-cache-ttl", f"{cfg.goofys_stat_ttl}s",
            "--type-cache-ttl", f"{cfg.goofys_type_ttl}s",
            "--http-timeout", f"{cfg.io_timeout}s",
            cfg.bucket, str(cfg.mounts["goofys"]),
        ],
    }


def stop(signum, frame):
    if signum == signal.SIGALRM:
        raise SystemExit("Истёк T2_START_TIMEOUT при запуске MinIO или FUSE")
    raise SystemExit(0)


def unmount(cfg, processes):
    # Оба клиента сами снимают монтирование при SIGTERM.
    for proc in processes.values():
        if proc.poll() is None:
            proc.terminate()
    timeout = cfg.stop_timeout / (2 * len(processes) + 1)
    for name, proc in processes.items():
        path = str(cfg.mounts[name])
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            print(f"{name}: процесс задержался после SIGTERM, завершаю его")
            proc.kill()
            proc.wait(timeout=timeout)
        # После аварийного выхода каталог может выдавать ENOTCONN при stat.
        info = Path("/proc/self/mountinfo")
        if any(line.split()[4] == path for line in info.read_text().splitlines()):
            subprocess.run(["fusermount", "-u", path], timeout=timeout, check=True)
        print(f"{name} размонтирован")


def serve(cfg):
    print(json.dumps(cfg.public, sort_keys=True))
    READY.unlink(missing_ok=True)
    processes = {}
    env = dict(os.environ, AWS_ACCESS_KEY_ID=cfg.access, AWS_SECRET_ACCESS_KEY=cfg.secret,
               AWS_EC2_METADATA_DISABLED="true")
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGALRM):
        signal.signal(sig, stop)
    signal.alarm(cfg.start_timeout)
    try:
        with sdk(cfg) as s3:
            ensure_bucket(s3, cfg.bucket, cfg.poll_interval)
            for name, args in commands(cfg).items():
                path = cfg.mounts[name]
                path.mkdir(exist_ok=True)
                processes[name] = subprocess.Popen(args, env=env)
                while not available(path):
                    if processes[name].poll() is not None:
                        raise RuntimeError(f"Не удалось смонтировать {name}")
                    time.sleep(cfg.poll_interval)
            probe(cfg, S3Client(s3, cfg.bucket))
        signal.alarm(0)
        READY.touch()
        print("s3fs и goofys готовы. Запись через FUSE подтверждена через S3.")
        while True:
            if any(p.poll() is not None for p in processes.values()) or not check(cfg):
                raise RuntimeError("Утрачено монтирование FUSE")
            time.sleep(cfg.poll_interval)
    finally:
        signal.alarm(0)
        READY.unlink(missing_ok=True)
        unmount(cfg, processes)


if __name__ == "__main__":
    try:
        settings = load()
        if "--check" in sys.argv:
            raise SystemExit(0 if check(settings) else 1)
        serve(settings)
    except (ValueError, RuntimeError) as err:
        raise SystemExit(str(err))
    except Exception as err:
        raise SystemExit(f"Сбой запуска или остановки стенда: {type(err).__name__}")
