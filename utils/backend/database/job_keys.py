"""
The one duplicate-detection key for jobs: normalized (title, company).

Boards list the same opening under different spellings of the employer — "Amazon",
"Amazon.com" and "Amazon Science" on Indeed vs LinkedIn — and with cosmetic title differences
(dash style, punctuation, spacing). Every dedup path (in-batch, against the database, and the
startup repair that hides already-stored duplicates) builds its key here so they always agree.
"""

import re
from typing import Tuple

# Legal-form suffixes that never distinguish two employers.
_LEGAL = {"inc", "incorporated", "llc", "l l c", "ltd", "limited", "corp", "corporation", "co",
          "company", "plc", "gmbh", "ag", "sa", "lp", "llp", "pllc", "pc"}
# Brand/division words a company appends to its name on some boards ("Amazon Science",
# "Google Research", "Acme Careers"). Only trailing words are dropped, and never the whole name.
_DIVISION = {"science", "research", "labs", "lab", "careers", "jobs", "talent", "recruiting",
             "group", "holdings", "global", "usa", "us", "na", "north america", "hq"}
_TLD = re.compile(r"\.(com|net|org|io|ai|co)\b")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalize_title(title) -> str:
    """Lowercase, punctuation/dash-insensitive, whitespace-collapsed title."""
    return _NON_ALNUM.sub(" ", str(title or "").lower()).strip()


def normalize_company(company) -> str:
    """Lowercase company with domain suffixes, legal forms and trailing division words removed."""
    text = _TLD.sub(" ", str(company or "").lower())
    words = _NON_ALNUM.sub(" ", text).split()
    suffixes = _LEGAL | _DIVISION
    while True:  # strip trailing suffixes, always keeping at least one word
        if len(words) > 2 and " ".join(words[-2:]) in suffixes:
            words = words[:-2]
        elif len(words) > 1 and words[-1] in suffixes:
            words = words[:-1]
        else:
            return " ".join(words)


def job_key(title, company) -> Tuple[str, str]:
    """The (title, company) dedup key. Either part empty means the job has no usable key."""
    return normalize_title(title), normalize_company(company)
