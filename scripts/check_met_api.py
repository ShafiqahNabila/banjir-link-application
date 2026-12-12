"""Quick manual check that the MET Malaysia warning API is reachable.
Run with: python scripts/check_met_api.py
"""
import httpx

url = "https://api.data.gov.my/weather/warning/"
resp = httpx.get(url, params={"limit": 10}, timeout=10, follow_redirects=True)
resp.raise_for_status()

for w in resp.json():
    print(w["warning_issue"]["title_en"])
    print("  Valid:", w["valid_from"], "to", w["valid_to"])
    print("  ", w["instruction_en"])
    print()