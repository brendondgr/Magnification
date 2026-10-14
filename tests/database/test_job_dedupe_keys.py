"""
The shared job dedup key (``job_keys.job_key``), the in-batch dedup that uses it, and the startup
repair that hides already-stored duplicates. The repair runs on a temp SQLite file, never the
real DB.
"""

import sqlite3

from utils.backend.database import migrate_hide_duplicate_jobs as mig
from utils.backend.database.job_keys import job_key, normalize_company, normalize_title
from utils.backend.scrapers.data_processor import deduplicate_jobs


def test_company_variants_normalize_together():
    for name in ("Amazon", "Amazon.com", "Amazon Science", "AMAZON SCIENCE", "Amazon, Inc."):
        assert normalize_company(name) == "amazon", name
    assert normalize_company("Google Research") == "google"
    assert normalize_company("North America Inc") == "north america"   # never stripped to nothing
    assert normalize_company("Research") == "research"
    assert normalize_company("Global Foundries") == "global foundries"  # only trailing words go
    assert normalize_company("Acme") != normalize_company("Globex")


def test_title_ignores_punctuation_and_dash_style():
    assert normalize_title("2027 Applied Science Internship – NLP & Speech") == \
        normalize_title("2027 Applied Science Internship - NLP  & Speech")
    assert job_key("", "Acme") == ("", "acme")


def test_in_batch_dedup_collapses_amazon_variants():
    jobs = [{"title": "2027 Applied Science Internship - Gen AI", "company": c, "site": s}
            for c, s in (("Amazon Science", "linkedin"), ("Amazon.com", "indeed"), ("Amazon", "linkedin"))]
    jobs.append({"title": "2027 Applied Science Internship - Gen AI", "company": "Microsoft", "site": "indeed"})
    unique = deduplicate_jobs(jobs)
    assert [j["company"] for j in unique] == ["Amazon Science", "Microsoft"]


def _db(tmp_path, rows):
    path = tmp_path / "jobs.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, title TEXT, company TEXT, "
                 "description TEXT, ignore INTEGER DEFAULT 0, saved INTEGER DEFAULT 0)")
    conn.executemany("INSERT INTO jobs (id, title, company, description, ignore, saved) "
                     "VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return path


def _visible(path):
    conn = sqlite3.connect(path)
    ids = [r[0] for r in conn.execute("SELECT id FROM jobs WHERE ignore = 0 ORDER BY id")]
    conn.close()
    return ids


def test_repair_hides_duplicates_keeping_saved_then_longest(tmp_path, monkeypatch):
    path = _db(tmp_path, [
        (1, "Applied Science Intern - NLP", "Amazon", "short", 0, 0),
        (2, "Applied Science Intern – NLP", "Amazon.com", "a much longer description", 0, 0),
        (3, "Applied Science Intern - NLP", "Amazon Science", "x", 0, 1),      # saved wins
        (4, "Research Intern", "Amazon Science", "longest description of them all", 0, 0),
        (5, "Research Intern", "Amazon", "mid length", 0, 0),
        (6, "Research Intern", "Amazon.com", "already hidden", 1, 0),
        (7, "Data Intern", "Globex", "unique", 0, 0),
    ])
    monkeypatch.setattr(mig, "DATABASE_PATH", path)
    assert mig.migrate() == 3
    assert _visible(path) == [3, 4, 7]
    assert mig.migrate() == 0  # idempotent


def test_repair_noop_without_table(tmp_path, monkeypatch):
    path = tmp_path / "empty.db"
    sqlite3.connect(path).close()
    monkeypatch.setattr(mig, "DATABASE_PATH", path)
    assert mig.migrate() == 0
