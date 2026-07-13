"""Frozen contracts, including the anti-fabrication guarantee."""
from __future__ import annotations

import pytest
from pydantic import ValidationError

from cinemaai.agents.roster import ResearchAgent
from cinemaai.contracts import payloads as P
from cinemaai.contracts.research import (Provenance, ResearchDossier,
                                         ResearchFinding)
from tests import fixtures_m2 as F


def test_search_provenance_requires_a_url():
    with pytest.raises(ValidationError, match="fabricated citations are forbidden"):
        ResearchFinding(claim="X raised $12M",
                        provenance=Provenance.SEARCH_PROVIDER)


def test_internal_knowledge_may_not_carry_a_url():
    with pytest.raises(ValidationError, match="must not carry a source_url"):
        ResearchFinding(claim="X is a company",
                        provenance=Provenance.INTERNAL_KNOWLEDGE,
                        source_url="https://example.com/invented")


def test_all_five_provenance_values_are_accepted():
    for provenance in Provenance:
        url = ("https://example.com/x"
               if provenance is Provenance.SEARCH_PROVIDER else None)
        finding = ResearchFinding(claim="c", provenance=provenance, source_url=url)
        assert finding.provenance is provenance


def test_citation_guard_rejects_urls_search_never_returned():
    dossier = ResearchDossier.model_validate(F.DOSSIER_FABRICATED)
    violations = ResearchAgent.validate_citations(dossier, F.ALLOWED_URLS)
    assert len(violations) == 1
    assert "techcrunch.com" in violations[0]


def test_citation_guard_passes_a_clean_dossier():
    dossier = ResearchDossier.model_validate(F.DOSSIER_WITH_SEARCH)
    assert ResearchAgent.validate_citations(dossier, F.ALLOWED_URLS) == []


def test_dossier_provenance_counts():
    dossier = ResearchDossier.model_validate(F.DOSSIER_OFFLINE)
    counts = dossier.provenance_counts()
    assert counts["client_brief"] == 1
    assert counts["uploaded_document"] == 1
    assert counts["user_input"] == 1
    assert "search_provider" not in counts        # search was disabled


def test_confidence_is_bounded():
    with pytest.raises(ValidationError):
        ResearchDossier.model_validate({**F.DOSSIER_OFFLINE, "confidence": 1.4})


def test_strategy_and_creative_round_trip():
    strategy = P.StrategyOutput.model_validate(F.STRATEGY)
    assert strategy.dossier_dependencies
    creative = P.CreativeOutput.model_validate(F.CREATIVE_PASS)
    dumped = creative.model_dump(by_alias=True)
    assert "break" in dumped["prediction_gap"]      # alias survives round trip
    assert P.CreativeOutput.model_validate(dumped)


def test_critique_blocking_findings_excludes_cosmetic():
    critique = P.CritiqueOutput.model_validate(F.CRITIQUE_PASS)
    assert critique.findings and critique.blocking_findings == []
    failed = P.CritiqueOutput.model_validate(F.CRITIQUE_FAIL)
    assert len(failed.blocking_findings) == 2
