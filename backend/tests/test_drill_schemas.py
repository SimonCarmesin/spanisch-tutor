import pytest
from pydantic import ValidationError

from tests.conftest import make_correction, make_sentence
from tutor.domain import Verdict
from tutor.llm.schemas import DrillBatch, DrillGrade


def test_hint_must_not_reveal_solution() -> None:
    with pytest.raises(ValidationError, match="verrät die Lösung"):
        make_sentence("Ayer fui al mercado.", "Gestern ging ich.", hint="Ayer fui al mercado.")


def test_hint_must_be_one_sentence() -> None:
    with pytest.raises(ValidationError, match="ein Satz"):
        make_sentence(hint="Nimm das Indefinido. Das Verb ist 'ir'.")


def test_batch_rejects_duplicates() -> None:
    with pytest.raises(ValidationError, match="verschieden"):
        DrillBatch(sentences=[make_sentence(), make_sentence()])


def test_grade_correct_without_corrections() -> None:
    with pytest.raises(ValidationError, match="keine Korrekturen"):
        DrillGrade(verdict=Verdict.CORRECT, corrections=[make_correction()])


@pytest.mark.parametrize("verdict", [Verdict.ALMOST, Verdict.WRONG])
def test_grade_wrong_needs_correction(verdict: Verdict) -> None:
    with pytest.raises(ValidationError, match="mindestens eine Korrektur"):
        DrillGrade(verdict=verdict, corrections=[])
