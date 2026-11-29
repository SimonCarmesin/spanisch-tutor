import random

import pytest
from fsrs import Rating

from tutor.domain import CefrLevel, ErrorCategory, Verdict
from tutor.drills.catalog import topics_for
from tutor.drills.planning import (
    MAX_SAME_TOPIC,
    MIN_TOPIC_WEIGHT,
    TopicStats,
    mastery,
    pick_topics,
    rating_for,
    repeat_exactly_next,
    topic_weights,
)

C = ErrorCategory


def test_unknown_topic_has_medium_mastery() -> None:
    assert mastery(TopicStats()) == pytest.approx(0.5)


def test_mastery_rises_with_success_and_falls_with_errors() -> None:
    good = mastery(TopicStats(items=6, points=6))
    bad = mastery(TopicStats(items=6, points=0))
    assert good > 0.8
    assert bad < 0.2


def test_conversation_errors_lower_mastery_but_weaker_than_drill_failures() -> None:
    base = TopicStats(items=4, points=4)
    with_conversation = TopicStats(items=4, points=4, conversation_errors=2)
    with_drill_failures = TopicStats(items=6, points=4)
    assert mastery(with_conversation) < mastery(base)
    assert mastery(with_conversation) > mastery(with_drill_failures)


def test_weak_topics_weigh_more_but_mastered_topics_never_vanish() -> None:
    weights = topic_weights(
        [C.SER_ESTAR, C.PRESENTE],
        {
            C.SER_ESTAR: TopicStats(items=10, points=1),
            C.PRESENTE: TopicStats(items=50, points=50),
        },
    )
    assert weights[C.SER_ESTAR] > 3 * weights[C.PRESENTE]
    assert weights[C.PRESENTE] >= MIN_TOPIC_WEIGHT


def test_pick_topics_respects_count_and_cap() -> None:
    weights = {C.SER_ESTAR: 10.0, C.PRESENTE: 0.1, C.VOCABULARIO: 0.1, C.FUTURO: 0.1}
    picked = pick_topics(weights, 6, random.Random(1))
    assert len(picked) == 6
    assert picked.count(C.SER_ESTAR) == MAX_SAME_TOPIC


def test_pick_topics_prefers_weak_topics_statistically() -> None:
    weights = {C.SER_ESTAR: 1.0, C.PRESENTE: MIN_TOPIC_WEIGHT}
    rng = random.Random(42)
    firsts = [pick_topics(weights, 1, rng)[0] for _ in range(2000)]
    share = firsts.count(C.PRESENTE) / len(firsts)
    assert 0.05 < share < 0.25  # selten, aber nicht nie


def test_pick_topics_stops_when_catalog_is_exhausted() -> None:
    assert len(pick_topics({C.PRESENTE: 1.0}, 5, random.Random(0))) == MAX_SAME_TOPIC


@pytest.mark.parametrize(
    ("verdict", "hint_level", "attempts", "expected"),
    [
        (Verdict.CORRECT, 0, 1, Rating.Good),
        (Verdict.CORRECT, 1, 1, Rating.Hard),
        (Verdict.CORRECT, 0, 2, Rating.Hard),
        (Verdict.ALMOST, 0, 1, Rating.Hard),
        (Verdict.WRONG, 0, 3, Rating.Again),
        (None, 3, 0, Rating.Again),
        (Verdict.CORRECT, 3, 1, Rating.Again),
    ],
)
def test_rating_for(
    verdict: Verdict | None, hint_level: int, attempts: int, expected: Rating
) -> None:
    assert rating_for(verdict, hint_level, attempts) is expected


def test_exact_repeat_only_after_failure() -> None:
    assert repeat_exactly_next(Rating.Again)
    assert not repeat_exactly_next(Rating.Hard)
    assert not repeat_exactly_next(Rating.Good)


def test_catalog_grows_with_level_and_excludes_catch_all() -> None:
    a1, a2, b1 = (set(topics_for(level)) for level in (CefrLevel.A1, CefrLevel.A2, CefrLevel.B1))
    assert a1 < a2 < b1
    assert C.SUBJUNTIVO not in a1
    assert C.OTRO not in b1
    assert set(topics_for(CefrLevel.C2)) == b1
