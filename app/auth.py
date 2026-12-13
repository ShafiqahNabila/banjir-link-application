"""Sign-up, login, logout and role checks."""
import logging
from dataclasses import dataclass

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import config
from app.rate_limit import limiter
from app.security.email_check import check_email
from app.security.passwords import check_password
from app.supabase_client import get_admin_client, new_auth_client
from app.templating import templates

logger = logging.getLogger(__name__)
router = APIRouter()

ACCESS_COOKIE = "bl_access"
REFRESH_COOKIE = "bl_refresh"
ROLE_HOME = {"resident": "/resident", "officer": "/officer", "admin": "/admin"}


# ---------- Current user ----------

class NotAuthenticated(Exception):
    """Raised when a page needs login. main.py turns this into a redirect to /login."""


class Forbidden(Exception):
    """Raised when a logged-in user lacks the right role. main.py shows a 403 page."""


@dataclass
class CurrentUser:
    id: str
    email: str
    role: str
    full_name: str | None
    district_id: int | None
    trust_score: int


def get_current_user(request: Request) -> CurrentUser:
    token = request.cookies.get(ACCESS_COOKIE)
    if not token:
        raise NotAuthenticated()

    try:
        user = new_auth_client().auth.get_user(token).user
    except Exception:
        # Expired or fake token
        raise NotAuthenticated()
    if user is None:
        raise NotAuthenticated()

    result = (
        get_admin_client()
        .table("profiles")
        .select("role, full_name, district_id, trust_score, is_suspended")
        .eq("id", user.id)
        .limit(1)
        .execute()
    )
    if not result.data:
        raise NotAuthenticated()
    profile = result.data[0]
    if profile["is_suspended"]:
        raise Forbidden()

    return CurrentUser(
        id=user.id,
        email=user.email,
        role=profile["role"],
        full_name=profile["full_name"],
        district_id=profile["district_id"],
        trust_score=profile["trust_score"],
    )


def get_optional_user(request: Request) -> CurrentUser | None:
    """The logged-in user, or None. For pages anyone can see (like the home page)."""
    if not request.cookies.get(ACCESS_COOKIE):
        return None
    try:
        return get_current_user(request)
    except Exception:
        return None


def safe_next(target: str | None) -> str | None:
    """Only allow redirects to pages on our own site, e.g. '/report'.
    Blocks '//evil.com', 'https://evil.com' and similar tricks (open redirect)."""
    if not target or not target.startswith("/") or target.startswith("//"):
        return None
    if "\\" in target or ":" in target.split("?")[0] or any(c in target for c in "\r\n"):
        return None
    return target[:200]


def require_role(*roles: str):
    """Use as: user: CurrentUser = Depends(require_role("officer", "admin"))"""

    def checker(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if user.role not in roles:
            raise Forbidden()
        return user

    return checker


def _set_session_cookies(response, session) -> None:
    common = dict(httponly=True, secure=config.IS_PRODUCTION, samesite="lax", path="/")
    response.set_cookie(ACCESS_COOKIE, session.access_token, max_age=60 * 60, **common)
    response.set_cookie(REFRESH_COOKIE, session.refresh_token, max_age=60 * 60 * 24 * 7, **common)


# ---------- Sign up ----------

@router.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse(request, "signup.html", {})


@router.post("/signup", response_class=HTMLResponse)
@limiter.limit("5/minute;20/hour")
def signup_submit(
    request: Request,
    full_name: str = Form(..., max_length=100),
    email: str = Form(..., max_length=254),
    password: str = Form(..., max_length=72),
    confirm_password: str = Form(..., max_length=72),
):
    full_name = full_name.strip()
    email = email.strip().lower()

    error = None
    if not full_name:
        error = "Please enter your name."
    elif password != confirm_password:
        error = "Passwords do not match."
    else:
        error = check_email(email) or check_password(password)

    if error:
        return templates.TemplateResponse(
            request, "signup.html",
            {"error": error, "full_name": full_name, "email": email},
            status_code=400,
        )

    try:
        new_auth_client().auth.sign_up({
            "email": email,
            "password": password,
            "options": {
                "data": {"full_name": full_name},
                "email_redirect_to": f"{config.SITE_URL}/login?verified=1",
            },
        })
    except Exception as exc:
        logger.warning("Sign-up failed for a user: %s", exc)
        return templates.TemplateResponse(
            request, "signup.html",
            {"error": "Sign-up failed. Please try again in a few minutes.",
             "full_name": full_name, "email": email},
            status_code=400,
        )

    # Same message whether or not the email was already registered,
    # so attackers cannot use this page to find out who has an account.
    return templates.TemplateResponse(request, "check_email.html", {"email": email})


# ---------- Login / logout ----------

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, verified: int = 0, next: str | None = None):
    return templates.TemplateResponse(
        request, "login.html", {"verified": bool(verified), "next": safe_next(next)}
    )


@router.post("/login")
@limiter.limit("10/minute")
def login_submit(
    request: Request,
    email: str = Form(..., max_length=254),
    password: str = Form(..., max_length=72),
    next: str = Form("", max_length=200),
):
    next_page = safe_next(next)
    email = email.strip().lower()
    try:
        auth = new_auth_client().auth.sign_in_with_password({"email": email, "password": password})
    except Exception as exc:
        message = str(exc).lower()
        if "not confirmed" in message:
            error = "Please verify your email first. Check your inbox for the link."
        else:
            # Same message for wrong email or wrong password
            error = "Incorrect email or password."
        return templates.TemplateResponse(
            request, "login.html",
            {"error": error, "email": email, "next": next_page}, status_code=400,
        )

    response = RedirectResponse(next_page or "/dashboard", status_code=303)
    _set_session_cookies(response, auth.session)
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/")
    return response


# ---------- Dashboards (placeholders for now) ----------

@router.get("/dashboard")
def dashboard(user: CurrentUser = Depends(get_current_user)):
    return RedirectResponse(ROLE_HOME.get(user.role, "/login"), status_code=303)


@router.get("/resident", response_class=HTMLResponse)
def resident_home(request: Request, user: CurrentUser = Depends(require_role("resident"))):
    return templates.TemplateResponse(request, "resident.html", {"user": user})


@router.get("/officer", response_class=HTMLResponse)
def officer_home(request: Request, user: CurrentUser = Depends(require_role("officer", "admin"))):
    return templates.TemplateResponse(request, "officer.html", {"user": user})


@router.get("/admin", response_class=HTMLResponse)
def admin_home(request: Request, user: CurrentUser = Depends(require_role("admin"))):
    return templates.TemplateResponse(request, "admin.html", {"user": user})
