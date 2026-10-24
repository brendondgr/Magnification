"""
Lightweight, idempotent migration that adds the jobs.compensation_checked column to an
existing SQLite database (records that LLM compensation extraction already ran for a job;
0 = not yet, 1 = checked). This stops no-pay jobs from being re-queried on every
"Analyze Matches"/scrape run.

New databases created via ``Base.metadata.create_all`` already include the column; this only
patches pre-existing databases. Safe to run on every startup.
"""

import sqlite3
from pathlib import Path

from .config import DATABASE_PATH

_COLUMN = "compensation_checked"
_COLUMN_TYPE = "INTEGER DEFAULT 0"


def migrate(db_path=None) -> None:
    """Add the jobs.compensation_checked column if missing. No-op when the DB or table is absent."""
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
        if _COLUMN not in existing:
            cursor.execute(f"ALTER TABLE jobs ADD COLUMN {_COLUMN} {_COLUMN_TYPE}")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
    print("Job compensation_checked migration complete.")
