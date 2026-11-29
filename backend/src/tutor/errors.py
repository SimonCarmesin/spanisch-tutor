"""Fachliche Fehler. Die Zuordnung zu HTTP-Status passiert in der API-Schicht."""


class TutorError(Exception):
    """Basis aller fachlichen Fehler."""

    code = "tutor_error"


class UnknownScenarioError(TutorError):
    code = "unknown_scenario"


class SessionNotFoundError(TutorError):
    code = "session_not_found"


class SessionClosedError(TutorError):
    code = "session_closed"


class TurnLimitReachedError(TutorError):
    code = "turn_limit_reached"


class ConcurrentTurnError(TutorError):
    code = "concurrent_turn"


class MessageNotFoundError(TutorError):
    code = "message_not_found"


class MessageNotTranslatableError(TutorError):
    """Übersetzt werden nur Beiträge der Gegenseite, nicht die eigenen."""

    code = "message_not_translatable"


class LLMError(TutorError):
    """Basis der Fehler beim Aufruf des Sprachmodells."""

    code = "llm_error"


class LLMUnavailableError(LLMError):
    code = "llm_unavailable"


class LLMRateLimitError(LLMError):
    code = "llm_rate_limited"


class LLMOutputError(LLMError):
    """Das Modell lieferte auch nach einem Wiederholungsversuch keine gültige Ausgabe."""

    code = "llm_invalid_output"


class DrillRoundNotFoundError(TutorError):
    code = "drill_round_not_found"


class DrillItemNotFoundError(TutorError):
    code = "drill_item_not_found"


class DrillRoundClosedError(TutorError):
    code = "drill_round_closed"


class DrillItemCompletedError(TutorError):
    """Die Aufgabe ist schon gelöst, aufgelöst oder ohne Versuche."""

    code = "drill_item_completed"


class ConcurrentAttemptError(TutorError):
    code = "concurrent_attempt"


class DrillRateLimitError(TutorError):
    """Kostenschutz: zu viele neue Runden in kurzer Zeit."""

    code = "drill_rate_limited"
