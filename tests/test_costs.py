import pytest
from cinemaai.core.config import Config
from cinemaai.core.costs import CostLedger, BudgetExceeded


def cfg(**budget):
    c = Config.load("config")
    c._d["budget"].update(budget)
    return c


def test_llm_pricing_math():
    led = CostLedger(cfg())
    e = led.record_llm("strategy", "claude-opus-4-8", 1_000_000, 100_000)
    assert e.usd == pytest.approx(5.0 + 2.5)
    assert e.gbp == pytest.approx(7.5 * 0.79)


def test_budget_warn_not_raise_by_default(capsys):
    led = CostLedger(cfg(enforce=False, max_run_gbp=0.001))
    led.record_llm("creative", "claude-opus-4-8", 1_000_000, 0)
    assert "WARNING" in capsys.readouterr().out   # continued, warned


def test_budget_enforced_when_configured():
    led = CostLedger(cfg(enforce=True, max_run_gbp=0.001))
    with pytest.raises(BudgetExceeded):
        led.record_llm("creative", "claude-opus-4-8", 1_000_000, 0)


def test_report_by_agent():
    led = CostLedger(cfg())
    led.record_llm("a", "claude-sonnet-4-6", 1000, 1000)
    led.record_image("b", "gpt-image", 2)
    rep = led.report()
    assert rep["calls"] == 2 and set(rep["by_agent"]) == {"a", "b"}
