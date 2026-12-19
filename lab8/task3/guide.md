    cd "/Users/pamarelcia/Study/Операционные системы и сети/os_lab_2025/lab8/task3"
    docker-compose up -d --no-build --pull never --wait
    docker-compose ps
    docker-compose exec -T app python -m hybrid.warm health
    docker-compose exec -T app python -m hybrid status
    docker-compose exec -T app python tests/demo.py

    name="demo-$(date +%s)"
    docker-compose exec -T app sh -c 'cat > "$EXCHANGE_PATH/source.md"' < README.md
    docker-compose exec -T app python -m hybrid put "$name" source.md
    docker-compose exec -T app python -m hybrid status "$name"
    docker-compose exec -T app sh -c 'sleep "$HOT_TO_WARM_SECONDS" "$SCAN_INTERVAL_SECONDS"'
    docker-compose exec -T app python -m hybrid status "$name"
    docker-compose exec -T app sh -c 'sleep "$((WARM_TO_COLD_SECONDS - HOT_TO_WARM_SECONDS))" "$SCAN_INTERVAL_SECONDS"'
    docker-compose exec -T app python -m hybrid status "$name"
    docker-compose exec -T app python -m hybrid get "$name" result.md
    docker-compose exec -T app python -m hybrid status "$name"
    docker-compose exec -T app sh -c 'cmp "$EXCHANGE_PATH/source.md" "$EXCHANGE_PATH/result.md"'

    docker-compose stop minio
    docker-compose exec -T app python -m hybrid status
    docker-compose start minio
    docker-compose up -d --no-build --pull never --wait
    docker-compose logs --tail 20 app
    docker-compose exec -T app python -m hybrid status
    docker-compose down
