"""Admin pages: users and roles, districts, relief centres and the audit log.

Officers can also update the status and occupancy of relief centres in their own district.
"""
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.auth import CurrentUser, Forbidden, require_role
from app.relief import MY_LAT, MY_LNG, _coord
from app.supabase_client import get_admin_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter()
admin_only = require_role("admin")
staff_only = require_role("officer", "admin")

ROLES = ["resident", "officer", "admin"]
CENTRE_STATUSES = ["open", "full", "closed"]


def _audit(db, user, action, entity_type, entity_id, details, request):
    try:
        db.table("audit_logs").insert({
            "actor_id": user.id, "action": action, "entity_type": entity_type,
            "entity_id": str(entity_id), "details": details,
            "ip_address": request.client.host if request.client else None,
        }).execute()
    except Exception as exc:
        logger.warning("Audit log failed: %s", exc)


def _districts(db):
    return db.table("districts").select("id, name, state_id, latitude, longitude, states(name)").order("name").execute().data


def _auth_users(db) -> dict[str, dict]:
    """Emails and sign-in info come from Supabase Auth, not our tables."""
    users = db.auth.admin.list_users(page=1, per_page=1000)
    return {u.id: {"email": u.email, "confirmed": bool(u.email_confirmed_at),
                   "last_sign_in": u.last_sign_in_at} for u in users}


# ---------- Overview ----------

@router.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request, user: CurrentUser = Depends(admin_only)):
    db = get_admin_client()
    profiles = db.table("profiles").select("role, is_suspended").execute().data
    open_incidents = (db.table("incidents").select("id", count="exact")
                      .in_("status", ["reported", "verified", "in_progress"]).execute().count or 0)
    centres = db.table("relief_centres").select("status").execute().data
    stats = {
        "residents": sum(p["role"] == "resident" for p in profiles),
        "officers": sum(p["role"] == "officer" for p in profiles),
        "admins": sum(p["role"] == "admin" for p in profiles),
        "suspended": sum(p["is_suspended"] for p in profiles),
        "open_incidents": open_incidents,
        "centres_open": sum(c["status"] == "open" for c in centres),
        "centres_total": len(centres),
    }
    return templates.TemplateResponse(request, "admin.html", {"user": user, "stats": stats})


# ---------- Users ----------

@router.get("/admin/users", response_class=HTMLResponse)
def users_page(request: Request, q: str = "", saved: str = "", error: str = "",
               user: CurrentUser = Depends(admin_only)):
    db = get_admin_client()
    auth_users = _auth_users(db)
    profiles = (db.table("profiles")
                .select("id, full_name, role, district_id, trust_score, is_suspended, created_at")
                .order("created_at").execute().data)
    rows = []
    needle = q.strip().lower()
    for p in profiles:
        info = auth_users.get(p["id"], {})
        p.update(email=info.get("email", ""), confirmed=info.get("confirmed", False))
        if needle and needle not in (p["email"] or "").lower() and needle not in (p["full_name"] or "").lower():
            continue
        rows.append(p)
    return templates.TemplateResponse(request, "admin_users.html", {
        "user": user, "rows": rows, "q": q, "roles": ROLES, "districts": _districts(db),
        "saved": saved, "error": error,
    })


@router.post("/admin/users/{user_id}")
def update_user(
    request: Request,
    user_id: str,
    role: str = Form(...),
    district_id: str = Form(""),
    suspended: str = Form(""),
    reset_trust: str = Form(""),
    user: CurrentUser = Depends(admin_only),
):
    db = get_admin_client()
    if role not in ROLES:
        return RedirectResponse("/admin/users?error=role", status_code=303)
    district = int(district_id) if district_id.isdigit() else None
    if role == "officer" and not district:
        return RedirectResponse("/admin/users?error=district", status_code=303)
    # Stop an admin locking themselves out
    if user_id == user.id and (role != "admin" or suspended == "1"):
        return RedirectResponse("/admin/users?error=self", status_code=303)

    before = db.table("profiles").select("role, district_id, is_suspended, trust_score").eq("id", user_id).limit(1).execute().data
    if not before:
        return RedirectResponse("/admin/users?error=missing", status_code=303)

    update = {"role": role, "district_id": district if role == "officer" else None,
              "is_suspended": suspended == "1"}
    if reset_trust == "1":
        update["trust_score"] = 50
    db.table("profiles").update(update).eq("id", user_id).execute()
    _audit(db, user, "user.updated", "profile", user_id, {"before": before[0], "after": update}, request)
    return RedirectResponse("/admin/users?saved=1", status_code=303)


# ---------- Districts ----------

@router.get("/admin/districts", response_class=HTMLResponse)
def districts_page(request: Request, saved: str = "", error: str = "", user: CurrentUser = Depends(admin_only)):
    db = get_admin_client()
    states = db.table("states").select("id, name").order("name").execute().data
    return templates.TemplateResponse(request, "admin_districts.html", {
        "user": user, "states": states, "districts": _districts(db), "saved": saved, "error": error})


