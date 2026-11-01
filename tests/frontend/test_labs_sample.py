"""
The Job Card Lab (/labs/sample) is a read-only design sandbox.

It must be served, load jobs only through GET requests, and never call a writing endpoint —
it runs against the user's real workspace, so an inert button that quietly PATCHed a job would
change real data. See docs/plans/job-card-lab.md.
"""

import json
import re
import shutil
import subprocess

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


def test_lab_has_the_users_pick_preset(html):
    assert "'Your pick':{variant:'banded'" in html
    assert "actions:'grid'" in html
    assert "primary:'none'" in html


# The location and pay formatters will move into index.html with the real redesign; these cases
# are real strings from the boards (see docs/plans/job-card-lab.md).
LOCATIONS = {
    "Research Triangle Park, Durham–Chapel Hill, North Carolina, United States": "Research Triangle Park, NC",
    "San Francisco, CA, US": "San Francisco, CA",
    "New York, NY": "New York, NY",
    "Remote, US": "Remote",
    "New York, United States": "New York",
    "Llanfairpwllgwyngyll, Wales, UK": "Llanfairpwllgwyngyll, UK",
    "US": "United States",
}
PAYS = {
    "USD174,000 - USD252,000 yearly": "$174k–252k/yr",
    "USD21 - USD29 hourly": "$21–29/hr",
    "$145,000 - $210,000 yearly + equity + sign-on bonus": "$145k–210k/yr+",
    "US: $147000 - $210000 (USD) + 15% bonus target + equity + benefits": "$147k–210k/yr+",
    "$140K–$180K OTE": "$140k–180k/yr+",
    "$6,750 - $9,046 approximate monthly / $38.95 - $52.19 approximate hourly": "$6.8k–9k/mo",
    "Zone A: $133,200 - $173,900; Zone B: $120,600 - $157,450": "$133k–174k/yr",
    "$30.67 to $98.94 per hour (varies by location)": "$30.67–98.94/hr",
    "GBP38,000 - GBP52,500 yearly": "£38k–53k/yr",
    "CAD95,000 - CAD120,000 yearly": "C$95k–120k/yr",
    "$60,000": "$60k/yr",
    "Up to $15k relocation bonus, $10K housing bonus, $1.5K monthly stipend": "$15k+",
    "Not Specified": "Not Specified",
}


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_location_and_pay_formatters(html):
    src = html[html.index("const STATES"):html.index("function parseTs")]
    script = (
        "const NO_PAY='Not Specified';\n" + src +
        "\nconst [locs, pays] = JSON.parse(process.argv[1]);"
        "\nconsole.log(JSON.stringify({"
        "loc: locs.map(l => fmtLocation(l, 'short')),"
        "pay: pays.map(p => { const r = fmtPay(p, 'compact'); return r.text + (r.extra ? '+' : ''); })}));"
    )
    out = subprocess.run(
        ["node", "-e", script, json.dumps([list(LOCATIONS), list(PAYS)])],
        capture_output=True, text=True, check=True,
    )
    got = json.loads(out.stdout)
    assert dict(zip(LOCATIONS, got["loc"])) == LOCATIONS
    assert dict(zip(PAYS, got["pay"])) == PAYS
