"""Fachlogik des Satztrainers (FR-23, FR-25).

Ablauf und Entscheidungen:
- Eine Runde wird mit einem einzigen Modellaufruf vollständig erzeugt (ADR-9).
- Antworten werden zuerst ohne Modell gegen bekannte Lösungen geprüft, nur sonst bewertet das
  Modell (ADR-10).
- Fehler landen im gemeinsamen Fehlerlog mit der Quelle "drill" (ADR-11).
- Lösung und Hilfen bleiben auf dem Server und werden stufenweise freigegeben (ADR-12).
- Wie im Gespräch läuft kein Modellaufruf mit offener Datenbanktransaktion (ADR-4).
- Runden sind adaptiv: fällige Lernkarten (FSRS) plus neue Sätze zu schwachen Themen (ADR-14
  bis ADR-16). Jede abgeschlossene Aufgabe wird als Wiederholung einer Lernkarte verbucht.
"""

import random
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fsrs import Card, Rating, Scheduler, State
from sqlalchemy import exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from tutor.core.config import Settings
from tutor.db.models import DrillAttempt, DrillItem, DrillRound, ErrorLog, ReviewCard
from tutor.domain import (
    MAX_HINT_LEVEL,
    CefrLevel,
    DrillDirection,
    ErrorCategory,
    ErrorSource,
    Verdict,
    drill_points,
)
from tutor.drills.catalog import topics_for
from tutor.drills.matching import matches_known_answer, sentence_start
from tutor.drills.planning import (
    SentenceSlot,
    TopicStats,
    pick_topics,
    rating_for,
    repeat_exactly_next,
    topic_weights,
)
from tutor.errors import (
    ConcurrentAttemptError,
    DrillItemCompletedError,
    DrillItemNotFoundError,
    DrillRateLimitError,
    DrillRoundClosedError,
    DrillRoundNotFoundError,
)
from tutor.llm.client import LLMClient
from tutor.llm.prompts import (
    build_drill_generation_prompt,
    build_drill_generation_request,
    build_drill_grading_prompt,
    build_drill_grading_request,
)
from tutor.llm.schemas import Correction
from tutor.services.profile import get_or_create_profile

_RATE_WINDOW = timedelta(hours=1)
# Eine Karte, die in einer offenen Runde steckt, wird nicht ein zweites Mal eingeplant. Runden, die
# nie beendet wurden, geben ihre Karten nach dieser Zeit wieder frei.
_OPEN_ROUND_HOLD = timedelta(hours=12)


# --- Ergebnisse (unabhängig von Datenbank und API) --------------------------------------------


@dataclass(frozen=True, slots=True)
class ItemState:
    id: uuid.UUID
    position: int
    prompt: str
    focus: ErrorCategory
    is_review: bool
    hint_level: int
    hints: list[str]  # bereits freigegebene Hilfen, in Stufenreihenfolge
    attempts: int
    verdict: Verdict | None
    completed: bool
    solution: str | None  # erst sichtbar, wenn die Aufgabe abgeschlossen ist


@dataclass(frozen=True, slots=True)
class RoundState:
    round_id: uuid.UUID
    direction: DrillDirection
    cefr_level: CefrLevel
    max_attempts: int
    ended: bool
    items: list[ItemState]


@dataclass(frozen=True, slots=True)
class AttemptOutcome:
    verdict: Verdict
    graded_by: str  # "rule" (ohne Modell) oder "model"
    corrections: list[Correction]
    completed: bool
    attempts_left: int
    solution: str | None


@dataclass(frozen=True, slots=True)
class HintOutcome:
    level: int
    hint: str
    completed: bool
    solution: str | None


@dataclass(frozen=True, slots=True)
class ItemResult:
    position: int
    prompt: str
    solution: str
    verdict: Verdict | None
    hint_level: int
    points: float


@dataclass(frozen=True, slots=True)
class CategoryCount:
    category: ErrorCategory
    count: int


@dataclass(frozen=True, slots=True)
class RoundSummary:
    items: list[ItemResult]
    score: float
    max_score: int
    by_category: list[CategoryCount]


