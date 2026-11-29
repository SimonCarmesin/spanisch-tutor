"""Adaptive Runden: Lernkarten (FSRS) und Themengewichtung (ADR-14 bis ADR-16)."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import FakeLLM, make_grade
from tutor.core.config import Settings
from tutor.db.models import DrillItem, ErrorLog, Message, ReviewCard, TutorSession
from tutor.domain import DrillDirection, ErrorCategory, ErrorSource, Verdict
from tutor.services.drill import DrillService, ItemState, RoundState

USER = "default"
SOLUTION = "Ayer fui al mercado."


async def start(service: DrillService, size: int) -> RoundState:
    return await service.start_round(
        user_id=USER, direction=DrillDirection.DE_ES, size=size, cefr_level=None
    )


async def answer(service: DrillService, state: RoundState, item: ItemState, text: str) -> None:
    await service.submit_attempt(
        user_id=USER, round_id=state.round_id, item_id=item.id, answer=text
    )


async def only_card(session: AsyncSession) -> ReviewCard:
    cards = list((await session.scalars(select(ReviewCard))).all())
    assert len(cards) == 1
    return cards[0]


async def make_due(session: AsyncSession) -> None:
    await session.execute(update(ReviewCard).values(due=datetime.now(UTC) - timedelta(days=1)))
    await session.commit()


async def fail_first_item(
    service: DrillService, fake_llm: FakeLLM, settings: Settings
) -> RoundState:
    fake_llm.grades = [make_grade(Verdict.WRONG)]
    state = await start(service, size=1)
    for _ in range(settings.drill_max_attempts):
        await answer(service, state, state.items[0], "Ayer voy al mercado.")
    return state


async def test_correct_answer_creates_card_that_comes_back_later(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    state = await start(service, size=1)
    await answer(service, state, state.items[0], SOLUTION)

    card = await only_card(db_session)
    assert card.spanish == SOLUTION
    assert card.reviews == 1
    assert not card.repeat_exact  # beim nächsten Mal eine Variante
    due = card.due if card.due.tzinfo else card.due.replace(tzinfo=UTC)
    assert due > datetime.now(UTC)
    item = await db_session.get(DrillItem, state.items[0].id)
    assert item is not None
    assert item.review_card_id == card.id
    assert not item.is_review


async def test_failed_sentence_comes_back_exactly_without_model(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    await fail_first_item(service, fake_llm, settings)
    card = await only_card(db_session)
    assert card.repeat_exact
    await make_due(db_session)

    state = await start(service, size=2)  # höchstens die Hälfte Wiederholungen
    reviews = [i for i in state.items if i.is_review]
    assert [i.prompt for i in reviews] == ["Gestern bin ich auf den Markt gegangen."]
    _, request = fake_llm.drill_calls[-1]
    assert request.startswith("Erzeuge 1 Sätze")  # nur der neue Satz wird erzeugt
    assert "Variante" not in request


async def test_only_exact_repeats_need_no_model_call(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    all_reviews = settings.model_copy(update={"drill_max_review_share": 1.0})
    service = DrillService(db_session, fake_llm, all_reviews)
    await fail_first_item(service, fake_llm, all_reviews)
    await make_due(db_session)
    calls_before = len(fake_llm.drill_calls)

    state = await start(service, size=1)
    assert len(fake_llm.drill_calls) == calls_before
    assert state.items[0].is_review


async def test_mastered_sentence_comes_back_as_variant(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    state = await start(service, size=1)
    await answer(service, state, state.items[0], SOLUTION)
    card = await only_card(db_session)
    await make_due(db_session)

    state = await start(service, size=2)
    _, request = fake_llm.drill_calls[-1]
    assert "1. Schwerpunkt: preterito_indefinido (Variante" in request
    assert f"<text>\n{SOLUTION}\n</text>" in request
    reviews = [i for i in state.items if i.is_review]
    assert len(reviews) == 1
    item = await db_session.get(DrillItem, reviews[0].id)
    assert item is not None
    assert item.review_card_id == card.id


async def test_card_in_open_round_is_not_planned_twice(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    await fail_first_item(service, fake_llm, settings)
    await make_due(db_session)

    first = await start(service, size=2)
    second = await start(service, size=2)
    assert any(i.is_review for i in first.items)
    assert not any(i.is_review for i in second.items)


async def test_review_updates_existing_card_instead_of_creating_new(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    await fail_first_item(service, fake_llm, settings)
    await make_due(db_session)
    state = await start(service, size=2)
    review = next(i for i in state.items if i.is_review)
    await answer(service, state, review, SOLUTION)

    card = await only_card(db_session)
    assert card.reviews == 2
    assert not card.repeat_exact


async def test_revealed_solution_counts_as_failure(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    state = await start(service, size=1)
    for _ in range(3):
        await service.reveal_hint(user_id=USER, round_id=state.round_id, item_id=state.items[0].id)
    card = await only_card(db_session)
    assert card.repeat_exact


async def test_topic_stats_combine_drill_results_and_conversation_errors(
    db_session: AsyncSession, settings: Settings, fake_llm: FakeLLM
) -> None:
    service = DrillService(db_session, fake_llm, settings)
    await fail_first_item(service, fake_llm, settings)
    tutor_session = TutorSession(user_id=USER, scenario="cafe", cefr_level="A1")
    message = Message(session=tutor_session, position=0, role="user", content="Soy cansado.")
    db_session.add_all([tutor_session, message])
    await db_session.flush()
    for _ in range(2):
        db_session.add(
            ErrorLog(
                user_id=USER,
                source=ErrorSource.CONVERSATION.value,
                session_id=tutor_session.id,
                message_id=message.id,
                category=ErrorCategory.SER_ESTAR.value,
                original="Soy cansado.",
                corrected="Estoy cansado.",
                explanation="Zustand: estar.",
            )
        )
    await db_session.commit()

    stats = await service._topic_stats(USER, datetime.now(UTC))
    assert stats[ErrorCategory.PRETERITO_INDEFINIDO].items == 1
    assert stats[ErrorCategory.PRETERITO_INDEFINIDO].points == 0
    assert stats[ErrorCategory.SER_ESTAR].conversation_errors == 2
    assert stats[ErrorCategory.SER_ESTAR].items == 0
