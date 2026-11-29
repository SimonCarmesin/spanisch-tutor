"""Ausgabeformat des Sprachmodells und dessen Prüfregeln.

Die Prüfregeln (zum Beispiel höchstens zwei Sätze pro Erklärung) stehen bewusst nicht im
JSON-Schema, das an das Modell geht, sondern in Validatoren. Verletzt das Modell eine Regel,
löst das den Wiederholungsversuch im Client aus.
"""

import re

from pydantic import BaseModel, Field, field_validator, model_validator

from tutor.domain import ErrorCategory, Verdict
from tutor.drills.matching import normalize

MAX_EXPLANATION_SENTENCES = 2
MAX_EXPLANATION_CHARS = 320
MAX_CORRECTIONS_PER_TURN = 3

# Abkürzungen, deren Punkt kein Satzende ist
_ABBREVIATIONS = re.compile(r"\b(z\. ?B|d\. ?h|u\. ?a|bzw|usw|ca|Nr|etc|ggf|vgl)\.", re.IGNORECASE)
# Satzende: Satzzeichen, optional schließende Anführungszeichen, dann Leerraum und ein Satzanfang
_SENTENCE_BOUNDARY = re.compile(r"""(?<=[.!?…])["'“”»«)]*\s+(?=[A-ZÄÖÜÁÉÍÓÚÑ¡¿"'„»«“(0-9])""")


def count_sentences(text: str) -> int:
    """Zählt Sätze grob, aber stabil genug für die Längenregel der Erklärungen."""
    cleaned = _ABBREVIATIONS.sub(lambda m: m.group(0).replace(".", ""), text.strip())
    if not cleaned:
        return 0
    return len(_SENTENCE_BOUNDARY.split(cleaned))


class Correction(BaseModel):
    original: str = Field(
        description="Die fehlerhafte Stelle oder der fehlerhafte Satz des Lernenden"
    )
    corrected: str = Field(description="Die korrigierte Fassung")
    category: ErrorCategory = Field(description="Fehlerkategorie aus der vorgegebenen Liste")
    explanation: str = Field(
        description=(
            "Auf Deutsch, höchstens zwei Sätze: was falsch war, warum, und wie es richtig heißt"
        )
    )

    @field_validator("original", "corrected", "explanation")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("darf nicht leer sein")
        return value

    @field_validator("explanation")
    @classmethod
    def _explanation_is_short(cls, value: str) -> str:
        if count_sentences(value) > MAX_EXPLANATION_SENTENCES:
            raise ValueError(
                f"Die Erklärung darf höchstens {MAX_EXPLANATION_SENTENCES} Sätze haben"
            )
        if len(value) > MAX_EXPLANATION_CHARS:
            raise ValueError(f"Die Erklärung darf höchstens {MAX_EXPLANATION_CHARS} Zeichen haben")
        return value

    @model_validator(mode="after")
    def _actually_a_correction(self) -> "Correction":
        if self.original.strip() == self.corrected.strip():
            raise ValueError("Original und Korrektur sind identisch")
        return self


class TutorTurn(BaseModel):
    reply: str = Field(description="Antwort des Gesprächspartners auf Spanisch, in der Rolle")
    corrections: list[Correction] = Field(
        description="Korrekturen zur letzten Nachricht des Lernenden, leer wenn fehlerfrei"
    )

    @field_validator("reply")
    @classmethod
    def _reply_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Die Antwort darf nicht leer sein")
        return value

    @field_validator("corrections")
    @classmethod
    def _not_too_many(cls, value: list[Correction]) -> list[Correction]:
        if len(value) > MAX_CORRECTIONS_PER_TURN:
            raise ValueError(f"Höchstens {MAX_CORRECTIONS_PER_TURN} Korrekturen pro Beitrag")
        return value


MAX_KEYWORDS = 3


class Keyword(BaseModel):
    spanish: str = Field(description="Spanisches Wort oder Wendung aus dem Text")
    german: str = Field(description="Deutsche Bedeutung im Kontext des Textes")

    @field_validator("spanish", "german")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("darf nicht leer sein")
        return value


