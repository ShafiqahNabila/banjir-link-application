"""Live weather warnings from MET Malaysia (via the data.gov.my open API).

Results are cached for 10 minutes so the home page stays fast and we don't
call the government API on every visit.
"""
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import httpx

logger = logging.getLogger(__name__)

API_URL = "https://api.data.gov.my/weather/warning/"
CACHE_SECONDS = 600
MYT = timezone(timedelta(hours=8))  # Malaysia has no daylight saving

# Severity order: higher number = more serious
SEVERITY = {
    "danger":   {"rank": 4, "label": "Bahaya / Danger"},
    "severe":   {"rank": 3, "label": "Buruk / Severe"},
    "alert":    {"rank": 2, "label": "Waspada / Alert"},
    "advisory": {"rank": 1, "label": "Makluman / Advisory"},
}


@dataclass
class Warning:
    title_en: str
    title_bm: str
    severity: str
    severity_label: str
    rank: int
    is_rain: bool
    issued: datetime | None
    valid_from: datetime | None
    valid_to: datetime | None
    text_en: str
    instruction_en: str


_cache = {"at": 0.0, "data": None, "ok": False}
_lock = threading.Lock()


def _parse_time(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=MYT)


# Level words MET uses. In titles a plain level word is enough. In the longer
# warning text we only trust the full phrase ("Tahap Buruk", "Severe Level"),
# because words like "cuaca buruk" (bad weather) or "berbahaya" (dangerous)
# appear in ordinary sentences and must not raise the level.
TITLE_LEVELS = [
    ("danger", re.compile(r"\bbahaya\b|\bdanger\b", re.I)),
    ("severe", re.compile(r"\bburuk\b|\bsevere\b", re.I)),
    ("alert",  re.compile(r"\bwaspada\b|\balert\b", re.I)),
]
TEXT_LEVELS = [
    ("danger", re.compile(r"\btahap\s+bahaya\b|\bdanger\s+level\b", re.I)),
    ("severe", re.compile(r"\btahap\s+buruk\b|\bsevere\s+level\b", re.I)),
    ("alert",  re.compile(r"\btahap\s+waspada\b|\balert\s+level\b", re.I)),
]
THUNDERSTORM = re.compile(r"ribut\s+petir|thunderstorm", re.I)
NO_WARNING = re.compile(r"\bno\s+advisory\b|\btiada\s+nasihat\b|\btiada\s+amaran\b|\bno\s+warning\b", re.I)


def _severity(title_bm: str, title_en: str, text: str = "") -> str:
    """Most serious level mentioned in the title, or failing that in the warning text."""
    title = f"{title_bm} {title_en}"
    for source, patterns in ((title, TITLE_LEVELS), (text, TEXT_LEVELS)):
        for level, pattern in patterns:   # checked from most to least serious
            if pattern.search(source):
                return level
    if THUNDERSTORM.search(title):
        return "alert"
    return "advisory"


def _is_placeholder(title_bm: str, title_en: str) -> bool:
    """MET sometimes publishes 'No Advisory / Tiada Nasihat' entries. These are not warnings."""
    return bool(NO_WARNING.search(f"{title_bm} {title_en}"))


def _is_rain(title_bm: str, title_en: str) -> bool:
    text = f"{title_bm} {title_en}".lower()
    return any(word in text for word in ("hujan", "rain", "ribut petir", "thunderstorm"))


def _fetch() -> list[Warning]:
    response = httpx.get(API_URL, params={"limit": 50}, timeout=5, follow_redirects=True)
    response.raise_for_status()
    now = datetime.now(MYT)
    warnings = []
    for item in response.json():
        issue = item.get("warning_issue") or {}
        title_en = (issue.get("title_en") or "").strip()
        title_bm = (issue.get("title_bm") or "").strip()
        issued = _parse_time(issue.get("issued"))
        valid_to = _parse_time(item.get("valid_to"))

        if _is_placeholder(title_bm, title_en):
            continue

        # Keep only warnings that are still in force
        if valid_to and valid_to < now:
            continue
        if not valid_to and (not issued or now - issued > timedelta(hours=24)):
            continue

        text_en = (item.get("text_en") or "").strip()
        text_bm = (item.get("text_bm") or "").strip()
        sev = _severity(title_bm, title_en, f"{text_bm} {text_en}")
        warnings.append(Warning(
            title_en=title_en or title_bm or "Weather warning",
            title_bm=title_bm,
            severity=sev,
            severity_label=SEVERITY[sev]["label"],
            rank=SEVERITY[sev]["rank"],
            is_rain=_is_rain(title_bm, title_en),
            issued=issued,
            valid_from=_parse_time(item.get("valid_from")),
            valid_to=valid_to,
            text_en=text_en,
            instruction_en=(item.get("instruction_en") or "").strip(),
        ))

    warnings = keep_latest_issue(warnings)

    # Most serious first, rain before other kinds, newest first
    warnings.sort(key=lambda w: (w.rank, w.is_rain, w.issued or datetime.min.replace(tzinfo=MYT)), reverse=True)
    return warnings


def keep_latest_issue(warnings: list[Warning]) -> list[Warning]:
    """MET re-issues a warning when it's updated, and the older copy can still look
    'in force'. Keep only the most recently issued warning of each kind."""
    latest: dict[str, Warning] = {}
    oldest = datetime.min.replace(tzinfo=MYT)
    for w in warnings:
        key = w.title_en.lower()
        if key not in latest or (w.issued or oldest) > (latest[key].issued or oldest):
            latest[key] = w
    return list(latest.values())


def get_active_warnings() -> tuple[list[Warning], bool, datetime | None]:
    """Returns (warnings, data_available, last_updated)."""
    with _lock:
        if _cache["data"] is not None and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["data"], _cache["ok"], _cache.get("updated")
        try:
            data, ok = _fetch(), True
        except Exception as exc:
            logger.warning("MET warnings unavailable: %s", exc)
            # Keep showing the last good data if we have it
            if _cache["ok"]:
                return _cache["data"], True, _cache.get("updated")
            data, ok = [], False
        # Good data is kept for 10 minutes; after a failure, try again in 1 minute
        cached_at = time.time() if ok else time.time() - CACHE_SECONDS + 60
        _cache.update(at=cached_at, data=data, ok=ok, updated=datetime.now(MYT))
        return data, ok, _cache["updated"]


def overall_level(warnings: list[Warning]) -> str:
    """The most serious level in force, or 'clear'."""
    if not warnings:
        return "clear"
    return max(warnings, key=lambda w: w.rank).severity
