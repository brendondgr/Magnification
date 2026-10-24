"""
Post-scrape enforcement of the job type and remote filters.

JobSpy's Indeed scraper can apply only one of ``hours_old`` or ``job_type``/``is_remote``
(``jobspy/indeed/__init__.py::_build_filters``). Every search here sets ``hours_old``, so Indeed
silently ignores the job type and remote filters and returns full-time and on-site listings. These
functions re-apply both filters to the raw results using the ``job_type`` and ``is_remote`` fields
JobSpy returns, plus text cues for listings whose board didn't say.

LinkedIn listings arrive with no description and usually no job type, so they can't be judged on
the raw results. JobSpy does send LinkedIn the filters (``f_JT`` / ``f_WT``), but the first live
Part-Time run showed they don't hold: under half of the LinkedIn listings it kept were part-time,
and most were neither local nor remote. So LinkedIn gets two passes:

1. On the raw results (``trust_server=True``), before dedup, a LinkedIn listing is only dropped when
   it explicitly carries a different job type — everything else costs nothing downstream.
2. After its description is fetched, :func:`enforce_fetched_linkedin` re-checks it with no trust.
   The fetch also reads the posting's own "Employment type" (``linkedin_scraper``), which decides
   the job type; the text cue is only a fallback (benefits text mentions "part-time" in full-time
   postings). A remote target's listing must say remote in its title or location — or be listed
   under just the country, which is how LinkedIn shows remote jobs; its description doesn't count.
3. A LinkedIn listing whose posting couldn't be fetched (rate limit, expired) can't be judged. With
   ``strict`` it is dropped rather than saved unchecked — it was never stored, so the next run finds
   it again and checks it then. (A 30-day backlog run that hit LinkedIn's rate limit saved 137
   unchecked listings, when only about a third of local LinkedIn listings are part-time.) Without
   ``strict`` it is kept.

With ``accept_contract``, contract listings count as a match too (hourly remote contract work is
often as flexible as part-time).
"""

import math
import re
from typing import Any, Dict, List, Optional, Set, Tuple

# Text that marks a listing as a given type when the board gave no job type.
_TYPE_CUES = {
    "parttime": re.compile(r"\bpart[\s-]?time\b|\bhours (?:per|a|/) ?week\b|\bprn\b|\bper[\s-]diem\b", re.I),
    "internship": re.compile(r"\bintern(?:ship)?s?\b|\bco-?op\b", re.I),
    "contract": re.compile(r"\bcontract(?:or)?\b|\bfreelance\b|\b1099\b|\bc2c\b", re.I),
    "fulltime": re.compile(r"\bfull[\s-]?time\b", re.I),
    "temporary": re.compile(r"\btemporary\b|\btemp\b|\bseasonal\b", re.I),
}
_REMOTE_CUE = re.compile(r"\bremote\b|\bwork from home\b|\bwfh\b|\btelecommut", re.I)
# A location that is only a country: how LinkedIn lists most remote jobs ("United States").
_COUNTRY_ONLY = re.compile(r"^\s*(united states( of america)?|usa|us)\s*$", re.I)

# Boards that honour job_type / is_remote server-side alongside hours_old.
_SERVER_FILTERED_SITES = {"linkedin"}


def _server_filtered(job: Dict[str, Any]) -> bool:
    return str(job.get("site") or "").strip().lower() in _SERVER_FILTERED_SITES


def _missing(value: Any) -> bool:
    return value is None or (isinstance(value, float) and math.isnan(value))


def normalize_job_type(value: Any) -> Optional[str]:
    """JobSpy's job type ("fulltime, parttime", a list, NaN, ...) as a clean comma list, or None."""
    if _missing(value):
        return None
    parts = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    types = []
    for part in parts:
        token = re.sub(r"[^a-z]", "", str(getattr(part, "value", part)).lower())
        if token and token not in ("nan", "none") and token not in types:
            types.append(token)
    return ", ".join(types)[:64] or None


