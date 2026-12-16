"""SOS: a resident in danger presses and holds one button.

The SOS goes straight to the officers as a CRITICAL incident (no waiting for the AI).
Protections: logged-in residents only, 10-minute cooldown, and officers can mark a
false SOS as fake, which lowers the sender's trust score.
"""
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.ai.pipeline import process_report
from app.auth import CurrentUser, require_role
from app.rate_limit import limiter
from app.relief import MY_LAT, MY_LNG, _coord, load_centres, nearest_centres
from app.supabase_client import get_admin_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter()

SOS_COOLDOWN = timedelta(minutes=10)


def _districts_and_last(db, user_id: str):
    states = db.table("states").select("id, name").order("name").execute().data
    districts = db.table("districts").select("id, name, state_id").order("name").execute().data
    used = {d["state_id"] for d in districts}
    last = (db.table("reports").select("district_id").eq("user_id", user_id)
            .order("created_at", desc=True).limit(1).execute().data)
    return [s for s in states if s["id"] in used], districts, (last[0]["district_id"] if last else None)


@router.get("/sos", response_class=HTMLResponse)
def sos_page(request: Request, user: CurrentUser = Depends(require_role("resident")), error: str = ""):
    db = get_admin_client()
    states, districts, last_district = _districts_and_last(db, user.id)
    return templates.TemplateResponse(request, "sos.html", {
        "user": user, "states": states, "districts": districts,
        "last_district": last_district, "error": error,
    })


@router.post("/sos")
@limiter.limit("3/minute")
def send_sos(
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_role("resident")),
    district_id: int = Form(...),
    note: str = Form("", max_length=500),
    latitude: str = Form(""),
    longitude: str = Form(""),
):
    db = get_admin_client()

    # Cooldown: one SOS every 10 minutes per account
    prof = db.table("profiles").select("last_sos_at").eq("id", user.id).limit(1).execute().data
    last = prof[0]["last_sos_at"] if prof else None
    if last:
        last_dt = datetime.fromisoformat(last.replace("Z", "+00:00"))
        if datetime.now(timezone.utc) - last_dt < SOS_COOLDOWN:
            return RedirectResponse("/sos/sent?repeat=1", status_code=303)

    if not db.table("districts").select("id").eq("id", district_id).limit(1).execute().data:
        return RedirectResponse("/sos?error=district", status_code=303)

    lat, lng = _coord(latitude, *MY_LAT), _coord(longitude, *MY_LNG)
    if lat is None or lng is None:
        lat = lng = None
    note = note.strip()
    description = f"SOS: {note}" if note else "SOS: resident needs urgent help."

    report = db.table("reports").insert({
        "user_id": user.id, "district_id": district_id, "description": description,
        "latitude": lat, "longitude": lng, "is_sos": True,
    }).execute().data[0]

    # Create the incident immediately: an SOS must not wait for the AI
    incident = db.table("incidents").insert({
        "district_id": district_id,
        "title": description[:200],
        "latitude": lat, "longitude": lng,
        "priority": "critical",
        "priority_reason": "SOS sent by a resident. Contact them and confirm.",
        "confidence": "low",
        "is_sos": True,
        "last_report_at": datetime.now(timezone.utc).isoformat(),
    }).execute().data[0]
    db.table("reports").update({"incident_id": incident["id"]}).eq("id", report["id"]).execute()
    db.table("profiles").update({"last_sos_at": datetime.now(timezone.utc).isoformat()}).eq("id", user.id).execute()

    try:
        db.table("audit_logs").insert({
            "actor_id": user.id, "action": "sos.sent", "entity_type": "incident",
            "entity_id": incident["id"], "details": {"district_id": district_id, "has_gps": lat is not None},
            "ip_address": request.client.host if request.client else None,
        }).execute()
    except Exception as exc:
        logger.warning("Audit log failed: %s", exc)

    # The AI still reads the note in the background (it never lowers an SOS incident)
    background_tasks.add_task(process_report, report["id"])

    query = f"?lat={lat}&lng={lng}" if lat is not None else ""
    return RedirectResponse(f"/sos/sent{query}", status_code=303)


@router.get("/sos/sent", response_class=HTMLResponse)
def sos_sent(request: Request, lat: str | None = None, lng: str | None = None, repeat: int = 0,
             user: CurrentUser = Depends(require_role("resident"))):
    la, ln = _coord(lat, *MY_LAT), _coord(lng, *MY_LNG)
    nearest = nearest_centres(load_centres(), la, ln, limit=3) if la is not None and ln is not None else []
    return templates.TemplateResponse(request, "sos_sent.html", {
        "user": user, "nearest": nearest, "repeat": bool(repeat),
    })
