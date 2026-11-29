import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import FakeLLM, make_batch, make_correction, make_grade, make_sentence
from tutor.core.config import Settings
from tutor.db.models import DrillAttempt, DrillItem, DrillRound, ErrorLog
from tutor.domain import CefrLevel, DrillDirection, ErrorCategory, ErrorSource, Verdict
from tutor.errors import (
    DrillItemCompletedError,
    DrillItemNotFoundError,
    DrillRateLimitError,
    DrillRoundClosedError,
    DrillRoundNotFoundError,
    LLMUnavailableError,
)
from tutor.services.drill import DrillService, RoundState

USER = "default"


def make_service(session: AsyncSession, llm: FakeLLM, settings: Settings) -> DrillService:
    return DrillService(session, llm, settings)


async def start(
    service: DrillService, direction: DrillDirection = DrillDirection.DE_ES, size: int | None = None
) -> RoundState:
    return await service.start_round(user_id=USER, direction=direction, size=size, cefr_level=None)


async def test_start_round_stores_items_and_hides_solutions(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    state = await start(make_service(db_session, fake_llm, settings))

    assert [i.prompt for i in state.items] == [
        "Gestern bin ich auf den Markt gegangen.",
        "Ich hätte gern einen Milchkaffee.",
    ]
    assert all(i.solution is None and i.hints == [] for i in state.items)
    assert state.cefr_level is CefrLevel.A1
    assert await db_session.scalar(select(func.count()).select_from(DrillItem)) == 2
    system_prompt, request = fake_llm.drill_calls[0]
    assert "Deutsch → Spanisch" in system_prompt
    assert request.startswith(f"Erzeuge {settings.drill_round_size} Sätze in dieser Reihenfolge")


async def test_start_round_es_de_swaps_prompt_and_solution(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    state = await start(make_service(db_session, fake_llm, settings), DrillDirection.ES_DE)
    assert state.items[0].prompt == "Ayer fui al mercado."


async def test_start_round_truncates_to_requested_size(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    state = await start(make_service(db_session, fake_llm, settings), size=1)
    assert len(state.items) == 1


async def test_start_round_passes_recent_sentences(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    await start(service)
    await start(service)
    _, request = fake_llm.drill_calls[1]
    assert "- Ayer fui al mercado." in request


async def test_failed_generation_leaves_no_round(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    fake_llm.drill_batch = LLMUnavailableError("weg")
    with pytest.raises(LLMUnavailableError):
        await start(make_service(db_session, fake_llm, settings))
    assert await db_session.scalar(select(func.count()).select_from(DrillRound)) == 0


async def test_rate_limit(db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM) -> None:
    settings.drill_rounds_per_hour = 2
    service = make_service(db_session, fake_llm, settings)
    await start(service)
    await start(service)
    with pytest.raises(DrillRateLimitError):
        await start(service)
    assert len(fake_llm.drill_calls) == 2  # das Modell wurde nicht mehr aufgerufen


async def test_rate_limit_counts_only_last_hour(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    settings.drill_rounds_per_hour = 1
    db_session.add(
        DrillRound(
            user_id=USER,
            direction="de_es",
            cefr_level="A1",
            created_at=datetime.now(UTC) - timedelta(hours=2),
        )
    )
    await db_session.commit()
    await start(make_service(db_session, fake_llm, settings))


async def test_known_answer_is_correct_without_model(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    item = state.items[1]

    outcome = await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=item.id, answer="quisiera un café con leche"
    )

    assert outcome.verdict is Verdict.CORRECT
    assert outcome.graded_by == "rule"
    assert outcome.completed
    assert outcome.solution == "Me gustaría un café con leche."
    assert fake_llm.grade_calls == []


async def test_wrong_answer_is_graded_logged_and_retryable(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    item = state.items[0]

    outcome = await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=item.id, answer="Ayer voy al mercado"
    )

    assert outcome.verdict is Verdict.WRONG
    assert outcome.graded_by == "model"
    assert not outcome.completed
    assert outcome.solution is None  # die Lösung bleibt verborgen
    assert outcome.attempts_left == settings.drill_max_attempts - 1
    entry = await db_session.scalar(select(ErrorLog))
    assert entry is not None
    assert entry.source == ErrorSource.DRILL.value
    assert entry.drill_item_id == item.id
    assert entry.session_id is None
    _, request = fake_llm.grade_calls[0]
    assert "<text>\nAyer voy al mercado\n</text>" in request  # als Inhalt abgegrenzt


async def test_almost_completes_item(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    fake_llm.grades = [make_grade(Verdict.ALMOST)]
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)

    outcome = await service.submit_attempt(
        user_id=USER,
        round_id=state.round_id,
        item_id=state.items[0].id,
        answer="Ayer fui al mercao",
    )

    assert outcome.completed
    assert outcome.solution == "Ayer fui al mercado."


async def test_attempts_are_limited(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    item_id = state.items[0].id
    outcomes = [
        await service.submit_attempt(
            user_id=USER, round_id=state.round_id, item_id=item_id, answer="falsch"
        )
        for _ in range(settings.drill_max_attempts)
    ]

    assert outcomes[-1].completed
    assert outcomes[-1].solution == "Ayer fui al mercado."
    with pytest.raises(DrillItemCompletedError):
        await service.submit_attempt(
            user_id=USER, round_id=state.round_id, item_id=item_id, answer="falsch"
        )


async def test_hints_in_three_levels_then_completed(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    item_id = state.items[0].id

    hints = [
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=item_id)
        for _ in range(3)
    ]

    assert [h.level for h in hints] == [1, 2, 3]
    assert hints[0].hint == "Abgeschlossene Handlung: pretérito indefinido von 'ir'."
    assert hints[1].hint == "Ayer …"
    assert hints[2].hint == hints[2].solution == "Ayer fui al mercado."
    assert hints[2].completed
    with pytest.raises(DrillItemCompletedError):
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=item_id)

    restored = await service.get_round(user_id=USER, round_id=state.round_id)
    assert restored.items[0].hints == [h.hint for h in hints]


async def test_attempt_records_hint_level(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    item_id = state.items[0].id
    await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=item_id)
    await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=item_id, answer="Ayer fui al mercado"
    )
    attempt = await db_session.scalar(select(DrillAttempt))
    assert attempt is not None
    assert attempt.hint_level == 1


async def test_get_round_resumes_state(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=state.items[0].id, answer="falsch"
    )

    restored = await service.get_round(user_id=USER, round_id=state.round_id)

    assert restored.items[0].attempts == 1
    assert not restored.items[0].completed
    assert restored.items[1].attempts == 0


async def test_end_round_summary_and_closes_round(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    fake_llm.grades = [
        make_grade(
            Verdict.ALMOST,
            make_correction(ErrorCategory.ARTICULOS_GENERO, "el leche", "la leche"),
        )
    ]
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    first, second = state.items
    await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=first.id)
    await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=first.id, answer="Ayer fui al mercado"
    )
    await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=second.id, answer="un café con el leche"
    )

    summary = await service.end_round(user_id=USER, round_id=state.round_id)

    assert [r.points for r in summary.items] == [0.75, 0.5]
    assert summary.score == 1.25
    assert summary.max_score == 2
    assert [(c.category, c.count) for c in summary.by_category] == [
        (ErrorCategory.ARTICULOS_GENERO, 1)
    ]
    with pytest.raises(DrillRoundClosedError):
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=second.id)
    # Ein zweites Beenden liefert dieselbe Auswertung (idempotent)
    assert await service.end_round(user_id=USER, round_id=state.round_id) == summary


async def test_foreign_round_and_item_are_not_found(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    other = await start(service)

    with pytest.raises(DrillRoundNotFoundError):
        await service.get_round(user_id="someone-else", round_id=state.round_id)
    with pytest.raises(DrillItemNotFoundError):
        await service.submit_attempt(
            user_id="someone-else", round_id=state.round_id, item_id=state.items[0].id, answer="x"
        )
    with pytest.raises(DrillItemNotFoundError):  # Aufgabe gehört zu einer anderen Runde
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=other.items[0].id)
    with pytest.raises(DrillItemNotFoundError):
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=uuid.uuid4())


async def test_error_log_requires_exactly_one_source(db_session: AsyncSession) -> None:
    db_session.add(
        ErrorLog(
            user_id=USER,
            source=ErrorSource.DRILL.value,
            category="otro",
            original="a",
            corrected="b",
            explanation="c",
        )
    )
    with pytest.raises(IntegrityError, match="exactly_one_source"):
        await db_session.commit()


async def test_failed_grading_stores_no_attempt(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    fake_llm.grades = [LLMUnavailableError("weg")]
    service = make_service(db_session, fake_llm, settings)
    state = await start(service)
    with pytest.raises(LLMUnavailableError):
        await service.submit_attempt(
            user_id=USER, round_id=state.round_id, item_id=state.items[0].id, answer="falsch"
        )
    assert await db_session.scalar(select(func.count()).select_from(DrillAttempt)) == 0


def test_make_batch_helper_is_valid() -> None:
    assert len(make_batch(make_sentence()).sentences) == 1