@router.post("/admin/districts")
def add_district(
    request: Request,
    state_id: int = Form(...),
    name: str = Form(..., max_length=80),
    latitude: str = Form(""),
    longitude: str = Form(""),
    user: CurrentUser = Depends(admin_only),
):
    db = get_admin_client()
    name = " ".join(name.split())
    if not name:
        return RedirectResponse("/admin/districts?error=name", status_code=303)
    exists = db.table("districts").select("id").eq("state_id", state_id).ilike("name", name).limit(1).execute().data
    if exists:
        return RedirectResponse("/admin/districts?error=duplicate", status_code=303)
    row = db.table("districts").insert({
        "state_id": state_id, "name": name,
        "latitude": _coord(latitude, *MY_LAT), "longitude": _coord(longitude, *MY_LNG),
    }).execute().data[0]
    _audit(db, user, "district.added", "district", row["id"], {"name": name, "state_id": state_id}, request)
    return RedirectResponse("/admin/districts?saved=1", status_code=303)


# ---------- Relief centres (admins: everything; officers: status and occupancy in their district) ----------

def _centre_access(user: CurrentUser, centre: dict) -> None:
    if user.role != "admin" and centre["district_id"] != user.district_id:
        raise Forbidden()


@router.get("/manage/relief-centres", response_class=HTMLResponse)
def centres_page(request: Request, saved: str = "", error: str = "", user: CurrentUser = Depends(staff_only)):
    db = get_admin_client()
    query = (db.table("relief_centres")
             .select("id, name, address, latitude, longitude, capacity, current_occupancy, status, "
                     "contact_phone, updated_at, district_id, districts(name, states(name))"))
    if user.role != "admin":
        query = query.eq("district_id", user.district_id)
    centres = query.order("name").execute().data
    return templates.TemplateResponse(request, "manage_centres.html", {
        "user": user, "centres": centres, "statuses": CENTRE_STATUSES,
        "districts": _districts(db) if user.role == "admin" else [], "saved": saved, "error": error})


@router.post("/manage/relief-centres")
def add_centre(
    request: Request,
    district_id: int = Form(...),
    name: str = Form(..., max_length=200),
    address: str = Form("", max_length=300),
    latitude: str = Form(...),
    longitude: str = Form(...),
    capacity: int = Form(..., ge=0, le=100000),
    contact_phone: str = Form("", max_length=30),
    user: CurrentUser = Depends(admin_only),
):
    db = get_admin_client()
    lat, lng = _coord(latitude, *MY_LAT), _coord(longitude, *MY_LNG)
    if not name.strip() or lat is None or lng is None:
        return RedirectResponse("/manage/relief-centres?error=fields", status_code=303)
    row = db.table("relief_centres").insert({
        "district_id": district_id, "name": name.strip(), "address": address.strip() or None,
        "latitude": lat, "longitude": lng, "capacity": capacity, "current_occupancy": 0,
        "status": "closed", "contact_phone": contact_phone.strip() or None,
    }).execute().data[0]
    _audit(db, user, "relief_centre.added", "relief_centre", row["id"], {"name": name.strip()}, request)
    return RedirectResponse("/manage/relief-centres?saved=added", status_code=303)


@router.post("/manage/relief-centres/{centre_id}")
def update_centre(
    request: Request,
    centre_id: int,
    status: str = Form(...),
    current_occupancy: int = Form(..., ge=0, le=100000),
    capacity: int | None = Form(None, ge=0, le=100000),
    user: CurrentUser = Depends(staff_only),
):
    db = get_admin_client()
    rows = db.table("relief_centres").select("id, district_id, capacity, status, current_occupancy").eq("id", centre_id).limit(1).execute().data
    if not rows:
        return RedirectResponse("/manage/relief-centres", status_code=303)
    centre = rows[0]
    _centre_access(user, centre)
    if status not in CENTRE_STATUSES:
        return RedirectResponse("/manage/relief-centres?error=status", status_code=303)

    new_capacity = capacity if (user.role == "admin" and capacity is not None) else centre["capacity"]
    if current_occupancy > new_capacity:
        return RedirectResponse("/manage/relief-centres?error=occupancy", status_code=303)
    # A centre at capacity is shown as full, so residents aren't sent somewhere with no space
    if status == "open" and new_capacity and current_occupancy >= new_capacity:
        status = "full"

    update = {"status": status, "current_occupancy": current_occupancy, "capacity": new_capacity,
              "updated_at": datetime.now(timezone.utc).isoformat()}
    db.table("relief_centres").update(update).eq("id", centre_id).execute()
    _audit(db, user, "relief_centre.updated", "relief_centre", centre_id,
           {"before": {k: centre[k] for k in ("status", "current_occupancy", "capacity")}, "after": update}, request)
    return RedirectResponse("/manage/relief-centres?saved=1", status_code=303)


# ---------- Audit log ----------

@router.get("/admin/audit", response_class=HTMLResponse)
def audit_page(request: Request, user: CurrentUser = Depends(admin_only)):
    db = get_admin_client()
    logs = (db.table("audit_logs").select("action, entity_type, entity_id, details, ip_address, created_at, actor_id")
            .order("created_at", desc=True).limit(150).execute().data)
    emails = {uid: info["email"] for uid, info in _auth_users(db).items()}
    for log in logs:
        log["actor_email"] = emails.get(log["actor_id"], "system")
    return templates.TemplateResponse(request, "admin_audit.html", {"user": user, "logs": logs})
