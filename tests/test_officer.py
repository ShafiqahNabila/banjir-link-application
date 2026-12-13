"""Tests for the officer dashboard helpers and access rules."""
import pytest
from fastapi.testclient import TestClient

from app.auth import CurrentUser, Forbidden
from app.incidents import distance_m, higher, nearest_incident, PRIORITY_ORDER
from app.main import app
from app.officer import _check_access

client = TestClient(app)


def test_distance_is_about_right():
    # Two points ~111 m apart (0.001 degrees of latitude)
    assert 100 < distance_m(3.0, 101.5, 3.001, 101.5) < 120


def test_nearby_report_joins_existing_incident():
    incidents = [{"id": "far", "latitude": 3.01, "longitude": 101.5},
                 {"id": "near", "latitude": 3.0005, "longitude": 101.5}]
    assert nearest_incident(3.0, 101.5, incidents)["id"] == "near"


def test_distant_report_starts_new_incident():
    incidents = [{"id": "far", "latitude": 3.05, "longitude": 101.5}]
    assert nearest_incident(3.0, 101.5, incidents) is None


def test_more_serious_priority_wins():
    assert higher("medium", "critical", PRIORITY_ORDER) == "critical"
    assert higher("high", "low", PRIORITY_ORDER) == "high"


def _user(role, district):
    return CurrentUser(id="u1", email="a@b.com", role=role, full_name="A",
                       district_id=district, trust_score=50)


def test_officer_cannot_open_other_districts_incident():
    with pytest.raises(Forbidden):
        _check_access(_user("officer", 1), {"district_id": 2})
    _check_access(_user("officer", 1), {"district_id": 1})   # own district is fine
    _check_access(_user("admin", None), {"district_id": 2})  # admins see all


def test_officer_pages_need_login():
    for path in ["/officer", "/officer/incidents/abc"]:
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303
        assert response.headers["location"].startswith("/login")
