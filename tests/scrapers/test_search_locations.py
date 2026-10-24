"""Search targets (``scrapers/search_targets.py``) and their expansion into JobSpy tasks."""

from utils.backend.scrapers import concurrent_scraper
from utils.backend.scrapers.concurrent_scraper import JobSpyScraper
from utils.backend.scrapers.search_targets import normalize_search_locations


def test_legacy_location_string_is_one_target_passed_through_unchanged():
    assert normalize_search_locations({"location": "Remote"}) == [
        {"remote": False, "location": "Remote", "distance": None, "label": "Remote"}]
    assert normalize_search_locations({"location": ""}) == [
        {"remote": False, "location": None, "distance": None, "label": ""}]
    assert normalize_search_locations({}) == [
        {"remote": False, "location": None, "distance": None, "label": ""}]


def test_search_locations_win_and_are_cleaned():
    targets = normalize_search_locations({
        "location": "ignored",
        "search_locations": [
            {"location": "  Tallahassee,  FL ", "distance": 25},
            {"remote": True},
            {"location": "tallahassee, fl"},       # duplicate
            {"location": ""},                       # blank
            {"location": "Orlando, FL", "distance": "9999"},
            "junk",
        ],
    })
    assert targets == [
        {"remote": False, "location": "Tallahassee, FL", "distance": 25,
         "label": "Tallahassee, FL (25 mi)"},
        {"remote": True, "location": None, "distance": None, "label": "Remote"},
        {"remote": False, "location": "Orlando, FL", "distance": 200, "label": "Orlando, FL (200 mi)"},
    ]


def test_an_explicit_location_argument_overrides_the_config():
    targets = normalize_search_locations({"search_locations": [{"remote": True}]}, "Austin, TX")
    assert targets == [{"remote": False, "location": "Austin, TX", "distance": None, "label": "Austin, TX"}]


def test_each_target_becomes_its_own_task(tmp_path):
    targets = normalize_search_locations({"search_locations": [
        {"location": "Tallahassee, FL", "distance": 25}, {"remote": True}]})
    scraper = JobSpyScraper(job_titles=["data analyst", "research assistant"], sites=["indeed"],
                            data_dir=str(tmp_path), countries=["USA"], job_type="parttime",
                            targets=targets)
    tasks = [(t.job_title, t.location, t.distance, t.is_remote, t.target_label, t.job_type)
             for t in scraper.tasks]
    assert tasks == [
        ("data analyst", "Tallahassee, FL", 25, False, "Tallahassee, FL (25 mi)", "parttime"),
        ("data analyst", "United States", None, True, "Remote", "parttime"),
        ("research assistant", "Tallahassee, FL", 25, False, "Tallahassee, FL (25 mi)", "parttime"),
        ("research assistant", "United States", None, True, "Remote", "parttime"),
    ]


def test_without_targets_the_task_list_is_unchanged(tmp_path):
    scraper = JobSpyScraper(job_titles=["ml intern"], sites=["indeed"], data_dir=str(tmp_path),
                            location="Remote", countries=["USA", "Canada"], job_type="internship")
    assert [(t.country_indeed, t.location, t.distance, t.is_remote) for t in scraper.tasks] == [
        ("USA", "Remote", None, False), ("Canada", "Remote", None, False)]


def test_tasks_pass_distance_and_remote_to_jobspy(monkeypatch):
    import pandas as pd

    calls = []

    def fake_scrape_jobs(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([{"title": "Analyst", "company": "Acme", "location": "Remote",
                              "site": kwargs["site_name"][0]}])

    from utils.backend.scrapers import jobspy_wrapper
    monkeypatch.setattr(jobspy_wrapper, "scrape_jobs", fake_scrape_jobs)
    local = jobspy_wrapper.JobScrapeTask(job_title="analyst", sites=["indeed"], location="Tallahassee, FL",
                                         distance=25, target_label="Tallahassee, FL (25 mi)").run()
    remote = jobspy_wrapper.JobScrapeTask(job_title="analyst", sites=["indeed"], location="United States",
                                          is_remote=True, target_label="Remote").run()
    assert calls[0]["distance"] == 25 and "is_remote" not in calls[0]
    assert calls[1]["is_remote"] is True and "distance" not in calls[1]
    assert local.jobs_data[0]["search_target"] == "Tallahassee, FL (25 mi)"
    assert local.jobs_data[0]["target_remote"] is False
    assert remote.jobs_data[0]["target_remote"] is True
    assert concurrent_scraper  # imported for the scraper tests above


def test_linkedin_queries_carry_the_part_time_words():
    from utils.backend.scrapers.jobspy_wrapper import linkedin_search_term

    assert linkedin_search_term("AI automation engineer", "parttime") == "part time AI automation engineer"
    assert linkedin_search_term("Part-Time data analyst", "parttime") == "Part-Time data analyst"
    assert linkedin_search_term("ml intern", "internship") == "ml intern"
    assert linkedin_search_term("data scientist", None) == "data scientist"


def test_only_the_linkedin_request_gets_the_words(monkeypatch):
    import pandas as pd
    from utils.backend.scrapers import jobspy_wrapper

    terms = []
    monkeypatch.setattr(jobspy_wrapper, "scrape_jobs",
                        lambda **kw: terms.append((kw["site_name"][0], kw["search_term"])) or pd.DataFrame())
    jobspy_wrapper.JobScrapeTask(job_title="AI engineer", sites=["indeed", "linkedin"],
                                 job_type="parttime").run()
    assert terms == [("indeed", "AI engineer"), ("linkedin", "part time AI engineer")]
