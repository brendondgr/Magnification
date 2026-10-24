"""
Search targets: *where* each search runs.

``jobs_config.json`` can list several targets in ``search_locations``, each run as its own search
(every term × country × target is one JobSpy task):

    {"location": "Tallahassee, FL", "distance": 25}   # on-site / hybrid within a radius
    {"remote": true}                                    # remote, within the selected countries

A config without ``search_locations`` falls back to the single legacy ``location`` string, which is
passed through exactly as before (no distance, no remote flag).
"""

from typing import Any, Dict, List, Optional

DEFAULT_DISTANCE = 25
MAX_DISTANCE = 200
REMOTE_LABEL = "Remote"

# JobSpy's LinkedIn search needs a place to look for remote jobs in; use the country itself.
_COUNTRY_LOCATIONS = {"usa": "United States", "us": "United States", "united states": "United States",
                      "uk": "United Kingdom"}


def _distance(value: Any) -> int:
    try:
        return min(max(int(value), 1), MAX_DISTANCE)
    except (TypeError, ValueError):
        return DEFAULT_DISTANCE


def normalize_search_locations(config: Dict[str, Any],
                               location_override: Optional[str] = None) -> List[Dict[str, Any]]:
    """The config's search targets as ``{remote, location, distance, label}`` dicts (never empty).

    ``location_override`` (an explicit ``location`` argument to the scrape) wins over the config and
    behaves like the legacy single ``location``.
    """
    targets: List[Dict[str, Any]] = []
    seen = set()
    raw = config.get("search_locations") if location_override is None else None
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        if entry.get("remote"):
            target = {"remote": True, "location": None, "distance": None, "label": REMOTE_LABEL}
        else:
            location = " ".join(str(entry.get("location") or "").split())
            if not location:
                continue
            distance = _distance(entry.get("distance", DEFAULT_DISTANCE))
            target = {"remote": False, "location": location, "distance": distance,
                      "label": f"{location} ({distance} mi)"}
        key = (target["remote"], (target["location"] or "").lower())
        if key not in seen:
            seen.add(key)
            targets.append(target)
    if targets:
        return targets

    legacy = location_override if location_override is not None else config.get("location", "")
    legacy = (legacy or "").strip() or None
    return [{"remote": False, "location": legacy, "distance": None, "label": legacy or ""}]


def remote_location_for(country: str) -> str:
    """The location string a remote search in ``country`` passes to JobSpy."""
    return _COUNTRY_LOCATIONS.get((country or "").strip().lower(), country)
