"""Resident flood reports: form, submission and 'my reports' list."""
import logging
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse

from app.ai.pipeline import process_report
from app.auth import CurrentUser, require_role
from app.rate_limit import limiter
from app.security.uploads import MAX_BYTES, PhotoError, clean_photo, hamming_distance
from app.supabase_client import get_admin_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter()

PHOTO_BUCKET = "report-photos"
MAX_REPORTS_PER_WINDOW = 5
REPORT_WINDOW = timedelta(minutes=10)
MIN_TRUST_TO_REPORT = 10
REUSE_LOOKBACK = timedelta(days=30)   # compare new photos with the last 30 days of reports
REUSE_MAX_DISTANCE = 5                # 0-5 differing bits = almost certainly the same photo

# Rough box around Malaysia (Peninsular + Sabah/Sarawak)
MY_LAT = (0.8, 7.5)
MY_LNG = (99.5, 119.5)


# ---------- Helpers ----------

def _load_areas():
    """States that have at least one district, plus all districts."""
    db = get_admin_client()
    states = db.table("states").select("id, name").order("name").execute().data
    districts = db.table("districts").select("id, name, state_id").order("name").execute().data
    used_state_ids = {d["state_id"] for d in districts}
    states = [s for s in states if s["id"] in used_state_ids]
    return states, districts


def _render_form(request, user, error=None, form=None, status_code=200):
    states, districts = _load_areas()
    return templates.TemplateResponse(
        request, "report_form.html",
        {"user": user, "states": states, "districts": districts,
         "error": error, "form": form or {}},
        status_code=status_code,
    )


def _parse_coordinate(value: str | None, low: float, high: float) -> float | None:
    if value is None or value.strip() == "":
        return None
    try:
        number = float(value)
    except ValueError:
        raise ValueError("Location is invalid.")
    if not (low <= number <= high):
        raise ValueError("Location must be inside Malaysia.")
    return round(number, 6)


def _audit(actor_id: str, action: str, entity_type: str, entity_id: str, details: dict, request: Request):
    try:
        get_admin_client().table("audit_logs").insert({
            "actor_id": actor_id, "action": action, "entity_type": entity_type,
            "entity_id": entity_id, "details": details,
            "ip_address": request.client.host if request.client else None,
        }).execute()
    except Exception as exc:  # never block the user because logging failed
        logger.warning("Audit log failed: %s", exc)


def _photo_seen_before(photo_hash: str) -> bool:
    """True if a near-identical photo (same picture, even resized or re-saved)
    was sent in the last 30 days."""
    since = (datetime.now(timezone.utc) - REUSE_LOOKBACK).isoformat()
    rows = (get_admin_client().table("reports").select("photo_hash")
            .not_.is_("photo_hash", "null").gte("created_at", since)
            .limit(5000).execute().data)
    return any(hamming_distance(photo_hash, row["photo_hash"]) <= REUSE_MAX_DISTANCE for row in rows)


# ---------- Routes ----------

@router.get("/report", response_class=HTMLResponse)
def report_form(request: Request, user: CurrentUser = Depends(require_role("resident"))):
    return _render_form(request, user)


@router.post("/report", response_class=HTMLResponse)
@limiter.limit("10/minute")
async def submit_report(
    request: Request,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(require_role("resident")),
    district_id: int = Form(...),
    description: str = Form(..., max_length=2000),
    latitude: str | None = Form(None),
    longitude: str | None = Form(None),
    photo: UploadFile | None = File(None),
):
    db = get_admin_client()
    form = {"district_id": district_id, "description": description,
            "latitude": latitude or "", "longitude": longitude or ""}

    def fail(message: str):
        return _render_form(request, user, error=message, form=form, status_code=400)

    # 1. Trust check
    if user.trust_score < MIN_TRUST_TO_REPORT:
        return fail("Your account can't send reports right now. Please contact your local council.")

    # 2. Per-user rate limit (stops one account flooding the system)
    since = (datetime.now(timezone.utc) - REPORT_WINDOW).isoformat()
    recent = (db.table("reports").select("id", count="exact")
              .eq("user_id", user.id).gte("created_at", since).execute())
    if (recent.count or 0) >= MAX_REPORTS_PER_WINDOW:
        return fail("You've sent several reports in the last 10 minutes. Please wait before sending another.")

    # 3. Text and area checks
    description = description.strip()
    if not description:
        return fail("Please describe what is happening.")
    district = db.table("districts").select("id").eq("id", district_id).limit(1).execute().data
    if not district:
        return fail("Please choose a valid district.")

    try:
        lat = _parse_coordinate(latitude, *MY_LAT)
        lng = _parse_coordinate(longitude, *MY_LNG)
    except ValueError as exc:
        return fail(str(exc))
    if (lat is None) != (lng is None):
        lat = lng = None  # need both or neither

    # 4. Photo checks (optional photo)
    photo_path = photo_hash = None
    photo_reused = False
    if photo is not None and photo.filename:
        raw = await photo.read(MAX_BYTES + 1)
        try:
            clean = clean_photo(raw)
        except PhotoError as exc:
            return fail(str(exc))

        photo_hash = clean.photo_hash
        photo_reused = _photo_seen_before(photo_hash)

        photo_path = f"{user.id}/{uuid.uuid4()}.jpg"
        try:
            db.storage.from_(PHOTO_BUCKET).upload(
                photo_path, clean.data, {"content-type": "image/jpeg"}
            )
        except Exception as exc:
            logger.error("Photo upload failed: %s", exc)
            return fail("We couldn't save your photo. Please try again.")

    # 5. Save the report
    report = db.table("reports").insert({
        "user_id": user.id,
        "district_id": district_id,
        "description": description,
        "latitude": lat,
        "longitude": lng,
        "photo_path": photo_path,
        "photo_hash": photo_hash,
        "photo_reused": photo_reused,
    }).execute().data[0]

    _audit(user.id, "report.created", "report", report["id"],
           {"district_id": district_id, "has_photo": bool(photo_path),
            "photo_reused": photo_reused}, request)

    # Run the AI after the response is sent, so the resident doesn't wait
    background_tasks.add_task(process_report, report["id"])

    return RedirectResponse("/my-reports?sent=1", status_code=303)


@router.get("/my-reports", response_class=HTMLResponse)
def my_reports(request: Request, sent: int = 0,
               user: CurrentUser = Depends(require_role("resident"))):
    reports = (get_admin_client().table("reports")
               .select("id, description, created_at, ai_status, ai_priority, photo_path, districts(name)")
               .eq("user_id", user.id).order("created_at", desc=True).limit(50)
               .execute().data)
    return templates.TemplateResponse(
        request, "my_reports.html", {"user": user, "reports": reports, "sent": bool(sent)}
    )
