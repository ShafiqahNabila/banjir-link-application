"""Tests for SOS and relief centre helpers (no Supabase needed)."""
from fastapi.testclient import TestClient

from app.main import app
from app.relief import _coord, nearest_centres

client = TestClient(app)

CENTRES = [
    {"name": "Far open", "latitude": 3.30, "longitude": 101.60, "status": "open"},
    {"name": "Near full", "latitude": 3.001, "longitude": 101.50, "status": "full"},
    {"name": "Near open", "latitude": 3.002, "longitude": 101.50, "status": "open"},
    {"name": "Closed", "latitude": 3.0, "longitude": 101.50, "status": "closed"},
]


def test_open_centres_come_before_full_ones_then_by_distance():
    names = [c["name"] for c in nearest_centres(CENTRES, 3.0, 101.5)]
    assert names == ["Near open", "Far open", "Near full"]


def test_closed_centres_are_hidden():
    assert all(c["status"] != "closed" for c in nearest_centres(CENTRES, 3.0, 101.5))


def test_distance_is_added_in_km():
    nearest = nearest_centres(CENTRES, 3.0, 101.5)[0]
    assert 0.1 < nearest["distance_km"] < 0.5


def test_coordinates_outside_malaysia_are_ignored():
    assert _coord("51.5", 0.8, 7.5) is None      # London latitude
    assert _coord("abc", 0.8, 7.5) is None
    assert _coord("3.1", 0.8, 7.5) == 3.1


def test_sos_needs_login():
    response = client.get("/sos", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login?next=/sos"
    response = client.post("/sos", data={"district_id": 1}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login")
