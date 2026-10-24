"""
Verify LinkedIn description fetching runs **serially** (one request at a time, to avoid the
guest endpoint's rate-limiting) and still populates every targeted job. No network:
fetch_linkedin_posting is monkeypatched with an instrumented stub that records the peak
number of concurrently-active fetches.
"""

import threading
import time

from utils.backend.scrapers import linkedin_scraper


def test_fetch_descriptions_is_serial_and_complete(monkeypatch):
    active = 0
    peak = 0
    lock = threading.Lock()

    def fake_fetch(job_id):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(0.02)  # hold the slot so concurrency would be observable if it happened
        with lock:
            active -= 1
        return {"description": f"description for {job_id}", "employment_type": None}

    monkeypatch.setattr(linkedin_scraper, "fetch_linkedin_posting", fake_fetch)

    jobs = [
        {"site": "linkedin", "link": f"https://www.linkedin.com/jobs/view/{1000 + i}", "description": ""}
        for i in range(6)
    ]
    # Non-LinkedIn / already-described jobs must be left untouched.
    jobs.append({"site": "indeed", "link": "x", "description": ""})
    jobs.append({"site": "linkedin", "link": "https://www.linkedin.com/jobs/view/2000", "description": "already"})

    # Even when a caller asks for more workers, LinkedIn fetch is forced to 1 at a time.
    out = linkedin_scraper.fetch_descriptions_for_jobs(jobs, max_workers=4, delay=0)

    # All six empty LinkedIn jobs got descriptions.
    filled = [j for j in out if j["site"] == "linkedin" and j["description"].startswith("description for")]
    assert len(filled) == 6
    # The indeed job and the pre-described one are unchanged.
    assert out[6]["description"] == ""
    assert out[7]["description"] == "already"
    # Strictly serial: never more than one fetch active at once.
    assert peak == 1


def test_progress_callback_reports_completion(monkeypatch):
    monkeypatch.setattr(linkedin_scraper, "fetch_linkedin_posting",
                        lambda jid: {"description": "desc", "employment_type": None})
    seen = []
    jobs = [{"site": "linkedin", "link": f"https://www.linkedin.com/jobs/view/{i}", "description": ""}
            for i in range(3)]
    linkedin_scraper.fetch_descriptions_for_jobs(
        jobs, progress_callback=lambda c, t: seen.append((c, t)), max_workers=2, delay=0
    )
    assert seen[-1] == (3, 3)
    assert sorted(c for c, _ in seen) == [1, 2, 3]


def test_employment_type_fills_in_a_missing_job_type(monkeypatch):
    types = {"1": "parttime", "2": "fulltime", "3": None}
    monkeypatch.setattr(linkedin_scraper, "fetch_linkedin_posting",
                        lambda jid: {"description": "d", "employment_type": types[jid]})
    jobs = [{"site": "linkedin", "link": f"https://www.linkedin.com/jobs/view/{i}", "description": ""}
            for i in ("1", "2", "3")]
    jobs.append({"site": "linkedin", "link": "https://www.linkedin.com/jobs/view/1", "description": "",
                 "job_type": "contract"})  # the board already said: kept as is
    linkedin_scraper.fetch_descriptions_for_jobs(jobs, delay=0)
    assert [j.get("job_type") for j in jobs] == ["parttime", "fulltime", None, "contract"]


def test_parse_employment_type_reads_the_criteria_list():
    from bs4 import BeautifulSoup

    html = """<ul class="description__job-criteria-list">
      <li class="description__job-criteria-item"><h3 class="description__job-criteria-subheader">Seniority level</h3>
        <span class="description__job-criteria-text">Entry level</span></li>
      <li class="description__job-criteria-item"><h3 class="description__job-criteria-subheader">Employment type</h3>
        <span class="description__job-criteria-text"> Part-time </span></li></ul>"""
    assert linkedin_scraper.parse_employment_type(BeautifulSoup(html, "html.parser")) == "parttime"
    assert linkedin_scraper.parse_employment_type(BeautifulSoup("<p>none</p>", "html.parser")) is None
