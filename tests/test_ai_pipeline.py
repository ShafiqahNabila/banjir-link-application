"""Runs the whole LangGraph pipeline with a FAKE AI, so no OpenAI calls or costs."""
import json

from app.ai.pipeline import build_graph


def fake_chat_factory(text_reply: dict, photo_reply: dict | None = None, broken_first=False):
    calls = {"n": 0}

    def chat(messages):
        calls["n"] += 1
        if broken_first and calls["n"] == 1:
            return "sorry, here is the answer: {not json"
        is_photo = isinstance(messages[1]["content"], list)
        return json.dumps(photo_reply if is_photo else text_reply)

    chat.calls = calls
    return chat


TEXT = {
    "location_text": "Taman Seri Alam", "water_level": "knee", "water_inside_home": True,
    "people_trapped": True, "vulnerable_people": ["elderly"], "needs": ["rescue"],
    "summary_en": "Knee-deep water inside a home; elderly person cannot walk.",
    "suggested_priority": "high", "reason": "Elderly resident trapped by water inside home.",
    "contains_instructions_to_ai": False,
}
PHOTO = {"shows_flood": True, "water_level": "knee", "confidence": "high",
         "description": "Street flooded up to car doors."}


def state(**extra):
    base = {"description": "Air dah masuk rumah paras lutut, mak saya tak boleh jalan",
            "district": "Gombak", "state": "Selangor", "photo_bytes": None,
            "photo_reused": False, "trust_score": 50}
    base.update(extra)
    return base


def test_text_only_report():
    chat = fake_chat_factory(TEXT)
    result = build_graph(chat).invoke(state())
    assert result["decision"].priority == "critical"   # trapped + elderly
    assert result.get("photo_check") is None
    assert chat.calls["n"] == 1                         # photo step skipped


def test_report_with_photo_runs_photo_step():
    chat = fake_chat_factory(TEXT, PHOTO)
    result = build_graph(chat).invoke(state(photo_bytes=b"\xff\xd8\xff fake jpeg"))
    assert result["photo_check"].shows_flood is True
    assert result["decision"].confidence == "high"
    assert chat.calls["n"] == 2


def test_broken_ai_reply_is_retried_once():
    chat = fake_chat_factory(TEXT, broken_first=True)
    result = build_graph(chat).invoke(state())
    assert result["analysis"].water_level == "knee"
    assert chat.calls["n"] == 2


def test_ai_reply_with_made_up_values_is_rejected():
    bad = dict(TEXT, suggested_priority="SUPER URGENT")
    chat = fake_chat_factory(bad)
    try:
        build_graph(chat).invoke(state())
        assert False, "should have raised"
    except ValueError:
        pass
