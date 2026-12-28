import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "pharmacy.db"


def connect():
    """
    Open a normal read-write connection to the pharmacy database.

    SQLite does NOT enforce foreign key constraints by default, and that
    setting is per-connection, not a permanent property of the database
    file. So every single connection we open must turn it on by hand,
    or rules like "a batch must belong to a real product" silently stop
    being enforced.
    """
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def connect_readonly():
    """
    Open a connection that can only read, never write.

    This is what the MCP server (Phase 7) will use, so there is no way
    for the manager's questions in Claude Desktop to ever change data,
    even by accident.
    """
    uri = DB_PATH.as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn