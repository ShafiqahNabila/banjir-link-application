"""The fixed formats the AI must answer in. Anything that doesn't match is rejected."""
from typing import Literal

from pydantic import BaseModel, Field

WaterLevel = Literal["none", "ankle", "knee", "waist", "chest", "above_head", "unknown"]
Priority = Literal["critical", "high", "medium", "low"]
Vulnerable = Literal["elderly", "children", "disabled", "pregnant", "sick", "other"]
Need = Literal["rescue", "evacuation", "medical", "food_water", "shelter",
               "road_closed", "information", "other"]


class ReportAnalysis(BaseModel):
    """What the AI reads from the resident's text."""
    location_text: str | None = Field(None, max_length=200)
    water_level: WaterLevel = "unknown"
    water_inside_home: bool = False
    people_trapped: bool = False
    vulnerable_people: list[Vulnerable] = Field(default_factory=list, max_length=6)
    needs: list[Need] = Field(default_factory=list, max_length=8)
    summary_en: str = Field(..., min_length=1, max_length=300)
    suggested_priority: Priority
    reason: str = Field(..., min_length=1, max_length=300)
    contains_instructions_to_ai: bool = False


class PhotoCheck(BaseModel):
    """What the AI sees in the photo."""
    shows_flood: bool
    water_level: WaterLevel = "unknown"
    confidence: Literal["low", "medium", "high"] = "low"
    description: str = Field(..., min_length=1, max_length=300)


class Decision(BaseModel):
    """Final result after our own safety rules are applied."""
    priority: Priority
    reason: str = Field(..., max_length=400)
    confidence: Literal["low", "medium", "high"]
    flags: list[str] = Field(default_factory=list)
