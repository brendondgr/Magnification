"""
Post-scrape enforcement of the job type and remote filters.

JobSpy's Indeed scraper can apply only one of ``hours_old`` or ``job_type``/``is_remote``
(``jobspy/indeed/__init__.py::_build_filters``). Every search here sets ``hours_old``, so Indeed
silently ignores the job type and remote filters and returns full-time and on-site listings. These
functions re-apply both filters to the raw results using the ``job_type`` and ``is_remote`` fields
JobSpy returns, plus text cues for listings whose board didn't say.

LinkedIn applies both filters server-side even with ``hours_old`` (``f_JT`` / ``f_WT``), and its
results arrive with no description and often no job type, so a LinkedIn listing is only dropped when
it explicitly carries a different job type; it is never dropped on the remote rule (JobSpy guesses
LinkedIn's ``is_remote`` from text it doesn't have yet).

They run on raw JobSpy records, before dedup, so a dropped listing costs no LinkedIn fetch or
analysis.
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


def matches_job_type(job: Dict[str, Any], job_type: str) -> bool:
    """True when the listing is ``job_type``: by the board's type, else by its title/description."""
    types = _types(job)
    if types:
        return job_type in types
    if _server_filtered(job):
        return True
    cue = _TYPE_CUES.get(job_type)
    return bool(cue and cue.search(_text(job, "title", "description")))


def enforce_job_type(jobs: List[Dict[str, Any]], job_type: Optional[str],
                     strict: bool) -> Tuple[List[Dict[str, Any]], int]:
    """Keep only ``job_type`` listings when ``strict``. Returns ``(kept, dropped)``."""
    if not job_type or not strict:
        return jobs, 0
    kept = [j for j in jobs if matches_job_type(j, job_type)]
    return kept, len(jobs) - len(kept)


def is_remote_listing(job: Dict[str, Any]) -> bool:
    """True when the board flags the listing remote, or its location/title/description says so."""
    if normalize_is_remote(job.get("is_remote")) == 1:
        return True
    return bool(_REMOTE_CUE.search(_text(job, "location", "title", "description")))


def enforce_remote(jobs: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Drop on-site listings returned by a remote search target. Returns ``(kept, dropped)``."""
    kept = [j for j in jobs
            if not j.get("target_remote") or _server_filtered(j) or is_remote_listing(j)]
    return kept, len(jobs) - len(kept)
