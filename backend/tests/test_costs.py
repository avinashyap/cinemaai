"""Cost ledger: pricing maths, actual-vs-estimated, configurable enforcement."""
from __future__ import annotations

import pytest

from cinemaai.core.costs import BudgetExceeded, CostLedger


def test_llm_pricing_maths(config):
    ledger = CostLedger(config)
    entry = ledger.record_llm(agent="strategy", model="claude-opus-4-8",
                              tokens_in=1_000_000, tokens_out=100_000)
    assert entry.usd == pytest.approx(5.0 + 2.5)
    assert entry.gbp == pytest.approx(7.5 * 0.79)
    assert entry.estimated is True


def test_provider_reported_cost_overrides_the_estimate(config):
    ledger = CostLedger(config)
    entry = ledger.record_llm(agent="strategy", model="claude-opus-4-8",
                              tokens_in=1_000_000, tokens_out=100_000,
                              usd_actual=1.23)
    assert entry.usd == 1.23 and entry.estimated is False


def test_search_costs_are_recorded(config):
    ledger = CostLedger(config)
    entry = ledger.record_search(agent="research", provider="tavily", queries=3)
    assert entry.kind == "search"
    assert entry.usd == pytest.approx(3 * 0.008)


def test_budget_warns_but_continues_by_default(config, capsys):
    cfg = config.override("budget.max_run_gbp", 0.001)
    ledger = CostLedger(cfg)
    ledger.record_llm(agent="creative", model="claude-opus-4-8",
                      tokens_in=1_000_000, tokens_out=0)
    assert "WARNING" in capsys.readouterr().out


def test_budget_enforced_when_configured(config):
    cfg = config.override("budget.enforce", True).override("budget.max_run_gbp", 0.001)
    ledger = CostLedger(cfg)
    with pytest.raises(BudgetExceeded):
        ledger.record_llm(agent="creative", model="claude-opus-4-8",
                          tokens_in=1_000_000, tokens_out=0)


def test_report_breaks_down_by_agent_and_kind(config):
    ledger = CostLedger(config)
    ledger.record_llm(agent="research", model="claude-sonnet-4-6",
                      tokens_in=1000, tokens_out=1000)
    ledger.record_search(agent="research", provider="tavily", queries=2)
    report = ledger.report()
    assert report["calls"] == 2
    assert set(report["by_kind"]) == {"llm", "search"}
    assert ledger.total_for("research") == report["total_gbp"]
