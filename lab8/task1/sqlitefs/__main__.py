"""Запуск FUSE в основном процессе или отдельная проверка монтирования."""

import argparse
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from fuse import FUSE

from .config import Config
from .operations import SQLiteFS
from .store import Store


def check(root: Path):
    if not os.path.ismount(root):
        raise RuntimeError(f"T1_MOUNTPOINT={root} не смонтирован")
    dev = root.stat().st_dev
    device = f"{os.major(dev)}:{os.minor(dev)}"
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    if not any(row.split()[2] == device and " - fuse.sqlitefs " in row for row in mounts):
        raise RuntimeError(f"T1_MOUNTPOINT={root} не принадлежит SQLiteFS")
    os.listdir(root)


def serve(config: Config):
    root = config.mountpoint
    if root.exists() and (not root.is_dir() or root.is_mount() or any(root.iterdir())):
        raise ValueError(f"T1_MOUNTPOINT={root} должен быть пустым каталогом")
    print(f"SQLiteFS · {config}")
    root.mkdir(parents=True, exist_ok=True)
    config.database.parent.mkdir(parents=True, exist_ok=True)
    with closing(Store(config.database, config.chunk_size, config.timeout)) as store:
        # В foreground libfuse обрабатывает SIGINT и SIGTERM и размонтирует ФС
        # перед возвратом из fuse_main. SQLite обслуживает один поток.
        FUSE(
            SQLiteFS(store), str(root), foreground=True, nothreads=True,
            default_permissions=True, use_ino=True, subtype="sqlitefs", fsname="sqlitefs",
        )
    if root.is_mount():
        raise RuntimeError(f"Не удалось размонтировать {root}")
    print(f"Размонтировано {root}, база закрыта")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="проверить готовность")
    args = parser.parse_args()
    try:
        config = Config.load(os.environ)
        if args.check:
            check(config.mountpoint)
        else:
            serve(config)
    except (ValueError, RuntimeError, OSError, sqlite3.Error) as exc:
        sys.exit(f"Ошибка SQLiteFS: {exc}")


if __name__ == "__main__":
    main()
