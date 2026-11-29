"""Ein- und Ausgabeformate der API."""

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from tutor.domain import CefrLevel, DrillDirection, ErrorCategory, Verdict
from tutor.scenarios import FREE_SCENARIO_ID

MAX_USER_TEXT_LENGTH = 1000
MAX_DRILL_ANSWER_LENGTH = 300  # ein Satz, großzügig bemessen; schützt vor teuren Riesen-Eingaben


class ScenarioOut(BaseModel):
    id: str
    title: str
    description: str


class StartSessionRequest(BaseModel):
    scenario: str = FREE_SCENARIO_ID
    cefr_level: CefrLevel | None = None


class StartSessionResponse(BaseModel):
    session_id: uuid.UUID
    scenario: ScenarioOut
    cefr_level: CefrLevel
    opening: str
    opening_message_id: uuid.UUID
    max_turns: int  # maximale Zahl eigener Beiträge (FR-4), für die Fortschrittsanzeige


class TurnRequest(BaseModel):
    text: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_USER_TEXT_LENGTH)
    ]


class CorrectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    original: str
    corrected: str
    category: ErrorCategory
    explanation: str


class TurnResponse(BaseModel):
    reply: str
    reply_message_id: uuid.UUID
    corrections: list[CorrectionOut]


class KeywordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    spanish: str
    german: str


class TranslationResponse(BaseModel):
    translation: str
    keywords: list[KeywordOut]
    cached: bool  # True, wenn die Übersetzung aus der Datenbank kam (kein Modellaufruf)


class CategoryCountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    category: ErrorCategory
    count: int


class SummaryResponse(BaseModel):
    turns: int
    corrections: list[CorrectionOut]
    by_category: list[CategoryCountOut]


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    cefr_level: CefrLevel
    explanation_language: str


class ProfileUpdate(BaseModel):
    cefr_level: CefrLevel


# --- Satztrainer -------------------------------------------------------------------------------


class StartDrillRequest(BaseModel):
    direction: DrillDirection = DrillDirection.DE_ES
    size: int | None = Field(default=None, ge=1, le=12)
    cefr_level: CefrLevel | None = None


class DrillItemOut(BaseModel):
    """Eine Aufgabe aus Sicht des Geräts. Die Lösung fehlt, solange die Aufgabe offen ist."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    position: int
    prompt: str
    focus: ErrorCategory
    is_review: bool = Field(description="Wiederholung eines früher geübten Satzes oder Themas")
    hint_level: int
    hints: list[str]
    attempts: int
    verdict: Verdict | None
    completed: bool
    solution: str | None


class DrillRoundResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    round_id: uuid.UUID
    direction: DrillDirection
    cefr_level: CefrLevel
    max_attempts: int
    ended: bool
    items: list[DrillItemOut]


class DrillAnswerRequest(BaseModel):
    answer: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_DRILL_ANSWER_LENGTH),
    ]


class DrillAttemptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    verdict: Verdict
    graded_by: str  # "rule": ohne Modell geprüft, "model": vom Modell bewertet
    corrections: list[CorrectionOut]
    completed: bool
    attempts_left: int
    solution: str | None


class DrillHintResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    level: int  # 1 = Hinweis, 2 = Satzanfang, 3 = Lösung
    hint: str
    completed: bool
    solution: str | None


class DrillItemResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    position: int
    prompt: str
    solution: str
    verdict: Verdict | None
    hint_level: int
    points: float


class DrillSummaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    items: list[DrillItemResultOut]
    score: float
    max_score: int
    by_category: list[CategoryCountOut]
