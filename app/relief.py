"""Public pages: nearest relief centres and emergency contacts. No login needed,
because people may need these before they have an account."""
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.auth import get_optional_user
from app.incidents import distance_m
from app.supabase_client import get_admin_client
from app.templating import templates

router = APIRouter()

MY_LAT = (0.8, 7.5)
MY_LNG = (99.5, 119.5)


def _coord(value: str | None, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


def nearest_centres(centres: list[dict], lat: float, lng: float, limit: int = 5) -> list[dict]:
    """Open centres first, then full ones, each sorted by distance. Closed ones are left out."""
    usable = [dict(c, distance_km=distance_m(lat, lng, c["latitude"], c["longitude"]) / 1000)
              for c in centres if c["status"] in ("open", "full")]
    usable.sort(key=lambda c: (c["status"] != "open", c["distance_km"]))
    return usable[:limit]


def load_centres() -> list[dict]:
    return (get_admin_client().table("relief_centres")
            .select("id, name, address, latitude, longitude, capacity, current_occupancy, "
                    "status, contact_phone, updated_at, districts(name, states(name))")
            .execute().data)


@router.get("/relief-centres", response_class=HTMLResponse)
def relief_centres(request: Request, lat: str | None = None, lng: str | None = None):
    centres = load_centres()
    la, ln = _coord(lat, *MY_LAT), _coord(lng, *MY_LNG)
    nearest = nearest_centres(centres, la, ln) if la is not None and ln is not None else None
    open_centres = sorted((c for c in centres if c["status"] in ("open", "full")),
                          key=lambda c: ((c.get("districts") or {}).get("states", {}).get("name", ""),
                                         (c.get("districts") or {}).get("name", ""), c["name"]))
    return templates.TemplateResponse(request, "relief_centres.html", {
        "user": get_optional_user(request), "nearest": nearest,
        "all_centres": open_centres, "located": nearest is not None,
    })


@router.get("/contacts", response_class=HTMLResponse)
def contacts(request: Request):
    rows = (get_admin_client().table("emergency_contacts")
            .select("name, phone, category, sort_order, states(name)")
            .order("sort_order").execute().data)
    national = [r for r in rows if not r.get("states")]
    by_state: dict[str, list] = {}
    for r in rows:
        if r.get("states"):
            by_state.setdefault(r["states"]["name"], []).append(r)
    return templates.TemplateResponse(request, "contacts.html", {
        "user": get_optional_user(request), "national": national, "by_state": by_state,
    })
