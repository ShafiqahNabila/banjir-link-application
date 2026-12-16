"""Public flood alerts: officers draft them (with AI help), edit, then publish.

Nothing reaches the public without an officer pressing Publish.
"""
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import config
from app.ai.alerts import draft_alert
from app.auth import CurrentUser, Forbidden, require_role
from app.rate_limit import limiter
from app.supabase_client import get_admin_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/officer/alerts")
officer_only = require_role("officer", "admin")

PUBLIC_WINDOW = timedelta(hours=72)
LIMITS = {"title_en": 90, "title_bm": 90, "body_en": 700, "body_bm": 700}


# ---------- Shared helpers ----------

def get_published_alerts(limit: int = 5) -> list[dict]:
    """Latest published alerts (last 72 hours), for the public home pages."""
    try:
        since = (datetime.now(timezone.utc) - PUBLIC_WINDOW).isoformat()
        return (get_admin_client().table("alerts")
                .select("id, title_en, body_en, title_bm, body_bm, published_at, districts(name, states(name))")
                .eq("status", "published").gte("published_at", since)
                .order("published_at", desc=True).limit(limit).execute().data)
    except Exception as exc:
        logger.warning("Could not load alerts: %s", exc)
        return []


def _check_district(user: CurrentUser, district_id: int) -> None:
    if user.role != "admin" and district_id != user.district_id:
        raise Forbidden()


def _audit(db, user, action, alert_id, details, request):
    try:
        db.table("audit_logs").insert({
            "actor_id": user.id, "action": action, "entity_type": "alert", "entity_id": alert_id,
            "details": details, "ip_address": request.client.host if request.client else None,
        }).execute()
    except Exception as exc:
        logger.warning("Audit log failed: %s", exc)


def _districts(db):
    return (db.table("districts").select("id, name, states(name)").order("name").execute().data)


# ---------- List and create ----------

@router.get("", response_class=HTMLResponse)
def alerts_home(request: Request, incident: str | None = None, error: str = "",
                user: CurrentUser = Depends(officer_only)):
    db = get_admin_client()
    query = db.table("alerts").select("id, title_en, status, ai_drafted, created_at, published_at, districts(name)")
    if user.role != "admin":
        query = query.eq("district_id", user.district_id)
    alerts = query.order("created_at", desc=True).limit(50).execute().data

    prefill, incident_row = "", None
    if incident:
        rows = db.table("incidents").select("id, title, district_id").eq("id", incident).limit(1).execute().data
        if rows:
            _check_district(user, rows[0]["district_id"])
            incident_row = rows[0]
            prefill = rows[0]["title"] or ""

    return templates.TemplateResponse(request, "alerts.html", {
        "user": user, "alerts": alerts, "prefill": prefill, "incident": incident_row,
        "districts": _districts(db) if user.role == "admin" else [], "error": error,
        "ai_available": bool(config.OPENAI_API_KEY),
    })


@router.post("/draft")
@limiter.limit("10/minute")
def create_draft(
    request: Request,
    notes: str = Form(..., max_length=1000),
    incident_id: str = Form(""),
    district_id: int | None = Form(None),
    user: CurrentUser = Depends(officer_only),
):
    db = get_admin_client()
    notes = notes.strip()
    if not notes:
        return RedirectResponse("/officer/alerts?error=notes", status_code=303)

    incident = None
    if incident_id:
        rows = db.table("incidents").select("id, title, district_id").eq("id", incident_id).limit(1).execute().data
        incident = rows[0] if rows else None
    target_district = incident["district_id"] if incident else (
        district_id if user.role == "admin" else user.district_id)
    if not target_district:
        return RedirectResponse("/officer/alerts?error=district", status_code=303)
    _check_district(user, target_district)

    d = db.table("districts").select("name, states(name)").eq("id", target_district).limit(1).execute().data
    district_name = d[0]["name"] if d else "Unknown"
    state_name = (d[0].get("states") or {}).get("name", "") if d else ""
    centres = (db.table("relief_centres").select("name").eq("district_id", target_district)
               .eq("status", "open").limit(5).execute().data)

    row = {"district_id": target_district, "status": "draft", "created_by": user.id,
           "officer_notes": notes, "incident_id": incident["id"] if incident else None}
    try:
        draft = draft_alert(notes, district_name, state_name,
                            incident["title"] if incident else None, [c["name"] for c in centres])
        row.update(draft.model_dump(), ai_drafted=True)
    except Exception as exc:
        # No AI (or it failed): start a blank draft for the officer to write
        logger.warning("AI alert draft failed: %s", exc)
        row.update(title_en="Flood alert", body_en=notes[:700],
                   title_bm="Amaran banjir", body_bm=notes[:700], ai_drafted=False)

    alert = db.table("alerts").insert(row).execute().data[0]
    _audit(db, user, "alert.drafted", alert["id"], {"ai_drafted": row["ai_drafted"]}, request)
    return RedirectResponse(f"/officer/alerts/{alert['id']}", status_code=303)


# ---------- Edit, publish, withdraw ----------

def _load(db, alert_id: str, user: CurrentUser) -> dict | None:
    rows = (db.table("alerts").select("*, districts(name, states(name))")
            .eq("id", alert_id).limit(1).execute().data)
    if not rows:
        return None
    _check_district(user, rows[0]["district_id"])
    return rows[0]


@router.get("/{alert_id}", response_class=HTMLResponse)
def edit_alert(request: Request, alert_id: str, saved: str = "", user: CurrentUser = Depends(officer_only)):
    db = get_admin_client()
    alert = _load(db, alert_id, user)
    if not alert:
        return templates.TemplateResponse(request, "not_found.html", {"user": user}, status_code=404)
    return templates.TemplateResponse(request, "alert_edit.html", {
        "user": user, "alert": alert, "saved": saved, "limits": LIMITS})


@router.post("/{alert_id}")
def update_alert(
    request: Request,
    alert_id: str,
    action: str = Form(...),
    title_en: str = Form("", max_length=90),
    body_en: str = Form("", max_length=700),
    title_bm: str = Form("", max_length=90),
    body_bm: str = Form("", max_length=700),
    user: CurrentUser = Depends(officer_only),
):
    db = get_admin_client()
    alert = _load(db, alert_id, user)
    if not alert:
        return RedirectResponse("/officer/alerts", status_code=303)
    now = datetime.now(timezone.utc).isoformat()

    if action == "withdraw" and alert["status"] == "published":
        db.table("alerts").update({"status": "withdrawn", "withdrawn_at": now}).eq("id", alert_id).execute()
        _audit(db, user, "alert.withdrawn", alert_id, {}, request)
        return RedirectResponse(f"/officer/alerts/{alert_id}?saved=withdrawn", status_code=303)

    if alert["status"] != "draft" or action not in ("save", "publish"):
        return RedirectResponse(f"/officer/alerts/{alert_id}", status_code=303)

    fields = {k: v.strip() for k, v in
              {"title_en": title_en, "body_en": body_en, "title_bm": title_bm, "body_bm": body_bm}.items()}
    if any(not v for v in fields.values()):
        return RedirectResponse(f"/officer/alerts/{alert_id}?saved=missing", status_code=303)

    update = dict(fields)
    if action == "publish":
        update.update(status="published", approved_by=user.id, published_at=now)
    db.table("alerts").update(update).eq("id", alert_id).execute()
    _audit(db, user, "alert.published" if action == "publish" else "alert.edited", alert_id,
           {"was_ai_drafted": alert["ai_drafted"]}, request)
    return RedirectResponse(f"/officer/alerts/{alert_id}?saved={'published' if action == 'publish' else 'saved'}",
                            status_code=303)
