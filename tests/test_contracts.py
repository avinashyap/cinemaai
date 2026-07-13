"""Contracts stay frozen: fixtures must validate against payload schemas."""
from cinemaai.contracts import payloads as P
from tests import fixtures as F


def test_strategy_roundtrip():
    s = P.StrategyOutput.model_validate(F.STRATEGY)
    assert "CinemaAI" in s.positioning.statement
    assert len(s.category_cliches) >= 5


def test_creative_roundtrip_alias():
    c = P.CreativeOutput.model_validate(F.CREATIVE_PASS)
    dumped = c.model_dump(by_alias=True)
    assert "break" in dumped["prediction_gap"]          # alias survives round-trip
    assert P.CreativeOutput.model_validate(dumped)


def test_story_spine_validation():
    s = P.StoryOutput.model_validate(F.STORY)
    assert s.spine.turn
    bad = dict(F.STORY, spine=dict(F.STORY["spine"], turn="  "))
    import pytest
    with pytest.raises(Exception):
        P.StoryOutput.model_validate(bad)


def test_critique_and_qa():
    assert P.CritiqueOutput.model_validate(F.CRITIQUE_FAIL).recommendation.value == "fail"
    qa = P.VisualQAOutput.model_validate(F.QA_FAIL)
    assert qa.shots[0].verdict == "fail"
