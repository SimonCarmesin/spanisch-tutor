"""Grundbegriffe der Fachdomäne, unabhängig von Datenbank und API."""

from enum import StrEnum


class CefrLevel(StrEnum):
    """Sprachniveau nach dem Gemeinsamen Europäischen Referenzrahmen."""

    A1 = "A1"
    A2 = "A2"
    B1 = "B1"
    B2 = "B2"
    C1 = "C1"
    C2 = "C2"


class ErrorSource(StrEnum):
    """Herkunft eines Eintrags im Fehlerlog (ADR-11)."""

    CONVERSATION = "conversation"
    DRILL = "drill"


class DrillDirection(StrEnum):
    """Übersetzungsrichtung im Satztrainer (FR-23)."""

    DE_ES = "de_es"  # Standard: trainiert das Sprechen
    ES_DE = "es_de"


class Verdict(StrEnum):
    """Bewertung einer Antwort im Satztrainer."""

    CORRECT = "correct"
    ALMOST = "almost"
    WRONG = "wrong"


class Role(StrEnum):
    """Absender einer Nachricht im Gespräch."""

    USER = "user"
    ASSISTANT = "assistant"


class ErrorCategory(StrEnum):
    """Fehlerkategorien. Die Werte dienen als stabile Schlüssel für Statistiken."""

    PRESENTE = "presente"
    PRETERITO_INDEFINIDO = "preterito_indefinido"
    PRETERITO_IMPERFECTO = "preterito_imperfecto"
    PRETERITO_PERFECTO = "preterito_perfecto"
    FUTURO = "futuro"
    CONDICIONAL = "condicional"
    SUBJUNTIVO = "subjuntivo"
    IMPERATIVO = "imperativo"
    SER_ESTAR = "ser_estar"
    ARTICULOS_GENERO = "articulos_genero"
    CONCORDANCIA = "concordancia"
    PREPOSICIONES = "preposiciones"
    PRONOMBRES = "pronombres"
    ORDEN_PALABRAS = "orden_palabras"
    VOCABULARIO = "vocabulario"
    ORTOGRAFIA = "ortografia"
    OTRO = "otro"


# Hilfestufen der Glühbirne (FR-25): 0 = keine Hilfe, 1 = Hinweis, 2 = Satzanfang, 3 = Lösung
MAX_HINT_LEVEL = 3
_VERDICT_POINTS = {Verdict.CORRECT: 1.0, Verdict.ALMOST: 0.5, Verdict.WRONG: 0.0}


def drill_points(verdict: Verdict | None, hint_level: int) -> float:
    """Punkte einer Aufgabe zwischen 0 und 1. Jede genutzte Hilfestufe kostet ein Viertel.

    Rein und ohne Abhängigkeiten, damit die Bewertungsregel an einer Stelle steht und testbar ist.
    """
    if verdict is None or hint_level >= MAX_HINT_LEVEL:
        return 0.0
    return _VERDICT_POINTS[verdict] * (1 - 0.25 * hint_level)
