"""Datenbankmodelle. Alle Tabellen tragen eine Nutzer-ID (Mehrbenutzerbetrieb bleibt möglich)."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tutor.db.base import Base
from tutor.domain import CefrLevel

_NOW = text("CURRENT_TIMESTAMP")


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _created_at() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), default=_utcnow, server_default=_NOW)


class LearnerProfile(Base):
    __tablename__ = "learner_profile"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64), unique=True)
    cefr_level: Mapped[str] = mapped_column(String(2), default=CefrLevel.A1.value)
    explanation_language: Mapped[str] = mapped_column(String(8), default="de")
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, server_default=_NOW
    )


class TutorSession(Base):
    __tablename__ = "tutor_session"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64), index=True)
    scenario: Mapped[str] = mapped_column(String(32))
    cefr_level: Mapped[str] = mapped_column(String(2))
    started_at: Mapped[datetime] = _created_at()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (
        UniqueConstraint("session_id", "position", name="uq_message_session_position"),
        CheckConstraint("role IN ('user', 'assistant')", name="role_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tutor_session.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()
    # Übersetzung auf Abruf (FR-22, ADR-7), nur für Beiträge der Gegenseite
    translation: Mapped[str | None] = mapped_column(Text, default=None)
    translation_keywords: Mapped[list[dict[str, str]] | None] = mapped_column(JSON, default=None)

    # Die Beziehung sagt SQLAlchemy, dass die Session vor der Nachricht eingefügt werden muss.
    # Ohne sie ist die Reihenfolge innerhalb eines Commits nicht festgelegt.
    session: Mapped[TutorSession] = relationship()


class DrillRound(Base):
    """Eine Runde im Satztrainer (FR-23): ein Modellaufruf erzeugt alle Sätze im Voraus (ADR-9)."""

    __tablename__ = "drill_round"
    __table_args__ = (
        CheckConstraint("direction IN ('de_es', 'es_de')", name="direction_valid"),
        # Für das Limit "Runden pro Stunde" und die Liste der letzten Sätze
        Index("ix_drill_round_user_created", "user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64))
    direction: Mapped[str] = mapped_column(String(8))
    cefr_level: Mapped[str] = mapped_column(String(2))
    created_at: Mapped[datetime] = _created_at()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    items: Mapped[list["DrillItem"]] = relationship(
        back_populates="round", order_by="DrillItem.position", lazy="raise"
    )


class DrillItem(Base):
    """Ein Satz einer Runde. Lösung und Hilfen bleiben auf dem Server (ADR-12)."""

    __tablename__ = "drill_item"
    __table_args__ = (
        UniqueConstraint("round_id", "position", name="uq_drill_item_round_position"),
        CheckConstraint("hint_level BETWEEN 0 AND 3", name="hint_level_valid"),
        CheckConstraint(
            "verdict IS NULL OR verdict IN ('correct', 'almost', 'wrong')", name="verdict_valid"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    round_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("drill_round.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int]
    # Beide Sprachen werden gespeichert: So kann derselbe Satz später rückübersetzt werden (FR-24)
    spanish: Mapped[str] = mapped_column(Text)
    german: Mapped[str] = mapped_column(Text)
    # Weitere korrekte Übersetzungen in die Zielsprache, für die Prüfung ohne Modell (ADR-10)
    accepted_answers: Mapped[list[str]] = mapped_column(JSON, default=list)
    hint: Mapped[str] = mapped_column(Text)
    focus: Mapped[str] = mapped_column(String(32))  # Grammatikschwerpunkt (ErrorCategory)
    hint_level: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    # Endgültige Bewertung, gesetzt sobald die Aufgabe abgeschlossen ist
    verdict: Mapped[str | None] = mapped_column(String(8), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    # Lernkarte, zu der dieser Satz gehört (ADR-14). Bei Wiederholungen schon beim Erzeugen
    # gesetzt, bei neuen Sätzen erst, wenn die Aufgabe abgeschlossen ist.
    review_card_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("review_card.id", ondelete="SET NULL"), index=True, default=None
    )
    # Wiederholung einer fälligen Karte (für die Anzeige im Gerät)
    is_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))

    round: Mapped[DrillRound] = relationship(back_populates="items")
    review_card: Mapped["ReviewCard | None"] = relationship(lazy="raise")


class ReviewCard(Base):
    """Lernkarte für Spaced Repetition mit FSRS (ADR-14).

    Die Karte hält den Satz, der als Nächstes wiederholt wird, als Kopie. So verweist nur
    drill_item auf review_card und nie umgekehrt (keine zyklischen Fremdschlüssel), und eine
    exakte Wiederholung braucht weder Join noch Modellaufruf.
    Die FSRS-Werte liegen in eigenen Spalten statt als JSON: So kann die Datenbank fällige Karten
    über einen Index finden.
    """

    __tablename__ = "review_card"
    __table_args__ = (
        CheckConstraint("direction IN ('de_es', 'es_de')", name="direction_valid"),
        CheckConstraint("state BETWEEN 1 AND 3", name="state_valid"),
        # Die häufigste Abfrage: fällige Karten eines Nutzers in einer Richtung, älteste zuerst
        Index("ix_review_card_user_direction_due", "user_id", "direction", "due"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64))
    direction: Mapped[str] = mapped_column(String(8))
    focus: Mapped[str] = mapped_column(String(32))
    # Aktueller Satz der Karte (nach einer Variante deren Satz)
    spanish: Mapped[str] = mapped_column(Text)
    german: Mapped[str] = mapped_column(Text)
    accepted_answers: Mapped[list[str]] = mapped_column(JSON, default=list)
    hint: Mapped[str] = mapped_column(Text)
    # Nach einem Fehler kommt derselbe Satz wieder, sonst eine Variante zum selben Thema
    repeat_exact: Mapped[bool] = mapped_column(Boolean, default=True)
    # FSRS-Zustand (fsrs.Card)
    state: Mapped[int] = mapped_column(SmallInteger)
    step: Mapped[int | None] = mapped_column(default=None)
    stability: Mapped[float | None] = mapped_column(Float, default=None)
    difficulty: Mapped[float | None] = mapped_column(Float, default=None)
    due: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_review: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    reviews: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow, server_default=_NOW
    )


class DrillAttempt(Base):
    """Ein Antwortversuch. Die eindeutige Nummer pro Aufgabe verhindert doppelte Bewertungen."""

    __tablename__ = "drill_attempt"
    __table_args__ = (
        UniqueConstraint("item_id", "attempt_no", name="uq_drill_attempt_item_no"),
        CheckConstraint("graded_by IN ('rule', 'model')", name="graded_by_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("drill_item.id", ondelete="CASCADE"), index=True
    )
    attempt_no: Mapped[int]
    answer: Mapped[str] = mapped_column(Text)
    verdict: Mapped[str] = mapped_column(String(8))
    graded_by: Mapped[str] = mapped_column(String(8))
    hint_level: Mapped[int]  # Hilfestufe zum Zeitpunkt des Versuchs
    created_at: Mapped[datetime] = _created_at()

    item: Mapped[DrillItem] = relationship()


class ErrorLog(Base):
    """Fehlerlog aus allen Quellen (ADR-11).

    "Exclusive Arc": Ein Eintrag verweist entweder auf eine Nachricht im Gespräch oder auf eine
    Aufgabe im Satztrainer, nie auf beides und nie auf nichts. Das prüft die Datenbank selbst.
    """

    __tablename__ = "error_log"
    __table_args__ = (
        Index("ix_error_log_user_category", "user_id", "category"),
        CheckConstraint(
            "(source = 'conversation' AND session_id IS NOT NULL AND message_id IS NOT NULL"
            " AND drill_item_id IS NULL)"
            " OR (source = 'drill' AND drill_item_id IS NOT NULL"
            " AND session_id IS NULL AND message_id IS NULL)",
            name="exactly_one_source",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    user_id: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(
        String(16), default="conversation", server_default="conversation"
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("tutor_session.id", ondelete="CASCADE"), index=True, default=None
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"), default=None
    )
    drill_item_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("drill_item.id", ondelete="CASCADE"), index=True, default=None
    )
    category: Mapped[str] = mapped_column(String(32))
    original: Mapped[str] = mapped_column(Text)
    corrected: Mapped[str] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _created_at()

    session: Mapped[TutorSession | None] = relationship()
    message: Mapped[Message | None] = relationship()
    drill_item: Mapped[DrillItem | None] = relationship()
