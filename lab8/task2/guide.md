    cd "/Users/pamarelcia/Study/Операционные системы и сети/os_lab_2025/lab8/task2"
    docker-compose up -d --no-build --pull never --wait
    docker-compose ps
    docker-compose exec -T benchmark python -m benchmark.runtime --check
    docker-compose exec -T benchmark grep ' - fuse' /proc/self/mountinfo
    docker-compose exec -T benchmark python -m benchmark --demo
    cat results/full/summary.md

    docker-compose exec -T benchmark python -m benchmark

    docker-compose down
