"""
``execute_full_scraping_workflow`` with search targets and strict job-type enforcement.

The scraper, LinkedIn fetch and analysis are stubbed; jobs are stored in the suite's temporary
workspace database (``tests/conftest.py``), so the real one is never touched.
"""

from utils.backend.database import operations as db_ops
from utils.backend.recommend import runtime_config as runtime_config_module
from utils.backend.scrapers import job_filter
from utils.backend.scrapers import scraping_service as svc


def test_targets_reach_the_scraper_and_off_type_listings_are_never_stored(monkeypatch):
    seen = {}
    raw_jobs = [
        {"title": "Part-Time Data Analyst", "company": "Acme", "location": "Tallahassee, FL",
         "site": "indeed", "job_type": "parttime", "is_remote": False, "description": "python",
         "job_url": "https://e.com/1", "target_remote": False},
        {"title": "Senior Data Engineer", "company": "Beta", "location": "Tallahassee, FL",
         "site": "indeed", "job_type": "fulltime", "is_remote": False, "description": "python",
         "job_url": "https://e.com/2", "target_remote": False},
        {"title": "Python Tutor", "company": "Gamma", "location": "Remote, US", "site": "indeed",
         "job_type": None, "is_remote": True, "description": "python, 10 hours per week",
         "job_url": "https://e.com/3", "target_remote": True},
        {"title": "On-site Analyst", "company": "Delta", "location": "Miami, FL", "site": "indeed",
         "job_type": "parttime", "is_remote": False, "description": "python",
         "job_url": "https://e.com/4", "target_remote": True},
        # LinkedIn: kept on the raw pass (no type yet), then re-checked once descriptions are in.
        {"title": "AI Engineer", "company": "Epsilon", "location": "Reston, VA", "site": "linkedin",
         "job_type": None, "is_remote": None, "description": "",
         "job_url": "https://e.com/5", "target_remote": True},
        {"title": "AI Automation Engineer", "company": "Zeta", "location": "United States",
         "site": "linkedin", "job_type": None, "is_remote": None, "description": "",
         "job_url": "https://e.com/6", "target_remote": True},
    ]
    fetched = {"AI Engineer": "Full-time, on-site. python",
               "AI Automation Engineer": "Part-time (15 hours per week), remote. python"}

    def fake_fetch(jobs, *a, only_these_jobs=None, **kw):
        for j in only_these_jobs or []:
            j["description"] = fetched[j["title"]]
        return jobs

    class FakeScraper:
        def __init__(self, **kwargs):
            seen.update(kwargs)
            self.all_jobs = [dict(j) for j in raw_jobs]

        def run(self):
            pass

        def get_summary(self):
            return {}

    config = {"search_terms": ["data analyst"], "sites": ["indeed"], "job_type": "parttime",
              "strict_job_type": True, "countries": ["USA"],
              "search_locations": [{"location": "Tallahassee, FL", "distance": 25}, {"remote": True}]}
    monkeypatch.setattr(svc, "JobSpyScraper", FakeScraper)
    monkeypatch.setattr(svc, "load_jobs_config", lambda: config)
    filters = lambda: {"job_titles": [], "description_keywords": [["python"]]}  # noqa: E731
    monkeypatch.setattr(svc, "load_filter_config", filters)
    monkeypatch.setattr(job_filter, "load_filter_config", filters)
    monkeypatch.setattr(svc, "fetch_descriptions_for_jobs", fake_fetch)
    monkeypatch.setattr(db_ops, "get_active_profile",
                        lambda: {"id": 1, "blocked_companies": [], "title_blocklist": [],
                                 "keyword_groups": []})
    real_runtime = runtime_config_module.get_runtime_config
    monkeypatch.setattr(runtime_config_module, "get_runtime_config",
                        lambda: {**real_runtime(), "fit_engine": "decision", "enable_analysis": False})

    result = svc.execute_full_scraping_workflow(save_to_database=True)

    assert result["success"] is True, result["errors"]
    assert [t["label"] for t in seen["targets"]] == ["Tallahassee, FL (25 mi)", "Remote"]
    assert seen["job_type"] == "parttime"
    # Raw pass: Senior Data Engineer (type) + On-site Analyst (remote); LinkedIn re-check: AI Engineer.
    assert result["steps"]["type_filter"] == {"job_type_dropped": 2, "remote_dropped": 1}
    stored = {j["title"]: (j["job_type"], j["is_remote"]) for j in db_ops.get_all_jobs(include_ignored=True)}
    assert stored == {"Part-Time Data Analyst": ("parttime", False), "Python Tutor": (None, True),
                      "AI Automation Engineer": (None, None)}
