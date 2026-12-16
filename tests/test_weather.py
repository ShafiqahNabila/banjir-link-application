"""Tests for the MET warnings feature (no real internet calls)."""
from fastapi.testclient import TestClient

from app import weather
from app.main import app

client = TestClient(app)


def test_severity_levels_from_titles():
    assert weather._severity("Amaran Hujan Berterusan (Tahap Bahaya)", "") == "danger"
    assert weather._severity("Amaran Hujan Berterusan (Tahap Buruk)", "") == "severe"
    assert weather._severity("Amaran Hujan Berterusan (Tahap Waspada)", "") == "alert"
    assert weather._severity("Amaran Ribut Petir", "") == "alert"
    assert weather._severity("Amaran Angin Kencang dan Laut Bergelora", "") == "advisory"


def test_level_found_in_warning_text_when_title_has_none():
    assert weather._severity("Amaran Hujan Berterusan", "Continuous Rain Warning",
                             "Tahap Buruk: Kelantan, Terengganu") == "severe"


def test_ordinary_words_do_not_raise_the_level():
    # "cuaca buruk" = bad weather, "berbahaya" = dangerous: not warning levels
    assert weather._severity("Amaran Hujan Berterusan", "",
                             "cuaca buruk dijangka, elakkan kawasan berbahaya") == "advisory"


def test_no_advisory_entries_are_ignored():
    assert weather._is_placeholder("Tiada Nasihat", "No Advisory")
    assert not weather._is_placeholder("Amaran Hujan Berterusan", "Continuous Rain Warning")


def test_rain_detection():
    assert weather._is_rain("Amaran Hujan Berterusan", "")
    assert not weather._is_rain("Amaran Angin Kencang dan Laut Bergelora", "")


def test_home_page_still_works_when_met_api_is_down(monkeypatch):
    def broken():
        raise ConnectionError("API down")

    monkeypatch.setattr(weather, "_fetch", broken)
    weather._cache.update(at=0.0, data=None, ok=False)

    response = client.get("/")
    assert response.status_code == 200
    assert "unavailable" in response.text


def test_reissued_warning_shows_once():
    from datetime import datetime
    def w(issued_hour, valid_day):
        return weather.Warning(
            title_en="Strong Winds and Rough Seas Warning", title_bm="", severity="advisory",
            severity_label="", rank=1, is_rain=False,
            issued=datetime(2026, 12, 14, issued_hour, tzinfo=weather.MYT), valid_from=None,
            valid_to=datetime(2026, 12, valid_day, tzinfo=weather.MYT), text_en="", instruction_en="")
    result = weather.keep_latest_issue([w(8, 14), w(14, 19)])
    assert len(result) == 1
    assert result[0].valid_to.day == 19
