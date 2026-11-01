"""
Location and pay formatters for the job card (utils/frontend/static/js/card-format.js).

Boards send pay in a dozen shapes ("USD174,000 - USD252,000 yearly", "$140K–$180K OTE",
"US: $147000 - $210000 (USD) + 15% bonus target + equity") and locations as long multi-part
strings; the card shows one short form of each. The file is plain browser JS that also exports
for node, so these run it directly. Skipped when node isn't installed.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import application

FORMATTER = Path(__file__).resolve().parents[2] / "utils/frontend/static/js/card-format.js"

# Real strings from the boards (see docs/plans/job-card-lab.md).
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
def test_location_and_pay_formatters():
    script = (
        f"const {{fmtLocation, fmtPay}} = require({json.dumps(str(FORMATTER))});"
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


def test_both_pages_load_the_formatter():
    application.config["TESTING"] = True
    with application.test_client() as c:
        assert c.get("/static/js/card-format.js").status_code == 200
        for page in ("/", "/labs/sample"):
            assert '<script src="/static/js/card-format.js"></script>' in c.get(page).get_data(as_text=True), page
