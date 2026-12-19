    cd "/Users/pamarelcia/Study/Операционные системы и сети/os_lab_2025/lab8/task1"
    docker-compose up -d --no-build --pull never --wait
    docker-compose ps
    docker-compose exec -T sqlitefs python -m sqlitefs --check
    docker-compose exec -T sqlitefs grep ' - fuse.sqlitefs ' /proc/self/mountinfo

    docker-compose exec -T sqlitefs sh -ec '
    cd "$MOUNTPOINT"
    mkdir demo
    echo "Hello" > demo/test.txt
    cat demo/test.txt
    echo "World" >> demo/test.txt
    cat demo/test.txt
    stat demo/test.txt
    mv demo/test.txt demo/new.txt
    stat demo/new.txt
    chmod 640 demo/new.txt
    ls -l demo
    rmdir demo || true
    rm demo/new.txt
    rmdir demo
    '

    docker-compose exec -T sqlitefs python tests/mounted.py write
    docker-compose exec -T sqlitefs python -c 'import os, sqlite3; db = sqlite3.connect("file:" + os.environ["DB_PATH"] + "?mode=ro", uri=True); print(*db.execute("SELECT n.size, c.number, length(c.data) FROM nodes n JOIN chunks c USING (ino) WHERE n.name = ? ORDER BY c.number", ("data.bin",)), sep="\n")'

    docker-compose down
    docker-compose up -d --no-build --pull never --wait
    docker-compose exec -T sqlitefs python tests/mounted.py verify
    docker-compose exec -T sqlitefs python -m pytest --cov=sqlitefs --cov-report=term-missing tests
    docker-compose down