class Translation(BaseModel):
    translation: str = Field(description="Natürliche deutsche Übersetzung des ganzen Textes")
    keywords: list[Keyword] = Field(
        description="Bis zu drei Wörter, die für das Niveau des Lernenden neu sein dürften"
    )

    @field_validator("translation")
    @classmethod
    def _translation_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Die Übersetzung darf nicht leer sein")
        return value

    @field_validator("keywords")
    @classmethod
    def _not_too_many_keywords(cls, value: list[Keyword]) -> list[Keyword]:
        if len(value) > MAX_KEYWORDS:
            raise ValueError(f"Höchstens {MAX_KEYWORDS} Schlüsselwörter")
        return value


# --- Satztrainer (FR-23, FR-25) --------------------------------------------------------------

MAX_DRILL_SENTENCES = 12
MAX_ACCEPTED_ANSWERS = 3
MAX_HINT_CHARS = 160


class DrillSentence(BaseModel):
    spanish: str = Field(description="Der Satz auf Spanisch")
    german: str = Field(description="Derselbe Satz auf Deutsch, natürlich formuliert")
    accepted_answers: list[str] = Field(
        description=(
            "Bis zu drei weitere korrekte Übersetzungen in die Zielsprache, die sich wirklich "
            "unterscheiden (Wortwahl, Satzstellung, mit oder ohne Subjektpronomen)"
        )
    )
    hint: str = Field(
        description=(
            "Hinweis auf Deutsch, ein Satz: benötigte Zeitform oder ein Schlüsselwort. "
            "Verrät nie die ganze Lösung."
        )
    )
    focus: ErrorCategory = Field(description="Grammatischer Schwerpunkt des Satzes")

    @field_validator("spanish", "german", "hint")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("darf nicht leer sein")
        return value

    @field_validator("hint")
    @classmethod
    def _hint_is_short(cls, value: str) -> str:
        if count_sentences(value) > 1 or len(value) > MAX_HINT_CHARS:
            raise ValueError(
                f"Der Hinweis muss ein Satz mit höchstens {MAX_HINT_CHARS} Zeichen sein"
            )
        return value

    @field_validator("accepted_answers")
    @classmethod
    def _few_answers(cls, value: list[str]) -> list[str]:
        cleaned = [a.strip() for a in value if a.strip()]
        if len(cleaned) > MAX_ACCEPTED_ANSWERS:
            raise ValueError(f"Höchstens {MAX_ACCEPTED_ANSWERS} weitere Übersetzungen")
        return cleaned

    @model_validator(mode="after")
    def _hint_does_not_reveal(self) -> "DrillSentence":
        # Guardrail: Der Hinweis darf keine der beiden Satzfassungen vollständig enthalten
        hint = normalize(self.hint)
        if normalize(self.spanish) in hint or normalize(self.german) in hint:
            raise ValueError("Der Hinweis verrät die Lösung")
        return self


class DrillBatch(BaseModel):
    sentences: list[DrillSentence] = Field(description="Die Übungssätze, alle verschieden")

    @field_validator("sentences")
    @classmethod
    def _sensible_count(cls, value: list[DrillSentence]) -> list[DrillSentence]:
        if not value:
            raise ValueError("Es muss mindestens einen Satz geben")
        if len(value) > MAX_DRILL_SENTENCES:
            raise ValueError(f"Höchstens {MAX_DRILL_SENTENCES} Sätze")
        if len({normalize(s.spanish) for s in value}) != len(value):
            raise ValueError("Die Sätze müssen verschieden sein")
        return value


class DrillGrade(BaseModel):
    verdict: Verdict = Field(
        description=(
            "correct: inhaltlich und sprachlich richtig, auch wenn anders als die Musterlösung; "
            "almost: Sinn stimmt, aber kleiner Fehler (Akzent, Artikel, Endung); "
            "wrong: Sinn falsch, falsche Zeitform oder mehrere Fehler"
        )
    )
    corrections: list[Correction] = Field(
        description="Fehler in der Antwort des Lernenden, leer wenn correct"
    )

    @model_validator(mode="after")
    def _corrections_match_verdict(self) -> "DrillGrade":
        if self.verdict is Verdict.CORRECT and self.corrections:
            raise ValueError("Bei 'correct' darf es keine Korrekturen geben")
        if self.verdict is not Verdict.CORRECT and not self.corrections:
            raise ValueError("Bei 'almost' und 'wrong' braucht es mindestens eine Korrektur")
        if len(self.corrections) > MAX_CORRECTIONS_PER_TURN:
            raise ValueError(f"Höchstens {MAX_CORRECTIONS_PER_TURN} Korrekturen")
        return self
