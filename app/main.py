"""BanjirLink - main FastAPI application."""
import os
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app import config
from app.auth import Forbidden, NotAuthenticated, get_optional_user, router as auth_router
from app.rate_limit import limiter
from app.admin import router as admin_router
from app.alerts import get_published_alerts, router as alerts_router
from app.officer import router as officer_router
from app.relief import router as relief_router
from app.reports import router as reports_router
from app.sos import router as sos_router
from app.templating import templates
from app.weather import get_active_warnings, overall_level

app = FastAPI(
    title="BanjirLink",
    description="Flood report and response coordination for Malaysia",
    version="0.2.0",
    docs_url=None if config.IS_PRODUCTION else "/docs",
    redoc_url=None,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.mount(
    "/static",
    StaticFiles(directory=os.path.join(os.path.dirname(__file__), "static")),
    name="static",
)
app.include_router(auth_router)
app.include_router(reports_router)
app.include_router(alerts_router)
app.include_router(admin_router)
app.include_router(officer_router)
app.include_router(sos_router)
app.include_router(relief_router)


@app.exception_handler(NotAuthenticated)
def handle_not_authenticated(request: Request, exc: NotAuthenticated):
    # Remember where they were going, so we can send them back after login
    if request.method == "GET" and request.url.path not in ("/", "/dashboard"):
        return RedirectResponse(f"/login?next={quote(request.url.path)}", status_code=303)
    return RedirectResponse("/login", status_code=303)


@app.exception_handler(Forbidden)
def handle_forbidden(request: Request, exc: Forbidden):
    return templates.TemplateResponse(request, "forbidden.html", {"user": get_optional_user(request)}, status_code=403)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
def home(request: Request):
    warnings, available, updated = get_active_warnings()
    return templates.TemplateResponse(request, "index.html", {
        "user": get_optional_user(request),
        "official_alerts": get_published_alerts(),
        "warnings": warnings,
        "warnings_available": available,
        "warnings_updated": updated,
        "level": overall_level(warnings) if available else "unknown",
    })


@app.get("/health")
def health():
    """Used by Render and by our tests to check the app is running."""
    return {"status": "ok", "env": config.APP_ENV}
