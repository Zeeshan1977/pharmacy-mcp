import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "pharmacy.db"
SCHEMA_PATH = Path(__file__).parent / "schema.sql"

# These two extra files are SQLite's "work-in-progress" notebooks that sit
# alongside the main database file while WAL mode is on. They need to be
# deleted too, or old data can linger in them even after pharmacy.db itself
# is deleted.
WAL_PATH = Path(str(DB_PATH) + "-wal")
SHM_PATH = Path(str(DB_PATH) + "-shm")


def main():
    for path in (DB_PATH, WAL_PATH, SHM_PATH):
        if path.exists():
            path.unlink()

    schema_sql = SCHEMA_PATH.read_text()

    conn = sqlite3.connect(DB_PATH)
    conn.executescript(schema_sql)
    conn.commit()

    cursor = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
    )
    tables = [row[0] for row in cursor.fetchall()]

    journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]

    conn.close()

    print(f"Created {len(tables)} tables:")
    for name in tables:
        print(f"  - {name}")
    print(f"journal mode: {journal_mode}")
    print(f"foreign keys: {foreign_keys}")


if __name__ == "__main__":
    main()