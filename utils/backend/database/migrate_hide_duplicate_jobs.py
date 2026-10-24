"""
Idempotent data repair: hide visible jobs that duplicate another visible job under the shared
dedup key (``job_keys.job_key`` — normalized title + company), e.g. the same Amazon internship
stored once as "Amazon", once as "Amazon.com" and once as "Amazon Science".

Exactly one copy per key stays visible: a saved job first, then the longest description, then the
oldest row. The others get ``ignore = 1`` — hidden, never deleted, so nothing is lost. Runs on
every startup (cheap: one pass over the visible jobs), which also catches duplicates stored before
the key was normalized.
"""

import sqlite3
from pathlib import Path
from collections import defaultdict

from .config import DATABASE_PATH
from .job_keys import job_key


def migrate(db_path=None) -> int:
    """Hide duplicate visible jobs; returns how many were hidden. No-op without the jobs table."""
    db_path = Path(db_path) if db_path is not None else DATABASE_PATH
    if not db_path.exists():
        return 0
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.cursor()
        cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='jobs'")
        if cur.fetchone() is None:
            return 0
        cur.execute("PRAGMA table_info(jobs)")
        has_saved = "saved" in {row[1] for row in cur.fetchall()}
        saved_col = "COALESCE(saved, 0)" if has_saved else "0"
        cur.execute(f"SELECT id, title, company, {saved_col}, LENGTH(COALESCE(description, '')) "
                    "FROM jobs WHERE COALESCE(ignore, 0) = 0")
        groups = defaultdict(list)
        for job_id, title, company, saved, desc_len in cur.fetchall():
            key = job_key(title, company)
            if key[0] and key[1]:
                groups[key].append((job_id, saved, desc_len))
        hide = []
        for rows in groups.values():
            if len(rows) > 1:
                rows.sort(key=lambda r: (-r[1], -r[2], r[0]))  # saved, longest description, oldest
                hide.extend(r[0] for r in rows[1:])
        if hide:
            cur.executemany("UPDATE jobs SET ignore = 1 WHERE id = ?", [(i,) for i in hide])
        conn.commit()
        return len(hide)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    print(f"Hid {migrate()} duplicate job(s).")
