"""Tests for the GPS-vs-district check (no internet needed)."""
from app.ai.rules import decide
from app.ai.schemas import ReportAnalysis
from app.geo import check_location, compare_address


def test_matching_district():
    address = {"county": "Gombak", "state": "Selangor", "country_code": "my"}
    assert compare_address(address, "Gombak", "Selangor").status == "match"


def test_daerah_prefix_still_matches():
    address = {"county": "Daerah Petaling", "state": "Selangor", "country_code": "my"}
    assert compare_address(address, "Petaling", "Selangor").status == "match"


def test_wrong_district_same_state():
    address = {"county": "Hulu Langat", "state": "Selangor", "country_code": "my"}
    result = compare_address(address, "Gombak", "Selangor")
    assert result.status == "mismatch"
    assert result.found == "Hulu Langat, Selangor"


def test_wrong_state():
    address = {"county": "Kota Bharu", "state": "Kelantan", "country_code": "my"}
    assert compare_address(address, "Klang", "Selangor").status == "mismatch"


def test_outside_malaysia():
    address = {"city": "Singapore", "country_code": "sg"}
    assert compare_address(address, "Johor Bahru", "Johor").status == "mismatch"


def test_no_gps_is_unknown():
    assert check_location(None, None, "Gombak", "Selangor").status == "unknown"


def test_mismatch_lowers_confidence_and_flags():
    a = ReportAnalysis(summary_en="Flood.", suggested_priority="high", reason="Water inside home.")
    d = decide(a, None, description="Banjir", photo_reused=False, trust_score=50,
               location_mismatch=True, location_found="Hulu Langat, Selangor")
    assert "location_mismatch" in d.flags
    assert d.confidence == "low"
    assert "Hulu Langat" in d.reason
