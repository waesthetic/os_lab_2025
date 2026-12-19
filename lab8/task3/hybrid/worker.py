"""Фоновый проход и восстановление WARM после потери подключения."""
import logging
import signal
from threading import Event

from .catalog import locked
from .config import Settings
from .manager import Manager
from .warm import WarmMount


def start(warm, cfg, wait):
    for attempt in range(1, cfg.attempts + 1):
        if warm.ensure():
            return True
        logging.warning("WARM: попытка %d из %d", attempt, cfg.attempts)
        if attempt == cfg.attempts or wait(cfg.retry_delay):
            break
    return False


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = Settings.from_env()
    except ValueError as exc:
        logging.error("%s", exc)
        return 1
    logging.info("Настройки: %s", cfg)
    stopped = Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stopped.set())

    warm = WarmMount(cfg)
    manager = Manager(cfg, warm)
    try:
        with locked(cfg):
            if not start(warm, cfg, stopped.wait):
                logging.error("Не удалось запустить WARM. Проверьте MinIO и /dev/fuse")
                return 1
        while not stopped.is_set():
            if not warm.available():
                logging.warning("WARM недоступен. Повторное подключение")
                with locked(cfg):
                    restored = warm.ensure()
                if not restored:
                    stopped.wait(cfg.retry_delay)
                    continue
            manager.recover()
            for item in manager.migrate():
                if "error" in item:
                    logging.error("Перенос %r: %s", item["name"], item["error"])
            stopped.wait(cfg.scan)
    finally:
        with locked(cfg):
            unmounted = warm.try_close()
    return 0 if unmounted else 1


if __name__ == "__main__":
    raise SystemExit(main())
