from fastapi.testclient import TestClient

from app import weather
from app.main import app

client = TestClient(app)


def test_health_returns_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_home_page_loads(monkeypatch):
    monkeypatch.setattr(weather, "_fetch", lambda: [])
    weather._cache.update(at=0.0, data=None, ok=False)
    response = client.get("/")
    assert response.status_code == 200
    assert "BanjirLink" in response.text
