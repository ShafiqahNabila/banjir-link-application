"""Tests for admin and relief-centre management access rules."""
import pytest
from fastapi.testclient import TestClient

from app.admin import _centre_access
from app.auth import CurrentUser, Forbidden
from app.main import app

client = TestClient(app)


def _user(role, district=None):
    return CurrentUser(id="u1", email="a@b.com", role=role, full_name="A",
                       district_id=district, trust_score=50)


def test_admin_pages_need_login():
    for path in ["/admin", "/admin/users", "/admin/districts", "/admin/audit", "/manage/relief-centres"]:
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/login"), path


def test_admin_actions_need_login():
    for path, data in [("/admin/users/abc", {"role": "admin"}),
                       ("/admin/districts", {"state_id": 1, "name": "X"}),
                       ("/manage/relief-centres/1", {"status": "open", "current_occupancy": 0})]:
        response = client.post(path, data=data, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/login"), path


def test_officer_can_only_manage_centres_in_own_district():
    with pytest.raises(Forbidden):
        _centre_access(_user("officer", 1), {"district_id": 2})
    _centre_access(_user("officer", 1), {"district_id": 1})
    _centre_access(_user("admin"), {"district_id": 2})
