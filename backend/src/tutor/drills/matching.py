"""Schnellpfad der Bewertung (ADR-10): Vergleich mit bekannten Lösungen ohne Modellaufruf.

Bewusst streng: Nur Groß- und Kleinschreibung, Satzzeichen und Leerraum werden ignoriert.
Akzente zählen ("esta" ist nicht "está"), denn sie ändern Bedeutung oder Aussprache.
Alles, was hier nicht exakt passt, bewertet das Modell. Ein falsches "richtig" wäre
schlimmer als ein unnötiger Modellaufruf.
"""

import re
import unicodedata
from collections.abc import Iterable

# Satzzeichen beider Sprachen, auch die umgedrehten spanischen und typografische Anführungszeichen.
# Einfache Winkel-Anführungszeichen und Gedankenstriche stehen als Escapes (eindeutig lesbar).
_PUNCTUATION = re.compile(r"""[.,;:!?¡¿"'“”„«»()\[\]…\-\u2039\u203a\u2013\u2014]""")
_WHITESPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    # NFC vereinheitlicht zusammengesetzte Zeichen: "é" als ein Zeichen oder als "e" + Akzent
    text = unicodedata.normalize("NFC", text).casefold()
    text = _PUNCTUATION.sub(" ", text)
    return _WHITESPACE.sub(" ", text).strip()


def matches_known_answer(answer: str, known_answers: Iterable[str]) -> bool:
    normalized = normalize(answer)
    return bool(normalized) and any(normalized == normalize(k) for k in known_answers)


def sentence_start(solution: str) -> str:
    """Hilfestufe 2 (FR-25): etwa das erste Drittel der Wörter, mindestens eines, nie alle."""
    words = solution.split()
    if len(words) <= 1:
        return "…"
    count = max(1, len(words) // 3)
    return " ".join(words[:count]) + " …"
