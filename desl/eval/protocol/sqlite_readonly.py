"""Open SQLite databases without granting candidate SQL write or file access."""

from __future__ import annotations

import sqlite3
from pathlib import Path

_READ_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
    sqlite3.SQLITE_RECURSIVE,
}


def connect_read_only(
    path: str | Path, *, allow_table_info: bool = False
) -> sqlite3.Connection:
    """Open an existing SQLite file and authorize only reads.

    Trusted schema introspection may opt in to ``PRAGMA table_info``. ``mode=ro``
    protects the main database; the authorizer also blocks attachment, temporary
    writes, output to other files and changes to connection settings.
    """
    uri = f"{Path(path).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)

    def authorize(action, arg1, arg2, db_name, source):
        if action == sqlite3.SQLITE_FUNCTION and arg2 == "load_extension":
            return sqlite3.SQLITE_DENY
        if action in _READ_ACTIONS:
            return sqlite3.SQLITE_OK
        if allow_table_info and action == sqlite3.SQLITE_PRAGMA and arg1 == "table_info":
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    conn.set_authorizer(authorize)
    return conn
