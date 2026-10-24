"""
Lightweight, idempotent migration that adds the jobs.job_type and jobs.is_remote columns to an
existing SQLite database. Both hold what the job board said about the listing when it was scraped:
``job_type`` is JobSpy's type list ("parttime", "fulltime, parttime", ...) and ``is_remote`` is
1 / 0, each NULL when the board didn't say (and for every job scraped before these columns).
Purely additive: existing rows and columns are untouched.

New databases created via ``Base.metadata.create_all`` already include the columns; this only
patches pre-existing databases. Safe to run on every startup.
"""

import sqlite3
from pathlib import Path

from .config import DATABASE_PATH

_COLUMNS = {
    "job_type": "VARCHAR(64)",
    "is_remote": "INTEGER",
}


def migrate(db_path=None) -> None:
    """Add the jobs.job_type / is_remote columns if missing. No-op when the DB or table is absent."""
    db_path = Path(db_path) if db_path is not None else DATABASE_PATH
    if not db_path.exists():
        return

    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='jobs'"
        )
        if cursor.fetchone() is None:
            return

        cursor.execute("PRAGMA table_info(jobs)")
        existing = {row[1] for row in cursor.fetchall()}
        for column, coltype in _COLUMNS.items():
            if column not in existing:
                cursor.execute(f"ALTER TABLE jobs ADD COLUMN {column} {coltype}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
    print("Job type / remote migration complete.")
