"""Демонстрация на запущенном стенде. Переходы выполняет только worker."""
import hashlib
import json
import os
import subprocess
import sys
import time
from uuid import uuid4

from hybrid.config import Settings
from hybrid.warm import WarmMount


def cli(*args):
    out = subprocess.check_output([sys.executable, "-m", "hybrid", *args], text=True)
    return json.loads(out)


def main():
    if not __debug__:
        raise SystemExit(
            "Запустите Python без оптимизации (-O, -OO, PYTHONOPTIMIZE), "
            "чтобы работали проверки assert."
        )

    cfg = Settings.from_env()
    warm = WarmMount(cfg)
    assert warm.available(), "Сначала дождитесь healthy в docker-compose ps"
    name = "demo-" + uuid4().hex[:12]
    source, dest = cfg.exchange / (name + ".in"), cfg.exchange / (name + ".out")
    data = os.urandom(65536)
    checksum = hashlib.sha256(data).hexdigest()
    source.write_bytes(data)
    observed = []

    def observe():
        item = cli("status", name)
        if not observed or item["tier"] != observed[-1]:
            observed.append(item["tier"])
            print(name, item["tier"], f"возраст {item['age_seconds']:.2f} с")
            if item["tier"] == "WARM":
                obj = warm.s3.get_object(Bucket=cfg.bucket, Key=item["key"])
                with obj["Body"] as body:
                    assert body.read() == data
                print("Проверено через S3:", item["key"])
        return item

    try:
        cli("put", name, source.name)
        deadline = time.monotonic() + cfg.cold_seconds + 2 * (cfg.scan + cfg.mount_timeout)
        while observe()["tier"] != "COLD":
            if time.monotonic() >= deadline:
                raise TimeoutError("Не дождались автоматического переноса")
            time.sleep(cfg.scan / 2)
        start = time.monotonic()
        cli("get", name, dest.name)
        elapsed = time.monotonic() - start
        result = observe()
        assert observed == ["HOT", "WARM", "COLD", "HOT"]
        assert elapsed >= cfg.restore_delay
        assert result["reads"] == 1
        assert result["sha256"] == hashlib.sha256(dest.read_bytes()).hexdigest() == checksum
        assert dest.read_bytes() == data
        print(f"Восстановление {elapsed:.2f} с, SHA-256 {checksum}")
    finally:
        source.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
