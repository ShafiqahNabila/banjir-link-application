"""Checks that a report's GPS location is really in the district the resident chose.

Uses OpenStreetMap's free Nominatim service to look up which place a GPS point is in.
Nominatim's usage policy: at most 1 request per second and a clear User-Agent,
so we space requests out and cache results.
"""
import logging
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

import httpx

from app import config

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/reverse"
_lock = threading.Lock()
_last_call = 0.0


@dataclass(frozen=True)
class LocationCheck:
    status: str            # "match", "mismatch" or "unknown"
    found: str | None      # e.g. "Hulu Langat, Selangor"


def _normalise(name: str) -> str:
    name = name.lower().strip()
    for word in ("daerah ", "jajahan ", " district", "district of "):
        name = name.replace(word, "")
    return " ".join(name.split())


def compare_address(address: dict, district: str, state: str) -> LocationCheck:
    """Compare an OpenStreetMap address with the district/state the resident chose."""
    values = [_normalise(str(v)) for k, v in address.items()
              if k not in ("country", "country_code", "postcode")]
    found_state = address.get("state")
    found_area = (address.get("county") or address.get("state_district")
                  or address.get("city") or address.get("town") or address.get("municipality"))
    found = ", ".join(x for x in (found_area, found_state) if x) or None

    if address.get("country_code") and address["country_code"] != "my":
        return LocationCheck("mismatch", found or "outside Malaysia")
    if found_state and _normalise(state) not in _normalise(found_state):
        return LocationCheck("mismatch", found)
    if any(_normalise(district) in v for v in values):
        return LocationCheck("match", found)
    if not found_area:
        return LocationCheck("unknown", found)
    return LocationCheck("mismatch", found)


@lru_cache(maxsize=2000)
def _reverse(lat_r: float, lng_r: float) -> dict | None:
    global _last_call
    with _lock:
        wait = 1.1 - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        response = httpx.get(
            NOMINATIM_URL,
            params={"lat": lat_r, "lon": lng_r, "format": "jsonv2",
                    "zoom": 10, "addressdetails": 1},
            headers={"User-Agent": config.NOMINATIM_USER_AGENT, "Accept-Language": "ms,en"},
            timeout=6,
        )
    response.raise_for_status()
    return response.json().get("address")


def check_location(lat: float | None, lng: float | None, district: str, state: str) -> LocationCheck:
    if lat is None or lng is None:
        return LocationCheck("unknown", None)
    try:
        # Round to ~100 m so nearby reports share the cached answer
        address = _reverse(round(lat, 3), round(lng, 3))
    except Exception as exc:
        logger.warning("Location lookup failed: %s", exc)
        return LocationCheck("unknown", None)
    if not address:
        return LocationCheck("unknown", None)
    return compare_address(address, district, state)
