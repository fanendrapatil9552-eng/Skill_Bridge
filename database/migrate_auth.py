"""Explicit, repeatable migration for authentication-related user fields."""

import sqlite3
from pathlib import Path

from .db import DATABASE_PATH


def migrate_auth_schema(database_path: Path = DATABASE_PATH) -> bool:
    """Add password hashes and case-insensitive email uniqueness to users."""
    database_path = Path(database_path)
    if not database_path.is_file():
        raise FileNotFoundError(f"Database file does not exist: {database_path}")

    connection = sqlite3.connect(database_path)
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN IMMEDIATE")

        table_exists = connection.execute(
            """
            SELECT 1
            FROM sqlite_master
            WHERE type = 'table' AND name = 'users'
            """
        ).fetchone()
        if table_exists is None:
            raise RuntimeError("The users table does not exist; initialize the database first.")

        duplicate_groups = connection.execute(
            """
            SELECT GROUP_CONCAT(id) AS user_ids
            FROM users
            WHERE email IS NOT NULL
            GROUP BY email COLLATE NOCASE
            HAVING COUNT(*) > 1
            """
        ).fetchall()
        if duplicate_groups:
            duplicate_ids = "; ".join(row["user_ids"] for row in duplicate_groups)
            raise RuntimeError(
                "Case-insensitive duplicate emails must be resolved before "
                f"migration. Conflicting user IDs: {duplicate_ids}"
            )

        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        added_password_hash = "password_hash" not in columns
        if added_password_hash:
            connection.execute(
                "ALTER TABLE users ADD COLUMN password_hash TEXT"
            )

        connection.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_nocase
            ON users(email COLLATE NOCASE)
            """
        )
        connection.commit()
        return added_password_hash
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


if __name__ == "__main__":
    changed = migrate_auth_schema()
    if changed:
        print("Authentication schema migration completed.")
    else:
        print("Authentication schema is already up to date.")
