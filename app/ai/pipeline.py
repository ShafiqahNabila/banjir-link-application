"""The AI pipeline for flood reports, built with LangGraph.

    START -> analyse_text -> (photo?) -> check_photo -> decide -> END
                         \\-> (no photo) --------------> decide

After the graph runs, process_report() saves the result to the database.
"""
import base64
import logging
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app.ai import prompts, rules
from app.ai.llm import ask_for, openai_chat
from app.ai.schemas import Decision, PhotoCheck, ReportAnalysis

logger = logging.getLogger(__name__)
PHOTO_BUCKET = "report-photos"


class ReportState(TypedDict, total=False):
    # inputs
    description: str
    district: str
    state: str
    photo_bytes: bytes | None
    photo_reused: bool
    trust_score: int
    # outputs
    analysis: ReportAnalysis
    photo_check: PhotoCheck | None
    decision: Decision


def build_graph(chat=openai_chat):
    """`chat` is the function that talks to the AI. Tests pass in a fake one."""

    def analyse_text(state: ReportState) -> dict[str, Any]:
        messages = [
            {"role": "system", "content": prompts.ANALYSE_SYSTEM},
            {"role": "user", "content": prompts.report_message(
                state["description"], state["district"], state["state"])},
        ]
        return {"analysis": ask_for(ReportAnalysis, messages, chat)}

    def check_photo(state: ReportState) -> dict[str, Any]:
        image_b64 = base64.b64encode(state["photo_bytes"]).decode()
        messages = [
            {"role": "system", "content": prompts.PHOTO_SYSTEM},
            {"role": "user", "content": [
                {"type": "text", "text": "Check this photo."},
                {"type": "image_url", "image_url": {
                    "url": f"data:image/jpeg;base64,{image_b64}", "detail": "low"}},
            ]},
        ]
        return {"photo_check": ask_for(PhotoCheck, messages, chat)}

    def decide(state: ReportState) -> dict[str, Any]:
        decision = rules.decide(
            state["analysis"], state.get("photo_check"),
            description=state["description"],
            photo_reused=state.get("photo_reused", False),
            trust_score=state.get("trust_score", 50),
        )
        return {"decision": decision}

    def has_photo(state: ReportState) -> str:
        return "check_photo" if state.get("photo_bytes") else "decide"

    graph = StateGraph(ReportState)
    graph.add_node("analyse_text", analyse_text)
    graph.add_node("check_photo", check_photo)
    graph.add_node("decide", decide)
    graph.add_edge(START, "analyse_text")
    graph.add_conditional_edges("analyse_text", has_photo, ["check_photo", "decide"])
    graph.add_edge("check_photo", "decide")
    graph.add_edge("decide", END)
    return graph.compile()


_graph = None


def _get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph


def process_report(report_id: str) -> None:
    """Run the AI on one saved report and store the result. Safe to call in the background."""
    from app import config
    from app.supabase_client import get_admin_client

    if not config.OPENAI_API_KEY:
        logger.info("AI skipped for %s: no OPENAI_API_KEY", report_id)
        return

    db = get_admin_client()
    try:
        rows = (db.table("reports")
                .select("id, description, photo_path, photo_reused, user_id, "
                        "districts(name, states(name)), profiles(trust_score)")
                .eq("id", report_id).limit(1).execute().data)
        if not rows:
            return
        report = rows[0]

        photo_bytes = None
        if report.get("photo_path"):
            photo_bytes = db.storage.from_(PHOTO_BUCKET).download(report["photo_path"])

        district = report.get("districts") or {}
        result = _get_graph().invoke({
            "description": report["description"],
            "district": district.get("name", "Unknown"),
            "state": (district.get("states") or {}).get("name", "Unknown"),
            "photo_bytes": photo_bytes,
            "photo_reused": report.get("photo_reused", False),
            "trust_score": (report.get("profiles") or {}).get("trust_score", 50),
        })

        analysis: ReportAnalysis = result["analysis"]
        photo: PhotoCheck | None = result.get("photo_check")
        decision: Decision = result["decision"]

        db.table("reports").update({
            "ai_status": "done",
            "ai_extracted": {
                "analysis": analysis.model_dump(),
                "photo": photo.model_dump() if photo else None,
                "confidence": decision.confidence,
                "flags": decision.flags,
                "model": config.OPENAI_MODEL,
            },
            "ai_priority": decision.priority,
            "ai_reason": decision.reason,
            "ai_photo_shows_flood": photo.shows_flood if photo else None,
        }).eq("id", report_id).execute()

    except Exception as exc:
        logger.error("AI processing failed for %s: %s", report_id, exc)
        db.table("reports").update({
            "ai_status": "failed",
            "ai_reason": "Automatic review failed. An officer will review this report manually.",
        }).eq("id", report_id).execute()
