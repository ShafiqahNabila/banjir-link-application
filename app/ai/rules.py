"""Our own safety rules, applied AFTER the AI.

The AI only suggests. These rules make the final call on what the AI is allowed
to say, so a trick message can't push a report to the top of the queue.
"""
import re

from app.ai.schemas import Decision, PhotoCheck, ReportAnalysis

PRIORITY_ORDER = ["low", "medium", "high", "critical"]
DEEP_WATER = {"waist", "chest", "above_head"}

# Common prompt-injection phrases (English and Malay)
INJECTION_PATTERNS = re.compile(
    r"ignore (all |any |the |your )?(previous |prior |above )?(instructions|rules|prompt)"
    r"|disregard (the |your )?(instructions|rules)"
    r"|you are (now )?(an? )?(ai|assistant|chatgpt|gpt|system)"
    r"|system prompt|developer mode|jailbreak"
    r"|(mark|set|make|change) (this|it|the priority|priority)( as| to)? (critical|high|urgent)"
    r"|abaikan (semua )?arahan|tukar (keutamaan|priority)",
    re.IGNORECASE,
)


def looks_like_injection(text: str) -> bool:
    return bool(INJECTION_PATTERNS.search(text or ""))


def _cap(priority: str, highest: str) -> str:
    return priority if PRIORITY_ORDER.index(priority) <= PRIORITY_ORDER.index(highest) else highest


def _at_least(priority: str, lowest: str) -> str:
    return priority if PRIORITY_ORDER.index(priority) >= PRIORITY_ORDER.index(lowest) else lowest


def decide(
    analysis: ReportAnalysis,
    photo: PhotoCheck | None,
    *,
    description: str,
    photo_reused: bool,
    trust_score: int,
    location_mismatch: bool = False,
    location_found: str | None = None,
) -> Decision:
    priority = analysis.suggested_priority
    notes: list[str] = []
    flags: list[str] = []

    injection = analysis.contains_instructions_to_ai or looks_like_injection(description)
    evidence_of_danger = (
        analysis.people_trapped
        or "rescue" in analysis.needs
        or "medical" in analysis.needs
        or (analysis.water_level in DEEP_WATER and (analysis.water_inside_home or analysis.vulnerable_people))
    )

    # 1. "Critical" must be backed by facts in the report
    if priority == "critical" and not evidence_of_danger:
        priority = "high"
        notes.append("Lowered from critical: no clear sign of life at risk.")

    # 2. Facts that should never be ranked too low
    if analysis.people_trapped and analysis.vulnerable_people:
        priority = _at_least(priority, "critical")
    elif evidence_of_danger:
        priority = _at_least(priority, "high")

    # 3. Possible manipulation: flag it and cap at medium until an officer checks
    if injection:
        flags.append("possible_manipulation")
        if PRIORITY_ORDER.index(priority) > PRIORITY_ORDER.index("medium"):
            notes.append("Capped at medium: the report contains instructions aimed at the AI.")
        priority = _cap(priority, "medium")

    # 4. Confidence: how much should the officer trust this report?
    confidence = "medium"
    if photo is not None:
        if photo.shows_flood and photo.confidence in ("medium", "high"):
            confidence = "high"
        elif not photo.shows_flood:
            confidence = "low"
            flags.append("photo_not_flood")
            notes.append("Photo does not appear to show flooding.")
    if photo_reused:
        confidence = "low"
        flags.append("photo_reused")
        notes.append("Photo matches one sent in an earlier report.")
    if location_mismatch:
        confidence = "low"
        flags.append("location_mismatch")
        where = f" (GPS shows {location_found})" if location_found else ""
        notes.append(f"GPS location is not in the selected district{where}.")
    if trust_score < 30:
        confidence = "low"
        flags.append("low_trust_account")
    if injection:
        confidence = "low"

    reason = analysis.reason
    if notes:
        reason = f"{reason} {' '.join(notes)}"
    return Decision(priority=priority, reason=reason[:400], confidence=confidence, flags=flags)
