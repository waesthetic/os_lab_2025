"""CLI управления хранилищем. Результаты JSON — в stdout, ошибки — в stderr."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .config import Settings
from .manager import Manager
from .warm import WarmMount


def main() -> int:
    parser = argparse.ArgumentParser(description="Гибридное хранилище")
    commands = parser.add_subparsers(dest="command", required=True)
    for action in ("put", "get"):
        cmd = commands.add_parser(action)
        cmd.add_argument("name", metavar="NAME")
        cmd.add_argument("file", type=Path, metavar="FILE", help="имя файла в каталоге обмена")
    commands.add_parser("status").add_argument("name", nargs="?", metavar="NAME")
    commands.add_parser("migrate")
    args = parser.parse_args()
    try:
        cfg = Settings.from_env()
        manager = Manager(cfg, WarmMount(cfg))
        if args.command == "status":
            result = manager.status(args.name)
        elif args.command == "migrate":
            manager.recover()
            result = manager.migrate()
        else:
            if args.command == "put":
                manager.put(args.name, args.file)
            else:
                manager.get(args.name, args.file)
            result = manager.status(args.name)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return int(args.command == "migrate" and any("error" in row for row in result))
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
