"""Group older reports (sent before incidents existed) into incidents.
Run from the project folder:  python -m scripts.backfill_incidents
"""
from app.incidents import attach_report
from app.supabase_client import get_admin_client

db = get_admin_client()
rows = (db.table("reports")
        .select("id, description, district_id, latitude, longitude, is_sos, ai_status, "
                "ai_priority, ai_reason, ai_extracted")
        .is_("incident_id", "null").neq("ai_status", "pending")
        .order("created_at").execute().data)
print(f"Grouping {len(rows)} report(s)...")
for r in rows:
    extracted = r.get("ai_extracted") or {}
    attach_report(
        db, r,
        r.get("ai_priority") or "medium",
        r.get("ai_reason") or "Waiting for an officer to review.",
        extracted.get("confidence", "low"),
        (extracted.get("analysis") or {}).get("summary_en"),
    )
    print("  done:", r["id"])