# --- Hilfsfunktionen ---------------------------------------------------------------------------


def _prompt_and_solution(item: DrillItem, direction: DrillDirection) -> tuple[str, str]:
    if direction is DrillDirection.DE_ES:
        return item.german, item.spanish
    return item.spanish, item.german


def _hints_up_to(item: DrillItem, solution: str, level: int) -> list[str]:
    """Die drei Hilfestufen aus FR-25. Stufe 2 und 3 entstehen ohne Modell aus der Lösung."""
    all_hints = [item.hint, sentence_start(solution), solution]
    return all_hints[:level]


def _aware(value: datetime) -> datetime:
    """SQLite liefert Zeitpunkte ohne Zeitzone zurück; gespeichert wird immer UTC."""
    return value if value.tzinfo else value.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class _PlannedSentence:
    spanish: str
    german: str
    accepted_answers: list[str]
    hint: str
    focus: str
    card_id: uuid.UUID | None


def _is_attempt_conflict(exc: IntegrityError) -> bool:
    detail = str(exc.orig)
    return "uq_drill_attempt_item_no" in detail or (
        "UNIQUE" in detail and "drill_attempt.item_id, drill_attempt.attempt_no" in detail
    )


class DrillService:
    def __init__(
        self,
        session: AsyncSession,
        llm: LLMClient,
        settings: Settings,
        *,
        rng: random.Random | None = None,
    ) -> None:
        self._session = session
        self._llm = llm
        self._settings = settings
        # Zufall nur für die Themenwahl und die Reihenfolge, nicht sicherheitsrelevant
        self._rng = rng or random.Random()  # noqa: S311
        self._scheduler = Scheduler(
            desired_retention=settings.drill_desired_retention,
            enable_fuzzing=settings.drill_fsrs_fuzzing,
        )

    # --- Runde starten ---------------------------------------------------------------------

    async def start_round(
        self,
        *,
        user_id: str,
        direction: DrillDirection,
        size: int | None,
        cefr_level: CefrLevel | None,
    ) -> RoundState:
        await self._enforce_rate_limit(user_id)
        if cefr_level is None:
            profile = await get_or_create_profile(self._session, user_id)
            level = CefrLevel(profile.cefr_level)
        else:
            level = cefr_level
        count = size or self._settings.drill_round_size
        now = datetime.now(UTC)
        max_reviews = int(count * self._settings.drill_max_review_share)
        due_cards = await self._due_cards(user_id, direction, now, limit=max_reviews)
        stats = await self._topic_stats(user_id, now)
        recent = await self._recent_sentences(user_id)
        await self._session.commit()  # Lesezugriffe beenden, bevor das Modell aufgerufen wird

        exact = [c for c in due_cards if c.repeat_exact]
        variants = [c for c in due_cards if not c.repeat_exact]
        topics = pick_topics(
            topic_weights(topics_for(level), stats), count - len(due_cards), self._rng
        )
        slots = [SentenceSlot(ErrorCategory(c.focus), variant_of=c.spanish) for c in variants]
        slots += [SentenceSlot(topic) for topic in topics]

        planned = [
            _PlannedSentence(c.spanish, c.german, c.accepted_answers, c.hint, c.focus, c.id)
            for c in exact
        ]
        if slots:  # Nur exakte Wiederholungen: kein Modellaufruf nötig
            batch = await self._llm.generate_drill(
                system_prompt=build_drill_generation_prompt(level, direction),
                request=build_drill_generation_request(slots, recent),
            )
            # Liefert das Modell mehr Sätze als bestellt, werden die überzähligen verworfen.
            # Liefert es weniger, wird die Runde kürzer, statt einen zweiten Aufruf zu bezahlen.
            for index, sentence in enumerate(batch.sentences[: len(slots)]):
                card = variants[index] if index < len(variants) else None
                # Eine Variante zählt nur dann zur Karte, wenn sie wirklich dasselbe Thema übt
                card_id = card.id if card and sentence.focus.value == card.focus else None
                planned.append(
                    _PlannedSentence(
                        sentence.spanish,
                        sentence.german,
                        sentence.accepted_answers,
                        sentence.hint,
                        sentence.focus.value,
                        card_id,
                    )
                )
        if due_cards:
            self._rng.shuffle(planned)  # Wiederholungen nicht immer am Anfang

        drill_round = DrillRound(
            id=uuid.uuid4(), user_id=user_id, direction=direction.value, cefr_level=level.value
        )
        self._session.add(drill_round)
        items = [
            DrillItem(
                id=uuid.uuid4(),
                round_id=drill_round.id,
                position=position,
                spanish=p.spanish,
                german=p.german,
                accepted_answers=p.accepted_answers,
                hint=p.hint,
                focus=p.focus,
                hint_level=0,
                review_card_id=p.card_id,
                is_review=p.card_id is not None,
                round=drill_round,
            )
            for position, p in enumerate(planned)
        ]
        self._session.add_all(items)
        await self._session.commit()
        return RoundState(
            round_id=drill_round.id,
            direction=direction,
            cefr_level=level,
            max_attempts=self._settings.drill_max_attempts,
            ended=False,
            items=[self._item_state(item, direction, attempts=0) for item in items],
        )

    # --- Stand einer Runde (zum Fortsetzen, FR-21) ------------------------------------------

    async def get_round(self, *, user_id: str, round_id: uuid.UUID) -> RoundState:
        drill_round = await self._get_round(user_id, round_id, with_items=True)
        direction = DrillDirection(drill_round.direction)
        attempts = await self._attempt_counts(round_id)
        return RoundState(
            round_id=drill_round.id,
            direction=direction,
            cefr_level=CefrLevel(drill_round.cefr_level),
            max_attempts=self._settings.drill_max_attempts,
            ended=drill_round.ended_at is not None,
            items=[
                self._item_state(item, direction, attempts=attempts.get(item.id, 0))
                for item in drill_round.items
            ],
        )

    # --- Antwort prüfen --------------------------------------------------------------------

    async def submit_attempt(
        self, *, user_id: str, round_id: uuid.UUID, item_id: uuid.UUID, answer: str
    ) -> AttemptOutcome:
        item, direction, level = await self._get_open_item(user_id, round_id, item_id)
        max_attempts = self._settings.drill_max_attempts
        previous = await self._session.scalar(
            select(func.count()).select_from(DrillAttempt).where(DrillAttempt.item_id == item.id)
        )
        attempt_no = (previous or 0) + 1
        if attempt_no > max_attempts:
            raise DrillItemCompletedError("Für diese Aufgabe sind keine Versuche mehr übrig")
        task, solution = _prompt_and_solution(item, direction)
        hint_level = item.hint_level
        await self._session.commit()  # Lesezugriffe beenden, bevor das Modell aufgerufen wird

        corrections: list[Correction]
        if matches_known_answer(answer, [solution, *item.accepted_answers]):
            # Schnellpfad (ADR-10): sicher richtig, kein Modellaufruf, keine Wartezeit
            verdict, graded_by, corrections = Verdict.CORRECT, "rule", []
        else:
            grade = await self._llm.grade_drill(
                system_prompt=build_drill_grading_prompt(level, direction),
                request=build_drill_grading_request(task=task, solution=solution, answer=answer),
            )
            verdict, graded_by, corrections = grade.verdict, "model", grade.corrections

        # "Fast richtig" schließt die Aufgabe ab: Der Sinn stimmt, die Korrektur genügt zum Lernen
        completed = verdict is not Verdict.WRONG or attempt_no >= max_attempts
        self._session.add(
            DrillAttempt(
                item_id=item.id,
                attempt_no=attempt_no,
                answer=answer,
                verdict=verdict.value,
                graded_by=graded_by,
                hint_level=hint_level,
            )
        )
        self._session.add_all(
            ErrorLog(
                user_id=user_id,
                source=ErrorSource.DRILL.value,
                drill_item_id=item.id,
                category=c.category.value,
                original=c.original,
                corrected=c.corrected,
                explanation=c.explanation,
            )
            for c in corrections
        )
        if completed:
            item.verdict = verdict.value
            item.completed_at = datetime.now(UTC)
            await self._record_review(
                user_id, item, direction, rating_for(verdict, hint_level, attempt_no)
            )
        try:
            await self._session.commit()
        except IntegrityError as exc:
            await self._session.rollback()
            if _is_attempt_conflict(exc):
                # Zwei gleichzeitige Antworten auf dieselbe Aufgabe: die zweite verliert
                raise ConcurrentAttemptError(
                    "Für diese Aufgabe wird gerade schon eine Antwort geprüft"
                ) from exc
            raise
        return AttemptOutcome(
            verdict=verdict,
            graded_by=graded_by,
            corrections=corrections,
            completed=completed,
            attempts_left=0 if completed else max_attempts - attempt_no,
            solution=solution if completed else None,
        )

    # --- Hilfestufen (Glühbirne) -----------------------------------------------------------

    async def reveal_hint(
        self, *, user_id: str, round_id: uuid.UUID, item_id: uuid.UUID
    ) -> HintOutcome:
        item, direction, _ = await self._get_open_item(user_id, round_id, item_id)
        # Atomar in der Datenbank hochzählen: Zwei schnelle Klicks ergeben zwei Stufen,
        # nie eine doppelt vergebene oder eine übersprungene. Die Bedingung verhindert Stufe 4.
        new_level = await self._session.scalar(
            update(DrillItem)
            .where(DrillItem.id == item.id, DrillItem.hint_level < MAX_HINT_LEVEL)
            .values(hint_level=DrillItem.hint_level + 1)
            .returning(DrillItem.hint_level)
        )
        if new_level is None:  # pragma: no cover - nur bei gleichzeitigen Klicks auf Stufe 3
            await self._session.rollback()
            raise DrillItemCompletedError("Die Lösung wurde bereits angezeigt")
        _, solution = _prompt_and_solution(item, direction)
        completed = new_level >= MAX_HINT_LEVEL
        if completed:
            # Mit der Lösung ist die Aufgabe abgeschlossen, ohne Bewertung und ohne Punkte
            await self._session.execute(
                update(DrillItem)
                .where(DrillItem.id == item.id)
                .values(completed_at=datetime.now(UTC))
            )
            await self._record_review(user_id, item, direction, Rating.Again)
        await self._session.commit()
        return HintOutcome(
            level=new_level,
            hint=_hints_up_to(item, solution, new_level)[-1],
            completed=completed,
            solution=solution if completed else None,
        )

    # --- Runde beenden ---------------------------------------------------------------------

    async def end_round(self, *, user_id: str, round_id: uuid.UUID) -> RoundSummary:
        drill_round = await self._get_round(user_id, round_id, with_items=True)
        if drill_round.ended_at is None:
            drill_round.ended_at = datetime.now(UTC)
            await self._session.commit()
        direction = DrillDirection(drill_round.direction)

        results: list[ItemResult] = []
        for item in drill_round.items:
            prompt, solution = _prompt_and_solution(item, direction)
            verdict = Verdict(item.verdict) if item.verdict else None
            results.append(
                ItemResult(
                    position=item.position,
                    prompt=prompt,
                    solution=solution,
                    verdict=verdict,
                    hint_level=item.hint_level,
                    points=drill_points(verdict, item.hint_level),
                )
            )
        # Zählen übernimmt die Datenbank (GROUP BY), statt alle Fehler zu laden
        rows = await self._session.execute(
            select(ErrorLog.category, func.count())
            .join(DrillItem, ErrorLog.drill_item_id == DrillItem.id)
            .where(DrillItem.round_id == round_id, ErrorLog.user_id == user_id)
            .group_by(ErrorLog.category)
        )
        by_category = sorted(
            (CategoryCount(category=ErrorCategory(cat), count=n) for cat, n in rows),
            key=lambda c: (-c.count, c.category),
        )
        return RoundSummary(
            items=results,
            score=round(sum(r.points for r in results), 2),
            max_score=len(results),
            by_category=by_category,
        )

    # --- interne Abfragen ------------------------------------------------------------------

    async def _enforce_rate_limit(self, user_id: str) -> None:
        since = datetime.now(UTC) - _RATE_WINDOW
        started = await self._session.scalar(
            select(func.count())
            .select_from(DrillRound)
            .where(DrillRound.user_id == user_id, DrillRound.created_at >= since)
        )
        if (started or 0) >= self._settings.drill_rounds_per_hour:
            raise DrillRateLimitError(
                "Zu viele neue Runden in der letzten Stunde, bitte später weitermachen"
            )

    async def _recent_sentences(self, user_id: str) -> list[str]:
        limit = self._settings.drill_recent_sentences
        if limit == 0:
            return []
        rows = await self._session.scalars(
            select(DrillItem.spanish)
            .join(DrillRound)
            .where(DrillRound.user_id == user_id)
            .order_by(DrillRound.created_at.desc(), DrillItem.position)
            .limit(limit)
        )
        return list(rows.all())

    async def _due_cards(
        self, user_id: str, direction: DrillDirection, now: datetime, *, limit: int
    ) -> list[ReviewCard]:
        if limit == 0:
            return []
        in_open_round = exists().where(
            DrillItem.review_card_id == ReviewCard.id,
            DrillItem.completed_at.is_(None),
            DrillItem.round_id == DrillRound.id,
            DrillRound.ended_at.is_(None),
            DrillRound.created_at >= now - _OPEN_ROUND_HOLD,
        )
        rows = await self._session.scalars(
            select(ReviewCard)
            .where(
                ReviewCard.user_id == user_id,
                ReviewCard.direction == direction.value,
                ReviewCard.due <= now,
                ~in_open_round,
            )
            .order_by(ReviewCard.due)  # am längsten überfällige zuerst
            .limit(limit)
        )
        return list(rows.all())

    async def _topic_stats(self, user_id: str, now: datetime) -> dict[ErrorCategory, TopicStats]:
        """Ergebnisse pro Thema. Die Datenbank gruppiert, Python rechnet nur die Punkte um."""
        since = now - timedelta(days=self._settings.drill_mastery_window_days)
        items: dict[str, int] = {}
        points: dict[str, float] = {}
        drill_rows = await self._session.execute(
            select(DrillItem.focus, DrillItem.verdict, DrillItem.hint_level, func.count())
            .join(DrillRound)
            .where(DrillRound.user_id == user_id, DrillItem.completed_at >= since)
            .group_by(DrillItem.focus, DrillItem.verdict, DrillItem.hint_level)
        )
        for focus, verdict, hint_level, n in drill_rows:
            items[focus] = items.get(focus, 0) + n
            value = drill_points(Verdict(verdict) if verdict else None, hint_level)
            points[focus] = points.get(focus, 0.0) + n * value
        conversation_rows = await self._session.execute(
            select(ErrorLog.category, func.count())
            .where(
                ErrorLog.user_id == user_id,
                ErrorLog.source == ErrorSource.CONVERSATION.value,
                ErrorLog.created_at >= since,
            )
            .group_by(ErrorLog.category)
        )
        errors = {category: n for category, n in conversation_rows}
        stats: dict[ErrorCategory, TopicStats] = {}
        for key in items.keys() | errors.keys():
            if key in ErrorCategory:
                stats[ErrorCategory(key)] = TopicStats(
                    items=items.get(key, 0),
                    points=points.get(key, 0.0),
                    conversation_errors=errors.get(key, 0),
                )
        return stats

    async def _record_review(
        self, user_id: str, item: DrillItem, direction: DrillDirection, rating: Rating
    ) -> None:
        """Verbucht eine abgeschlossene Aufgabe als Wiederholung ihrer Lernkarte (ADR-14).

        Ein neuer Satz bekommt dabei seine Karte. Eine Variante übernimmt die Karte, sodass bei
        der nächsten exakten Wiederholung der zuletzt geübte Satz kommt.
        """
        now = datetime.now(UTC)
        card = (
            await self._session.get(ReviewCard, item.review_card_id)
            if item.review_card_id
            else None
        )
        if card is None:
            card = ReviewCard(
                id=uuid.uuid4(),
                user_id=user_id,
                direction=direction.value,
                focus=item.focus,
                spanish=item.spanish,
                german=item.german,
                accepted_answers=list(item.accepted_answers),
                hint=item.hint,
                state=State.Learning.value,
                step=0,
                due=now,
            )
            self._session.add(card)
            await self._session.flush()  # Karte zuerst einfügen, dann darauf verweisen
            item.review_card_id = card.id
        else:
            card.focus = item.focus
            card.spanish, card.german = item.spanish, item.german
            card.accepted_answers, card.hint = list(item.accepted_answers), item.hint

        scheduled, _ = self._scheduler.review_card(
            Card(
                state=State(card.state),
                step=card.step,
                stability=card.stability,
                difficulty=card.difficulty,
                due=_aware(card.due),
                last_review=_aware(card.last_review) if card.last_review else None,
            ),
            rating,
            review_datetime=now,
        )
        card.state = scheduled.state.value
        card.step = scheduled.step
        card.stability = scheduled.stability
        card.difficulty = scheduled.difficulty
        card.due = scheduled.due
        card.last_review = scheduled.last_review
        card.reviews = (card.reviews or 0) + 1
        card.repeat_exact = repeat_exactly_next(rating)

    async def _attempt_counts(self, round_id: uuid.UUID) -> dict[uuid.UUID, int]:
        rows = await self._session.execute(
            select(DrillAttempt.item_id, func.count())
            .join(DrillItem)
            .where(DrillItem.round_id == round_id)
            .group_by(DrillAttempt.item_id)
        )
        return {item_id: n for item_id, n in rows}

    async def _get_round(
        self, user_id: str, round_id: uuid.UUID, *, with_items: bool = False
    ) -> DrillRound:
        statement = select(DrillRound).where(
            DrillRound.id == round_id, DrillRound.user_id == user_id
        )
        if with_items:
            # Eine zweite Abfrage für alle Sätze statt einer pro Satz (kein N+1-Problem)
            statement = statement.options(selectinload(DrillRound.items))
        drill_round = await self._session.scalar(statement)
        if drill_round is None:
            raise DrillRoundNotFoundError("Runde nicht gefunden")
        return drill_round

    async def _get_open_item(
        self, user_id: str, round_id: uuid.UUID, item_id: uuid.UUID
    ) -> tuple[DrillItem, DrillDirection, CefrLevel]:
        # Ein Join prüft Besitz und Zugehörigkeit zugleich: Fremde Runden und Aufgaben aus
        # anderen Runden sind von nicht vorhandenen nicht zu unterscheiden (keine ID-Erkundung).
        row = (
            await self._session.execute(
                select(DrillItem, DrillRound)
                .join(DrillRound)
                .where(
                    DrillItem.id == item_id,
                    DrillItem.round_id == round_id,
                    DrillRound.user_id == user_id,
                )
            )
        ).first()
        if row is None:
            raise DrillItemNotFoundError("Aufgabe nicht gefunden")
        item, drill_round = row
        if drill_round.ended_at is not None:
            raise DrillRoundClosedError("Die Runde ist bereits beendet")
        if item.completed_at is not None:
            raise DrillItemCompletedError("Diese Aufgabe ist bereits abgeschlossen")
        return item, DrillDirection(drill_round.direction), CefrLevel(drill_round.cefr_level)

    def _item_state(
        self, item: DrillItem, direction: DrillDirection, *, attempts: int
    ) -> ItemState:
        prompt, solution = _prompt_and_solution(item, direction)
        completed = item.completed_at is not None
        return ItemState(
            id=item.id,
            position=item.position,
            prompt=prompt,
            focus=ErrorCategory(item.focus),
            is_review=item.is_review,
            hint_level=item.hint_level,
            hints=_hints_up_to(item, solution, item.hint_level),
            attempts=attempts,
            verdict=Verdict(item.verdict) if item.verdict else None,
            completed=completed,
            solution=solution if completed else None,
        )
