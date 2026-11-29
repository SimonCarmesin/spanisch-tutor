"""Endpunkte des Satztrainers (FR-23, FR-25)."""

import uuid

from fastapi import APIRouter, status

from tutor.api.deps import DrillServiceDep, UserIdDep
from tutor.api.v1.schemas import (
    DrillAnswerRequest,
    DrillAttemptResponse,
    DrillHintResponse,
    DrillRoundResponse,
    DrillSummaryResponse,
    StartDrillRequest,
)

router = APIRouter(prefix="/drills", tags=["drills"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def start_round(
    body: StartDrillRequest, service: DrillServiceDep, user_id: UserIdDep
) -> DrillRoundResponse:
    """Erzeugt eine neue Runde. Die Lösungen bleiben auf dem Server."""
    state = await service.start_round(
        user_id=user_id, direction=body.direction, size=body.size, cefr_level=body.cefr_level
    )
    return DrillRoundResponse.model_validate(state, from_attributes=True)


@router.get("/{round_id}")
async def get_round(
    round_id: uuid.UUID, service: DrillServiceDep, user_id: UserIdDep
) -> DrillRoundResponse:
    """Stand einer Runde, zum Fortsetzen nach einem Neustart der App."""
    state = await service.get_round(user_id=user_id, round_id=round_id)
    return DrillRoundResponse.model_validate(state, from_attributes=True)


@router.post("/{round_id}/items/{item_id}/attempts")
async def submit_attempt(
    round_id: uuid.UUID,
    item_id: uuid.UUID,
    body: DrillAnswerRequest,
    service: DrillServiceDep,
    user_id: UserIdDep,
) -> DrillAttemptResponse:
    outcome = await service.submit_attempt(
        user_id=user_id, round_id=round_id, item_id=item_id, answer=body.answer
    )
    return DrillAttemptResponse.model_validate(outcome, from_attributes=True)


@router.post("/{round_id}/items/{item_id}/hints")
async def reveal_hint(
    round_id: uuid.UUID, item_id: uuid.UUID, service: DrillServiceDep, user_id: UserIdDep
) -> DrillHintResponse:
    """Gibt die nächste Hilfestufe frei (Hinweis → Satzanfang → Lösung)."""
    outcome = await service.reveal_hint(user_id=user_id, round_id=round_id, item_id=item_id)
    return DrillHintResponse.model_validate(outcome, from_attributes=True)


@router.post("/{round_id}/end")
async def end_round(
    round_id: uuid.UUID, service: DrillServiceDep, user_id: UserIdDep
) -> DrillSummaryResponse:
    summary = await service.end_round(user_id=user_id, round_id=round_id)
    return DrillSummaryResponse.model_validate(summary, from_attributes=True)
