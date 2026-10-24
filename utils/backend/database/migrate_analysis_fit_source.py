"""
Lightweight, idempotent migration that adds ``job_analyses.fit_source`` — which engine
("decision" or "llm") produced the stored fit verdict — to an existing SQLite database.

Existing rows keep NULL, read as the legacy LLM verdicts they are. New databases created via
``Base.metadata.create_all`` already include the column; this is safe to run on every startup.
"""

import sqlite3
from pathlib import Path

from .config import DATABASE_PATH


def migrate(db_path=None) -> None:
    """Add ``job_analyses.fit_source`` if missing. No-op when the DB or table is absent."""
    db_path = Path(db_path) if db_path is not None else DATABASE_PATH
    if not db_path.exists():
        return

    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='job_analyses'"
        )
        if cursor.fetchone() is None:
            return

        cursor.execute("PRAGMA table_info(job_analyses)")
        existing = {row[1] for row in cursor.fetchall()}
        if "fit_source" not in existing:
            cursor.execute("ALTER TABLE job_analyses ADD COLUMN fit_source VARCHAR(16)")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    migrate()
    print("Analysis fit_source migration complete.")
