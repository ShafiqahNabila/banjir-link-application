"""Officer dashboard: incident list, map, and incident actions."""
import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import CurrentUser, Forbidden, require_role
from app.incidents import OPEN_STATUSES, PRIORITY_ORDER
from app.supabase_client import get_admin_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/officer")

PHOTO_BUCKET = "report-photos"
STATUSES = ["reported", "verified", "in_progress", "resolved", "rejected"]
CLOSED_STATUSES = ["resolved", "rejected"]
TRUST_REWARD = 5      # report confirmed as real
TRUST_PENALTY = 20    # report rejected as fake

FLAG_LABELS = {
    "possible_manipulation": "Tried to trick the AI",
    "photo_not_flood": "Photo isn't a flood",
    "photo_reused": "Photo used before",
    "low_trust_account": "Low-trust account",
    "location_mismatch": "Location doesn't match district",
}

officer_only = require_role("officer", "admin")


# ---------- Helpers ----------

def _check_access(user: CurrentUser, incident: dict) -> None:
    """Officers may only see incidents in their own district. Admins see all.
    Stops an officer opening another district's incident by changing the URL (IDOR)."""
    if user.role != "admin" and incident["district_id"] != user.district_id:
        raise Forbidden()


def _sort_key(inc: dict):
    return (inc.get("is_sos", False), PRIORITY_ORDER.index(inc["priority"]), inc["last_report_at"])


def _audit(db, user: CurrentUser, action: str, incident_id: str, details: dict, request: Request):
    try:
        db.table("audit_logs").insert({
            "actor_id": user.id, "action": action, "entity_type": "incident",
            "entity_id": incident_id, "details": details,
            "ip_address": request.client.host if request.client else None,
        }).execute()
    except Exception as exc:
        logger.warning("Audit log failed: %s", exc)


def _signed_photo_url(db, path: str | None) -> str | None:
    if not path:
        return None
    try:
        res = db.storage.from_(PHOTO_BUCKET).create_signed_url(path, 600)  # valid 10 minutes
        return res.get("signedURL") or res.get("signedUrl") or res.get("signed_url")
    except Exception as exc:
        logger.warning("Signed URL failed: %s", exc)
        return None


def _adjust_trust(db, user_ids: set[str], change: int) -> None:
    for uid in user_ids:
        rows = db.table("profiles").select("trust_score").eq("id", uid).limit(1).execute().data
        if rows:
            new_score = max(0, min(100, rows[0]["trust_score"] + change))
            db.table("profiles").update({"trust_score": new_score}).eq("id", uid).execute()


# ---------- Dashboard ----------

@router.get("", response_class=HTMLResponse)
def dashboard(request: Request, view: str = "active", user: CurrentUser = Depends(officer_only)):
    db = get_admin_client()

    if user.role != "admin" and not user.district_id:
        return templates.TemplateResponse(request, "officer.html", {
            "user": user, "no_district": True, "incidents": [], "view": view})

    query = (db.table("incidents")
             .select("id, title, priority, priority_confirmed, priority_reason, confidence, status, "
                     "is_sos, report_count, latitude, longitude, created_at, last_report_at, "
                     "district_id, districts(name)"))
    if user.role != "admin":
        query = query.eq("district_id", user.district_id)
    if view == "closed":
        query = query.in_("status", CLOSED_STATUSES)
    elif view != "all":
        view = "active"
        query = query.in_("status", OPEN_STATUSES)
    incidents = query.order("last_report_at", desc=True).limit(200).execute().data
    incidents.sort(key=_sort_key, reverse=True)

    # Collect warning flags from each incident's reports
    flags_by_incident: dict[str, set] = {}
    if incidents:
        rows = (db.table("reports").select("incident_id, ai_extracted")
                .in_("incident_id", [i["id"] for i in incidents]).execute().data)
        for r in rows:
            flags = ((r.get("ai_extracted") or {}).get("flags")) or []
            flags_by_incident.setdefault(r["incident_id"], set()).update(flags)
    for inc in incidents:
        inc["flag_labels"] = [FLAG_LABELS.get(f, f) for f in sorted(flags_by_incident.get(inc["id"], []))]

    district_name = None
    if user.role != "admin":
        d = db.table("districts").select("name").eq("id", user.district_id).limit(1).execute().data
        district_name = d[0]["name"] if d else None

    counts = {p: sum(1 for i in incidents if i["priority"] == p and i["status"] in OPEN_STATUSES)
              for p in PRIORITY_ORDER}
    map_points = [
        {"id": i["id"], "lat": i["latitude"], "lng": i["longitude"], "priority": i["priority"],
         "title": i["title"] or "Flood report", "sos": i["is_sos"]}
        for i in incidents if i["latitude"] is not None and i["longitude"] is not None
    ]
    return templates.TemplateResponse(request, "officer.html", {
        "user": user, "incidents": incidents, "view": view, "counts": counts,
        "district_name": district_name, "map_points": map_points,
    })


