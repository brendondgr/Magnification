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
        _job("Research Assistant", site="linkedin", description="Part-time. Remote sensing lab.",
             location="University Park, PA", target_remote=True),
        _job("Data Scientist", site="linkedin", description=""),   # fetch failed: dropped when strict
        _job("Indeed Analyst", site="indeed", description="full-time"),  # other boards: first pass only
    ]
    kept, type_dropped, remote_dropped, unverified = enforce_fetched_linkedin(jobs, "parttime", strict=True)
    assert [j["title"] for j in kept] == ["Part-time ML Engineer", "Remote Analyst", "Indeed Analyst"]
    # The on-site research assistant whose description mentions "remote sensing" is dropped too.
    assert (type_dropped, remote_dropped, unverified) == (1, 2, 1)
    # Without strict, only the remote rule applies and the unfetched listing is kept.
    kept, type_dropped, remote_dropped, unverified = enforce_fetched_linkedin(jobs, "parttime", strict=False)
    assert (type_dropped, remote_dropped, unverified) == (0, 2, 0)
    assert "Data Scientist" in [j["title"] for j in kept]
    # A posting fetched with an employment type but no description is still judged.
    typed = _job("Data Analyst", site="linkedin", job_type="fulltime", description="")
    assert enforce_fetched_linkedin([typed], "parttime", strict=True)[1] == 1


def test_board_type_beats_text_cues_and_contract_can_count():
    from utils.backend.scrapers.type_filter import enforce_fetched_linkedin, matches_job_type

    # A full-time posting whose benefits text mentions part-time is still full-time.
    benefits = _job("Data Scientist", site="linkedin", job_type="fulltime",
                    description="Benefits for full-time and part-time employees.")
    assert not matches_job_type(benefits, "parttime", trust_server=False)
    contract = _job("ML Engineer (Remote | $60-$120/hr)", site="linkedin", job_type="contract",
                    description="Hourly contract.", location="United States", target_remote=True)
    assert not matches_job_type(contract, "parttime", trust_server=False)
    assert matches_job_type(contract, "parttime", trust_server=False, accept_contract=True)
    kept, type_dropped, _, _ = enforce_fetched_linkedin([benefits, contract], "parttime", strict=True,
                                                        accept_contract=True)
    assert [j["title"] for j in kept] == ["ML Engineer (Remote | $60-$120/hr)"] and type_dropped == 1
    # Unknown type falls back to the text cue, and contract cues count when accepted.
    freelance = _job("Freelance AI developer", description="1099 freelance work")
    assert enforce_job_type([freelance], "parttime", strict=True, accept_contract=True)[1] == 0
    assert enforce_job_type([freelance], "parttime", strict=True)[1] == 1


def test_a_country_only_location_counts_as_remote():
    from utils.backend.scrapers.type_filter import is_remote_listing

    assert is_remote_listing(_job("Analyst", site="linkedin", location="United States"))
    assert not is_remote_listing(_job("Analyst", site="linkedin", location="Reston, VA"))
