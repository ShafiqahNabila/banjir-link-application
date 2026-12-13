"""Re-run the AI on reports that are still 'pending' or 'failed'.

Use this if the server restarted before the AI finished, or after fixing an API problem.
Run from the project folder:  python -m scripts.process_pending
"""
from app.ai.pipeline import process_report
from app.supabase_client import get_admin_client

rows = (get_admin_client().table("reports").select("id")
        .in_("ai_status", ["pending", "failed"]).order("created_at").limit(100)
        .execute().data)
print(f"Processing {len(rows)} report(s)...")
for row in rows:
    process_report(row["id"])
    print("  done:", row["id"])
