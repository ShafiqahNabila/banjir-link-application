"""Tests for sign-up checks. These don't call Supabase or the internet."""
import os

os.environ["CHECK_EMAIL_MX"] = "false"  # no DNS lookups in tests

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.security.email_check import check_email  # noqa: E402
from app.security.passwords import check_password  # noqa: E402

client = TestClient(app)


# ---------- Email checks ----------

def test_valid_email_passes():
    assert check_email("aminah@gmail.com") is None


def test_malformed_emails_rejected():
    for bad in ["", "no-at-sign", "a@b", "a@@b.com", "a@.com", "a@b..com", "x" * 300 + "@gmail.com"]:
        assert check_email(bad) is not None, bad


def test_disposable_email_rejected():
    assert "Temporary" in check_email("test@mailinator.com")
    assert "Temporary" in check_email("test@YOPMAIL.com")


def test_sql_injection_in_email_rejected():
    assert check_email("' OR 1=1 --@gmail.com") is not None


# ---------- Password checks ----------

def test_strong_password_passes():
    assert check_password("Banjir2026x") is None


def test_weak_passwords_rejected():
    assert check_password("short1") is not None          # too short
    assert check_password("allletters") is not None      # no numbers
    assert check_password("12345678") is not None        # no letters / common
    assert check_password("password123") is not None     # common


# ---------- Pages ----------

def test_signup_and_login_pages_load():
    assert client.get("/signup").status_code == 200
    assert client.get("/login").status_code == 200


def test_signup_rejects_disposable_email_without_calling_supabase():
    response = client.post("/signup", data={
        "full_name": "Test User",
        "email": "someone@mailinator.com",
        "password": "Banjir2026x",
        "confirm_password": "Banjir2026x",
    })
    assert response.status_code == 400
    assert "Temporary email" in response.text


def test_signup_rejects_mismatched_passwords():
    response = client.post("/signup", data={
        "full_name": "Test User",
        "email": "someone@gmail.com",
        "password": "Banjir2026x",
        "confirm_password": "Different2026x",
    })
    assert response.status_code == 400
    assert "do not match" in response.text


def test_protected_pages_redirect_to_login_when_logged_out():
    for path in ["/dashboard", "/resident", "/officer", "/admin"]:
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/login"), path


def test_report_pages_need_login_and_remember_destination():
    response = client.get("/report", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/report"


def test_login_page_explains_why_when_coming_from_report():
    response = client.get("/login?next=/report")
    assert "Log in to send a flood report" in response.text


def test_safe_next_blocks_redirects_to_other_sites():
    from app.auth import safe_next
    assert safe_next("/report") == "/report"
    for bad in ["https://evil.com", "//evil.com", "/\\evil.com", "javascript:alert(1)", "", None]:
        assert safe_next(bad) is None, bad
