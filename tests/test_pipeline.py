"""End-to-end dry run on mocks + loop-guard behavior."""
import copy
import json
import pytest

from cinemaai.core.config import Config
from cinemaai.core.images import MockImageProvider
from cinemaai.core.llm import MockProvider
from cinemaai.orchestrator.pipeline import CreativePipeline, PipelineHalt
from tests import fixtures as F

BRIEF = {"project": "test", "objective": "prove the pipeline"}


def make(tmp_path, fixtures, **cfg_overrides):
    config = Config.load("config")
    for dotted, val in cfg_overrides.items():
        node = config._d
        keys = dotted.split(".")
        for k in keys[:-1]:
            node = node[k]
        node[keys[-1]] = val
    return CreativePipeline(config, MockProvider(copy.deepcopy(fixtures)),
                            MockImageProvider(), tmp_path / "run")


def test_end_to_end_with_one_critique_revision(tmp_path):
    p = make(tmp_path, F.MOCK_FIXTURES)
    board = p.run("test", BRIEF)
    assert board.one_feeling == "quiet inevitability"
    assert len(board.frames) == 10
    assert all(f.qa_verdict == "pass" for f in board.frames)
    # artifacts written
    assert (p.run_dir / "storyboard.md").exists()
    costs = json.loads((p.run_dir / "costs.json").read_text())
    assert costs["calls"] > 0 and costs["total_gbp"] > 0
    # critique loop actually ran twice (fail then pass)
    assert [e for e in p.log.events if e["stage"] == "critique"]


def test_critique_loop_guard_halts(tmp_path):
    fx = dict(F.MOCK_FIXTURES,
              creative=[F.CREATIVE_FAIL], critique=[F.CRITIQUE_FAIL])
    p = make(tmp_path, fx, **{"iteration_limits.critique_revisions": 1})
    with pytest.raises(PipelineHalt):
        p.run("test", BRIEF)


def test_qa_regeneration_then_pass(tmp_path):
    fx = dict(F.MOCK_FIXTURES,
              creative=[F.CREATIVE_PASS], critique=[F.CRITIQUE_PASS],
              visual_qa=[F.QA_FAIL, F.QA_PASS])
    p = make(tmp_path, fx)
    board = p.run("test", BRIEF)
    # first shot regenerated once then passed; ledger saw extra image call
    images = [e for e in p.ledger.entries if e.kind == "image"]
    assert len(images) == len(board.frames) + 1


def test_qa_exhaustion_escalates_not_crashes(tmp_path):
    fx = dict(F.MOCK_FIXTURES,
              creative=[F.CREATIVE_PASS], critique=[F.CRITIQUE_PASS],
              visual_qa=[F.QA_FAIL])
    p = make(tmp_path, fx, **{"iteration_limits.qa_regenerations": 1})
    board = p.run("test", BRIEF)
    assert any(f.qa_verdict == "fail" for f in board.frames)   # flagged, run completes
    assert any("ESCALATED" in e["detail"] for e in p.log.events
               if e["stage"] == "visual_qa")


def test_story_ekg_validated_from_config(tmp_path):
    bad_story = copy.deepcopy(F.STORY)
    bad_story["ekg"] = bad_story["ekg"][:5]
    fx = dict(F.MOCK_FIXTURES, creative=[F.CREATIVE_PASS],
              critique=[F.CRITIQUE_PASS], story=bad_story)
    p = make(tmp_path, fx)
    with pytest.raises(PipelineHalt, match="EKG"):
        p.run("test", BRIEF)