def normalize_is_remote(value: Any) -> Optional[int]:
    """JobSpy's ``is_remote`` as 1 / 0, or None when unknown."""
    if _missing(value):
        return None
    if isinstance(value, str):
        value = value.strip().lower() in ("true", "1", "yes")
    return 1 if bool(value) else 0


def _types(job: Dict[str, Any]) -> Set[str]:
    jt = normalize_job_type(job.get("job_type"))
    return set(jt.split(", ")) if jt else set()


def _text(job: Dict[str, Any], *fields: str) -> str:
    return " ".join(str(job.get(f) or "") for f in fields if not _missing(job.get(f)))


def accepted_types(job_type: Optional[str], accept_contract: bool = False) -> Tuple[str, ...]:
    """The job types that count as a match: ``job_type``, plus contract when ``accept_contract``."""
    if not job_type:
        return ()
    return (job_type, "contract") if accept_contract and job_type != "contract" else (job_type,)


def matches_job_type(job: Dict[str, Any], job_type: str, trust_server: bool = True,
                     accept_contract: bool = False) -> bool:
    """True when the listing is ``job_type`` (or contract, with ``accept_contract``).

    The board's own type decides when there is one — for LinkedIn that is the posting's
    "Employment type", filled in by the description fetch. Otherwise the title/description cue.
    """
    wanted = accepted_types(job_type, accept_contract)
    types = _types(job)
    if types:
        return any(t in types for t in wanted)
    if trust_server and _server_filtered(job):
        return True
    text = _text(job, "title", "description")
    return any(_TYPE_CUES.get(t) and _TYPE_CUES[t].search(text) for t in wanted)


def enforce_job_type(jobs: List[Dict[str, Any]], job_type: Optional[str], strict: bool,
                     accept_contract: bool = False) -> Tuple[List[Dict[str, Any]], int]:
    """Keep only ``job_type`` listings when ``strict``. Returns ``(kept, dropped)``."""
    if not job_type or not strict:
        return jobs, 0
    kept = [j for j in jobs if matches_job_type(j, job_type, accept_contract=accept_contract)]
    return kept, len(jobs) - len(kept)


def is_remote_listing(job: Dict[str, Any], include_description: bool = True) -> bool:
    """True when the board flags the listing remote, or its location/title (/description) says so.

    ``include_description=False`` for LinkedIn postings: "remote" turns up in on-site postings'
    descriptions ("remote sensing", "not remote", "remote monitoring"), which kept on-site jobs in
    the first Part-Time re-check.
    """
    if normalize_is_remote(job.get("is_remote")) == 1:
        return True
    if _COUNTRY_ONLY.match(str(job.get("location") or "")):
        return True
    fields = ("location", "title", "description") if include_description else ("location", "title")
    return bool(_REMOTE_CUE.search(_text(job, *fields)))


def enforce_remote(jobs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Drop on-site listings returned by a remote search target. Returns ``(kept, dropped)``."""
    kept = [j for j in jobs
            if not j.get("target_remote") or _server_filtered(j) or is_remote_listing(j)]
    return kept, len(jobs) - len(kept)


def enforce_fetched_linkedin(jobs: List[Dict[str, Any]], job_type: Optional[str], strict: bool,
                             accept_contract: bool = False) -> Tuple[List[Dict[str, Any]], int, int, int]:
    """Second pass for LinkedIn listings once their postings are in (see the module docstring).

    Other boards' listings pass through untouched. Returns
    ``(kept, job_type_dropped, remote_dropped, unverified_dropped)``.
    """
    kept, type_dropped, remote_dropped, unverified = [], 0, 0, 0
    for job in jobs:
        if not _server_filtered(job):
            kept.append(job)
        elif not (str(job.get("description") or "").strip() or job.get("job_type")):
            if job_type and strict:
                unverified += 1  # posting not fetched: retried on the next run instead
            else:
                kept.append(job)
        elif job_type and strict and not matches_job_type(job, job_type, trust_server=False,
                                                          accept_contract=accept_contract):
            type_dropped += 1
        elif job.get("target_remote") and not is_remote_listing(job, include_description=False):
            remote_dropped += 1
        else:
            kept.append(job)
    return kept, type_dropped, remote_dropped, unverified
