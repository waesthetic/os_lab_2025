"""Операции с BLOB. Все запросы входят в общую транзакцию Store."""

import sqlite3


def init(db: sqlite3.Connection):
    db.execute("""
        CREATE TABLE IF NOT EXISTS chunks (
            ino INTEGER NOT NULL REFERENCES nodes(ino) ON DELETE CASCADE,
            number INTEGER NOT NULL,
            data BLOB NOT NULL,
            PRIMARY KEY (ino, number)
        ) WITHOUT ROWID
    """)


def read(db, ino: int, block: int, offset: int, size: int) -> bytes:
    # Не храним нулевые чанки в разрывах между записями.
    result = bytearray(size)
    end = offset + size
    rows = db.execute("""
        SELECT number, data FROM chunks WHERE ino = ? AND number BETWEEN ? AND ?
    """, (ino, offset // block, (end - 1) // block))
    for number, data in rows:
        base = number * block
        left = max(offset, base)
        right = min(end, base + block)
        result[left - offset:right - offset] = data[left - base:right - base]
    return bytes(result)


def write(db, ino: int, block: int, offset: int, data: bytes):
    consumed = 0
    while consumed < len(data):
        number, start = divmod(offset + consumed, block)
        count = min(block - start, len(data) - consumed)
        buf = bytearray(block)
        if count < block:
            row = db.execute(
                "SELECT data FROM chunks WHERE ino = ? AND number = ?", (ino, number)
            ).fetchone()
            if row:
                buf[:] = row[0]
        buf[start:start + count] = data[consumed:consumed + count]
        db.execute(
            "INSERT OR REPLACE INTO chunks (ino, number, data) VALUES (?, ?, ?)",
            (ino, number, buf),
        )
        consumed += count


def truncate(db, ino: int, block: int, size: int):
    # На точной границе первый удаляемый чанк начинается со смещения size.
    number, keep = divmod(size, block)
    first_deleted = number + int(keep != 0)
    db.execute("DELETE FROM chunks WHERE ino = ? AND number >= ?", (ino, first_deleted))
    if keep:
        db.execute("""
            UPDATE chunks SET data = CAST(substr(data, 1, ?) || zeroblob(?) AS BLOB)
            WHERE ino = ? AND number = ?
        """, (keep, block - keep, ino, number))
