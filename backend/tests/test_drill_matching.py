import pytest

from tutor.domain import Verdict, drill_points
from tutor.drills.matching import matches_known_answer, normalize, sentence_start


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Ayer fui al mercado.", True),
        ("ayer fui al mercado", True),  # Groß- und Kleinschreibung, Satzzeichen egal
        ("  Ayer   fui al mercado!! ", True),
        ("¿Ayer fui al mercado?", True),
        ("Ayer fuí al mercado.", False),  # Akzente zählen
        ("Ayer voy al mercado.", False),
        ("Quisiera un café con leche", True),  # bekannte Variante
        ("Quisiera un cafe con leche", False),
        ("", False),
        ("...", False),
    ],
)
def test_matches_known_answer(answer: str, expected: bool) -> None:
    known = ["Ayer fui al mercado.", "Quisiera un café con leche."]
    assert matches_known_answer(answer, known) is expected


def test_normalize_unifies_composed_characters() -> None:
    # "é" als ein Zeichen und als "e" plus kombinierender Akzent sind gleich
    assert normalize("café") == normalize("café")


@pytest.mark.parametrize(
    ("solution", "expected"),
    [
        ("Ayer fui al mercado con mi madre.", "Ayer fui …"),
        ("Hola amigo", "Hola …"),
        ("Gracias", "…"),  # nie die ganze Lösung
    ],
)
def test_sentence_start(solution: str, expected: str) -> None:
    assert sentence_start(solution) == expected


@pytest.mark.parametrize(
    ("verdict", "hint_level", "points"),
    [
        (Verdict.CORRECT, 0, 1.0),
        (Verdict.CORRECT, 1, 0.75),
        (Verdict.CORRECT, 2, 0.5),
        (Verdict.ALMOST, 0, 0.5),
        (Verdict.WRONG, 0, 0.0),
        (Verdict.CORRECT, 3, 0.0),  # Lösung angezeigt
        (None, 0, 0.0),  # nicht bearbeitet
    ],
)
def test_drill_points(verdict: Verdict | None, hint_level: int, points: float) -> None:
    assert drill_points(verdict, hint_level) == points


@pytest.mark.parametrize("mark", [*map(chr, (0x2039, 0x203A, 0x2013, 0x2014)), "-", "«", "„"])
def test_single_punctuation_marks_are_ignored(mark: str) -> None:
    assert normalize(f"Hola {mark} amigo{mark}") == "hola amigo"
