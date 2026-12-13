"""Grouping reports into incidents.

Several people often report the same flooded road. Reports in the same district,
within 300 m of each other and less than 24 hours apart, become one incident.
"""
import logging
import math
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

MATCH_RADIUS_M = 300
MATCH_WINDOW = timedelta(hours=24)
PRIORITY_ORDER = ["low", "medium", "high", "critical"]
CONFIDENCE_ORDER = ["low", "medium", "high"]
OPEN_STATUSES = ["reported", "verified", "in_progress"]


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Distance between two GPS points in metres (haversine formula)."""
    r = 6_371_000
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def nearest_incident(lat: float, lng: float, incidents: list[dict]) -> dict | None:
    """The closest incident within MATCH_RADIUS_M, or None."""
    best, best_d = None, MATCH_RADIUS_M
    for inc in incidents:
        if inc.get("latitude") is None or inc.get("longitude") is None:
            continue
        d = distance_m(lat, lng, inc["latitude"], inc["longitude"])
        if d <= best_d:
            best, best_d = inc, d
    return best


def higher(a: str, b: str, order: list[str]) -> str:
    return a if order.index(a) >= order.index(b) else b


def attach_report(db, report: dict, priority: str, reason: str, confidence: str, summary: str | None) -> str:
    """Put a report into an existing nearby incident, or start a new one. Returns the incident id."""
    now = datetime.now(timezone.utc)
    lat, lng = report.get("latitude"), report.get("longitude")

    match = None
    if lat is not None and lng is not None:
        since = (now - MATCH_WINDOW).isoformat()
        candidates = (db.table("incidents")
                      .select("id, latitude, longitude, priority, confidence, priority_confirmed, report_count")
                      .eq("district_id", report["district_id"])
                      .in_("status", OPEN_STATUSES)
                      .gte("last_report_at", since)
                      .execute().data)
        match = nearest_incident(lat, lng, candidates)

    if match:
        new_priority = higher(priority, match["priority"], PRIORITY_ORDER)
        update = {
            "report_count": match["report_count"] + 1,
            "last_report_at": now.isoformat(),
            "confidence": higher(confidence, match["confidence"], CONFIDENCE_ORDER),
        }
        if new_priority != match["priority"]:
            # A more serious report came in: raise it and ask an officer to re-check
            update.update(priority=new_priority, priority_reason=reason, priority_confirmed=False)
        db.table("incidents").update(update).eq("id", match["id"]).execute()
        incident_id = match["id"]
    else:
        incident_id = db.table("incidents").insert({
            "district_id": report["district_id"],
            "title": (summary or report["description"])[:200],
            "latitude": lat,
            "longitude": lng,
            "priority": priority,
            "priority_reason": reason,
            "confidence": confidence,
            "is_sos": report.get("is_sos", False),
            "last_report_at": now.isoformat(),
        }).execute().data[0]["id"]

    db.table("reports").update({"incident_id": incident_id}).eq("id", report["id"]).execute()
    return incident_id
