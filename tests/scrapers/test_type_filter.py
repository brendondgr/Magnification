"""Post-scrape job-type / remote enforcement (``scrapers/type_filter.py``)."""

import math

from utils.backend.scrapers.data_processor import process_scraped_jobs
from utils.backend.scrapers.type_filter import (
    enforce_job_type,
    enforce_remote,
    normalize_is_remote,
    normalize_job_type,
)


def _job(title, site="indeed", job_type=None, description="", location="Tallahassee, FL",
         is_remote=None, target_remote=False):
    return {"title": title, "company": "Acme", "site": site, "job_type": job_type,
            "description": description, "location": location, "is_remote": is_remote,
            "target_remote": target_remote}


def test_normalizers_handle_jobspy_shapes():
    assert normalize_job_type("fulltime, parttime") == "fulltime, parttime"
    assert normalize_job_type(["Part-Time"]) == "parttime"
    assert normalize_job_type(float("nan")) is None
    assert normalize_job_type(None) is None
    assert normalize_is_remote(True) == 1
    assert normalize_is_remote(False) == 0
    assert normalize_is_remote(math.nan) is None
    assert normalize_is_remote("true") == 1


def test_strict_part_time_keeps_part_time_and_drops_full_time():
    jobs = [
        _job("Data Analyst", job_type="parttime"),
        _job("Data Analyst II", job_type="fulltime"),
        _job("Research Assistant", job_type="fulltime, parttime"),
        _job("Tutor", description="Flexible part-time hours."),
        _job("Lab Tech", description="Up to 20 hours per week."),
        _job("ML Engineer", description="A full-time role."),
        _job("Python Developer", site="linkedin"),                       # LinkedIn filtered server-side
        _job("Data Scientist", site="linkedin", job_type="fulltime"),    # ...but an explicit mismatch drops
    ]
    kept, dropped = enforce_job_type(jobs, "parttime", strict=True)
    assert [j["title"] for j in kept] == [
        "Data Analyst", "Research Assistant", "Tutor", "Lab Tech", "Python Developer"]
    assert dropped == 3


def test_not_strict_or_no_job_type_keeps_everything():
    jobs = [_job("A", job_type="fulltime"), _job("B")]
    assert enforce_job_type(jobs, "parttime", strict=False) == (jobs, 0)
    assert enforce_job_type(jobs, None, strict=True) == (jobs, 0)


def test_remote_targets_drop_on_site_indeed_listings_only():
    jobs = [
        _job("Remote analyst", target_remote=True, is_remote=True),
        _job("Analyst", target_remote=True, location="Remote, US"),
        _job("Analyst WFH", target_remote=True, description="Work from home."),
        _job("On-site analyst", target_remote=True, location="Miami, FL", is_remote=False),
        _job("LinkedIn analyst", site="linkedin", target_remote=True, location="United States"),
        _job("Local analyst", target_remote=False, location="Tallahassee, FL"),
    ]
    kept, dropped = enforce_remote(jobs)
    assert [j["title"] for j in kept] == [
        "Remote analyst", "Analyst", "Analyst WFH", "LinkedIn analyst", "Local analyst"]
    assert dropped == 1


def test_processed_jobs_carry_job_type_and_remote_for_the_database():
    processed = process_scraped_jobs([
        {"title": "Analyst", "company": "Acme", "location": "Remote", "job_url": "https://e.com/1",
         "site": "indeed", "job_type": "parttime", "is_remote": True},
        {"title": "Tutor", "company": "Beta", "location": "Tallahassee, FL", "job_url": "https://e.com/2",
         "site": "indeed", "job_type": float("nan"), "is_remote": float("nan")},
    ])
    assert [(j["job_type"], j["is_remote"]) for j in processed] == [("parttime", 1), (None, None)]


def test_fetched_linkedin_listings_are_rechecked_without_trust():
    from utils.backend.scrapers.type_filter import enforce_fetched_linkedin

    jobs = [
        _job("Part-time ML Engineer", site="linkedin", description="20 hours per week"),
        _job("AI Engineer", site="linkedin", description="A full-time role in Reston, VA."),
        _job("Analyst", site="linkedin", description="Part-time. On-site in Reston, VA.",
             location="Reston, VA", target_remote=True),
        _job("Remote Analyst", site="linkedin", description="Part-time, fully remote.",
             location="United States", target_remote=True),
        _job("Data Scientist", site="linkedin", description=""),   # fetch failed: nothing to judge
        _job("Indeed Analyst", site="indeed", description="full-time"),  # other boards: first pass only
    ]
    kept, type_dropped, remote_dropped = enforce_fetched_linkedin(jobs, "parttime", strict=True)
    assert [j["title"] for j in kept] == [
        "Part-time ML Engineer", "Remote Analyst", "Data Scientist", "Indeed Analyst"]
    assert (type_dropped, remote_dropped) == (1, 1)
    # Without strict, only the remote rule applies.
    kept, type_dropped, remote_dropped = enforce_fetched_linkedin(jobs, "parttime", strict=False)
    assert (type_dropped, remote_dropped) == (0, 1)