# ---------- Incident detail ----------

@router.get("/incidents/{incident_id}", response_class=HTMLResponse)
def incident_detail(request: Request, incident_id: str, saved: str = "",
                    user: CurrentUser = Depends(officer_only)):
    db = get_admin_client()
    rows = (db.table("incidents")
            .select("*, districts(name, states(name)), profiles(full_name)")
            .eq("id", incident_id).limit(1).execute().data)
    if not rows:
        return templates.TemplateResponse(request, "not_found.html", {"user": user}, status_code=404)
    incident = rows[0]
    _check_access(user, incident)

    reports = (db.table("reports")
               .select("id, description, created_at, photo_path, photo_reused, latitude, longitude, "
                       "location_check, location_found, ai_status, ai_priority, ai_reason, ai_extracted, profiles(full_name, trust_score)")
               .eq("incident_id", incident_id).order("created_at").execute().data)
    for r in reports:
        r["photo_url"] = _signed_photo_url(db, r.get("photo_path"))
        extracted = r.get("ai_extracted") or {}
        r["analysis"] = extracted.get("analysis") or {}
        r["photo_check"] = extracted.get("photo")
        r["flag_labels"] = [FLAG_LABELS.get(f, f) for f in (extracted.get("flags") or [])]

    return templates.TemplateResponse(request, "incident_detail.html", {
        "user": user, "incident": incident, "reports": reports, "saved": saved,
        "priorities": PRIORITY_ORDER[::-1], "statuses": STATUSES,
    })


@router.post("/incidents/{incident_id}/update")
def update_incident(
    request: Request,
    incident_id: str,
    action: str = Form(...),
    priority: str = Form(""),
    status: str = Form(""),
    mark_fake: str = Form(""),
    user: CurrentUser = Depends(officer_only),
):
    db = get_admin_client()
    rows = db.table("incidents").select("id, district_id, status, priority").eq("id", incident_id).limit(1).execute().data
    if not rows:
        return RedirectResponse("/officer", status_code=303)
    incident = rows[0]
    _check_access(user, incident)

    # Conflict of interest: officers can't handle incidents they reported themselves
    # (otherwise they could verify their own reports and raise their own trust score)
    reporter_ids = {r["user_id"] for r in
                    db.table("reports").select("user_id").eq("incident_id", incident_id).execute().data}
    if user.role != "admin" and user.id in reporter_ids:
        return RedirectResponse(f"/officer/incidents/{incident_id}?saved=own", status_code=303)

    if action == "confirm_priority" and priority in PRIORITY_ORDER:
        db.table("incidents").update({"priority": priority, "priority_confirmed": True}).eq("id", incident_id).execute()
        _audit(db, user, "incident.priority_confirmed", incident_id,
               {"from": incident["priority"], "to": priority}, request)

    elif action == "set_status" and status in STATUSES and status != incident["status"]:
        db.table("incidents").update({"status": status}).eq("id", incident_id).execute()
        if status == "verified" and incident["status"] == "reported":
            _adjust_trust(db, reporter_ids, +TRUST_REWARD)
        if status == "rejected" and mark_fake == "1":
            _adjust_trust(db, reporter_ids, -TRUST_PENALTY)
        _audit(db, user, "incident.status_changed", incident_id,
               {"from": incident["status"], "to": status, "marked_fake": mark_fake == "1"}, request)

    elif action == "assign_me":
        db.table("incidents").update({"assigned_to": user.id}).eq("id", incident_id).execute()
        _audit(db, user, "incident.assigned", incident_id, {"to": user.id}, request)

    return RedirectResponse(f"/officer/incidents/{incident_id}?saved=1", status_code=303)
