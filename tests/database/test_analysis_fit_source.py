"""
``job_analyses.fit_source``: the additive migration (idempotent) and the save/read round trip
on an in-memory engine. Never touches the real DB.
"""

import sqlite3

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from utils.backend.database import init_db
from utils.backend.database import operations as db_ops
from utils.backend.database.models import Base


@pytest.fixture()
def temp_db(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(init_db, "SessionLocal", TestSession)
    yield engine
    engine.dispose()


def test_fit_source_round_trip(temp_db):
    job_id = db_ops.add_job({"title": "AI Intern", "company": "Acme", "location": "Remote",
                             "link": "https://x/1"},
                            create_statuses=False)
    db_ops.save_job_analysis(job_id, {"llm_score": 87.0, "llm_rationale": "d3",
                                      "fit_source": "decision"}, profile_id=None)
    got = db_ops.get_analysis_for_job(job_id)
    assert got["fit_source"] == "decision" and got["llm_score"] == 87.0


def test_migration_idempotent(tmp_path, monkeypatch):
    from utils.backend.database import migrate_analysis_fit_source as mig

    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE job_analyses (id INTEGER PRIMARY KEY, llm_score FLOAT)")
    conn.commit()
    conn.close()

    monkeypatch.setattr(mig, "DATABASE_PATH", db_file)
    mig.migrate()
    mig.migrate()  # second run must be a no-op, not an error

    conn = sqlite3.connect(db_file)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(job_analyses)")}
    conn.close()
    assert "fit_source" in cols
