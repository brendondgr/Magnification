"""
The Job Card Lab (/labs/sample) is a read-only design sandbox.

It must be served, load jobs only through GET requests, and never call a writing endpoint —
it runs against the user's real workspace, so an inert button that quietly PATCHed a job would
change real data. See docs/plans/job-card-lab.md.
"""

import re

import pytest

from app import application


@pytest.fixture
def client():
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


@pytest.fixture
def html(client):
    resp = client.get("/labs/sample")
    assert resp.status_code == 200
    return resp.get_data(as_text=True)


def test_lab_page_is_served_standalone(html):
    assert "<title>Job Card Lab</title>" in html
    # A plain page, not a second dc-runtime export.
    assert "<x-dc>" not in html
    assert "dc-runtime.js" not in html


def test_lab_only_reads(html):
    fetches = re.findall(r"fetch\(\s*'([^']+)'([^)]*)\)", html)
    assert {url for url, _ in fetches} == {"/api/jobs?with_analysis=1", "/api/profile"}
    assert all("method" not in rest for _, rest in fetches)
    for verb in ("POST", "PATCH", "PUT", "DELETE"):
        assert f"'{verb}'" not in html and f'"{verb}"' not in html


def test_lab_offers_every_variant_and_export(html):
    for key in ("current", "stacked", "banded", "split", "list", "minimal"):
        assert f"{key}(j)" in html, key
    assert 'id="exportBtn"' in html
    assert 'id="tip"' in html  # floating tooltip layer
    # Location and pay come from the formatter file the app also loads, not a private copy.
    assert '<script src="/static/js/card-format.js"></script>' in html
    assert "window.MagCardFormat" in html and "function fmtPay" not in html


def test_lab_has_the_users_pick_preset(html):
    assert "'Your pick':{variant:'banded'" in html
    assert "actions:'grid'" in html
    assert "primary:'none'" in html

