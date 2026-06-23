from __future__ import annotations

import argparse
from datetime import datetime, timezone
import secrets
import sqlite3
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate one-time pass keys for the bot.")
    parser.add_argument("--db-path", default="calories.db", help="SQLite database path.")
    parser.add_argument("--count", type=int, default=1, help="How many keys to generate.")
    parser.add_argument("--label", default=None, help="Optional label stored with every key.")
    args = parser.parse_args()

    if args.count < 1:
        raise SystemExit("--count must be greater than 0")

    db_path = Path(args.db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    keys = [secrets.token_urlsafe(24) for _ in range(args.count)]
    created_at = datetime.now(timezone.utc).isoformat()

    with sqlite3.connect(db_path) as conn:
        init_schema(conn)
        conn.executemany(
            """
            INSERT INTO pass_keys (
                key_hash,
                label,
                created_at
            )
            VALUES (?, ?, ?)
            """,
            [(hash_pass_key(key), args.label, created_at) for key in keys],
        )
        conn.commit()

    print("Generated pass keys. Save them now; only hashes are stored in SQLite.")
    print()

    for key in keys:
        print(key)


def init_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pass_keys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            key_hash TEXT NOT NULL UNIQUE,
            label TEXT,
            created_at TEXT NOT NULL,
            used_by_user_id INTEGER,
            used_at TEXT,
            revoked_at TEXT
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS authorized_users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            pass_key_id INTEGER,
            authorized_at TEXT NOT NULL
        )
        """
    )


def hash_pass_key(pass_key: str) -> str:
    import hashlib

    return hashlib.sha256(pass_key.strip().encode("utf-8")).hexdigest()


if __name__ == "__main__":
    main()
