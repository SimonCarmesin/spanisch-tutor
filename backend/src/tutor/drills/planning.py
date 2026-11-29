"""Reine Planungslogik für adaptive Runden (ADR-14 bis ADR-16), ohne Datenbank und Modell.

Zwei Ebenen:
1. Spaced Repetition pro Satz mit FSRS: Wann kommt ein bestimmter Satz wieder?
2. Gewichtung der Themen für neue Sätze: Was nicht sitzt, kommt öfter; was sitzt, seltener, aber
   nie gar nicht (Mindestgewicht).
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from fsrs import Rating

from tutor.domain import MAX_HINT_LEVEL, ErrorCategory, Verdict

# Vorwissen für die Beherrschung: Ein unbekanntes Thema zählt wie zwei halb gelöste Sätze.
# So springt die Beherrschung nach einem einzigen Ergebnis nicht auf 0 oder 1.
_PRIOR_ITEMS = 2.0
_PRIOR_POINTS = 1.0
# Ein Fehler im freien Gespräch zählt wie ein halber falsch gelöster Satz: Er zeigt eine echte
# Schwäche, aber richtige Verwendungen im Gespräch werden nicht erfasst (ADR-16).
CONVERSATION_ERROR_WEIGHT = 0.5
# Untergrenze, damit beherrschte Themen weiter vorkommen (Abruf festigt das Gelernte)
MIN_TOPIC_WEIGHT = 0.15
# Höchstens so oft dasselbe Thema in einer Runde, damit eine Runde abwechslungsreich bleibt
MAX_SAME_TOPIC = 2


@dataclass(frozen=True, slots=True)
class SentenceSlot:
    """Ein bestellter Satz: Schwerpunkt und, bei einer Variante, die Vorlage."""

    focus: ErrorCategory
    variant_of: str | None = None


@dataclass(frozen=True, slots=True)
class TopicStats:
    """Ergebnisse eines Themas im Betrachtungszeitraum."""

    items: int = 0  # abgeschlossene Aufgaben im Trainer
    points: float = 0.0  # erreichte Punkte (drill_points), höchstens items
    conversation_errors: int = 0


def mastery(stats: TopicStats) -> float:
    """Geschätzte Beherrschung zwischen 0 und 1 (geglätteter Mittelwert der Punkte)."""
    failures = CONVERSATION_ERROR_WEIGHT * stats.conversation_errors
    return (stats.points + _PRIOR_POINTS) / (stats.items + failures + _PRIOR_ITEMS)


def topic_weights(
    topics: Sequence[ErrorCategory], stats: Mapping[ErrorCategory, TopicStats]
) -> dict[ErrorCategory, float]:
    """Gewicht pro Thema: Mindestgewicht plus fehlende Beherrschung."""
    return {t: MIN_TOPIC_WEIGHT + (1 - mastery(stats.get(t, TopicStats()))) for t in topics}


def pick_topics(
    weights: Mapping[ErrorCategory, float], count: int, rng: random.Random
) -> list[ErrorCategory]:
    """Zieht count Themen gewichtet, jedes höchstens MAX_SAME_TOPIC-mal.

    Der Zufallsgenerator wird übergeben, damit Tests reproduzierbar sind.
    """
    remaining = {t: MAX_SAME_TOPIC for t in weights}
    picked: list[ErrorCategory] = []
    while len(picked) < count and remaining:
        topics = list(remaining)
        topic = rng.choices(topics, weights=[weights[t] for t in topics])[0]
        picked.append(topic)
        remaining[topic] -= 1
        if remaining[topic] == 0:
            del remaining[topic]
    return picked


def rating_for(verdict: Verdict | None, hint_level: int, attempts: int) -> Rating:
    """Übersetzt das Ergebnis einer Aufgabe in eine FSRS-Bewertung.

    - Lösung angezeigt oder am Ende falsch: Again (kommt sehr bald wieder)
    - fast richtig, oder richtig nur mit Hilfe bzw. erst im zweiten Versuch: Hard
    - richtig im ersten Versuch ohne Hilfe: Good
    Easy vergeben wir nie: Eine Übersetzung ist selten "zu leicht", und Good reicht, damit die
    Abstände wachsen.
    """
    if verdict is None or verdict is Verdict.WRONG or hint_level >= MAX_HINT_LEVEL:
        return Rating.Again
    if verdict is Verdict.ALMOST or hint_level > 0 or attempts > 1:
        return Rating.Hard
    return Rating.Good


def repeat_exactly_next(rating: Rating) -> bool:
    """Nach einem Fehler kommt zuerst derselbe Satz wieder, danach Varianten (ADR-14)."""
    return rating is Rating.Again
