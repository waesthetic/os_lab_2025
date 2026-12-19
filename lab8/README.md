# ЛР8. Файловые системы FUSE и гибридное хранилище

**На подготовленном Mac** запустите OrbStack и переходите к заданиям 1–3. Каждый блок начинайте из `lab8/` в новом терминале. Интернет и PFS для показа не нужны. У каждого задания свои сеть и тома, у второго и третьего — отдельные серверы MinIO.

## Подготовка с нуля

Стенд проверен на Apple M4 с OrbStack 2.2.5 и Docker Compose 5.5.0. Монтирование выполняется внутри Linux ARM64 через `/dev/fuse` и `SYS_ADMIN`. Устанавливать macFUSE не требуется.

1. Пока есть интернет, по очереди зайдите в `task1/`, `task2/` и `task3/`. В каждом каталоге выполните `test -f .env || cp .env.example .env` и `chmod 600 .env`. Существующие настройки сохранятся.
2. При первой настройке задайте в локальных `.env` разные пары ключей MinIO. В [задании 2](task2/.env.example) заполните `T2_ACCESS_KEY` и `T2_SECRET_KEY`, в [задании 3](task3/.env.example) — `T3_S3_ACCESS_KEY` и `T3_S3_SECRET_KEY`. Для каждого значения подойдёт отдельный результат `openssl rand -hex 16`.
3. В каждом каталоге выполните команды ниже. Дождитесь `healthy` у приложения, затем выполните `docker-compose down` перед переходом к следующему заданию.

```sh
docker-compose config --quiet
docker-compose up --build -d
docker-compose ps
```

Для запуска с журналом в текущем терминале используйте `docker-compose up --build`, а проверку и остановку выполняйте во втором терминале из того же каталога.

Сборка использует `python:3.12-slim-bookworm` и для goofys — `golang:1.23.12-bookworm`. Для защиты сохраните в OrbStack образы `lab8-task1-sqlitefs`, `lab8-task2-benchmark`, `os-lab8-task3-app` и `bitnamilegacy/minio:2025.7.23`. До защиты пройдите блоки ниже на этом же Mac. Флаги `--no-build --pull never` исключают сборку и скачивание при запуске.

## 1. SQLiteFS и повторное монтирование

```sh
cd task1
docker-compose up -d --no-build --pull never --wait
docker-compose ps
docker-compose exec sqlitefs python -m sqlitefs --check
docker-compose exec -T sqlitefs python tests/mounted.py write
docker-compose down
docker-compose up -d --no-build --pull never --wait
docker-compose exec -T sqlitefs python tests/mounted.py verify
docker-compose down
```

Сравните SHA-256 до и после пересоздания контейнера. В проверенном прогоне совпали все 12 804 байта и атрибуты. После обрезки и расширения файла хвост заполнился нулями. Прошли 52 теста, покрытие строк — **92,73%**.

Для ручного показа перед остановкой выполните `docker-compose exec sqlitefs sh`, затем `cd "$MOUNTPOINT"`. [Пример с mkdir, cat, mv и stat](task1/README.md) завершается командой `exit`.

## 2. s3fs, goofys и boto3 на одном MinIO

```sh
cd task2
docker-compose up -d --no-build --pull never --wait
docker-compose ps
docker-compose exec benchmark python -m benchmark.runtime --check
docker-compose exec benchmark python -m benchmark --demo
docker-compose down
```

Демо выполняет 21 серию. Для полного опыта перед остановкой выполните `docker-compose exec benchmark python -m benchmark` при выключенных остальных стендах и без параллельных сборок. Новые результаты появятся в `task2/runs/`.

В [полном опыте](task2/REPORT.md) прошли **63 серии и 46 800 операций** без ошибок и несовпадений. На последовательном чтении лидировал boto3 с 868,6 MB/s. IOPS измеряют операции приложения, поэтому высокие показатели goofys при случайном чтении могут объясняться кэшем. Доступны [исходные измерения](task2/results/full/raw.json), [таблица](task2/results/full/summary.md) и [инструкция по построению графиков без MinIO](task2/README.md).

## 3. Автоматический перенос HOT → WARM → COLD → HOT

```sh
cd task3
docker-compose up -d --no-build --pull never --wait
docker-compose ps
docker-compose exec -T app python -m hybrid.warm health
docker-compose exec app python -m hybrid status
docker-compose exec -T app python tests/demo.py
docker-compose down
```

В статусе ожидается `"warm_available": true`. В примере оба порога отсчитываются от загрузки файла. Через 6 секунд фоновый процесс может перенести файл в WARM, через 15 секунд — в COLD. Сценарий проверяет копию в WARM напрямую через S3, читает файл из COLD и подтверждает возврат в HOT. На Mac совпали 65 536 байтов и SHA-256.

В [инструкции](task3/README.md) есть ручные команды `put`, `get`, `migrate`, проверка отказа MinIO и [результаты тестов на Mac](task3/README.md#результаты-на-mac-с-orbstack). [Архитектура и расчёт стоимости для 500 ТБ](task3/ARCHITECTURE.md) описывают проектные цели. На стенде задержка архива имитируется.

## Диагностика и сохранность данных

При ошибке из каталога задания выполните `docker-compose ps -a` и `docker-compose logs --tail 30`. Если локального образа нет, повторите подготовку с интернетом. При ошибке монтирования проверьте доступ к `/dev/fuse` и настройки проекта.

**Штатная остановка** через `docker-compose down` размонтирует файловые системы и оставит тома. Сохраните локальные `.env` и имена проектов для повторного запуска.

**Удаление данных** необратимо. Только для сброса выбранного стенда выполните `docker-compose down -v` из его каталога. Это удалит тома данного проекта. Папки `task2/runs/` и `task2/results/` на Mac сохранятся.
