"""Cost ledger — every provider call is recorded; enforcement is configurable."""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .config import Config
from .console import configure_stdio


class BudgetExceeded(RuntimeError):
    """Raised only when `budget.enforce` is true and the ceiling is crossed."""


@dataclass
class CostEntry:
    ts: float
    agent: str
    kind: str                # llm | image | search
    model: str               # or provider name for search
    tokens_in: int = 0
    tokens_out: int = 0
    units: int = 0           # images generated / search queries
    usd: float = 0.0
    gbp: float = 0.0
    estimated: bool = True   # False when the provider reported actual cost
    note: str = ""


@dataclass
class CostLedger:
    """Single source of truth for spend within a run."""
    config: Config
    entries: list[CostEntry] = field(default_factory=list)
    _warned: bool = False

    # ---------------------------------------------------------------- record
    def record_llm(self, *, agent: str, model: str, tokens_in: int,
                   tokens_out: int, usd_actual: float | None = None,
                   note: str = "") -> CostEntry:
        if usd_actual is not None:
            usd, estimated = usd_actual, False
        else:
            price = self.config.llm_price(model)
            usd = (tokens_in / 1e6 * price["input"]
                   + tokens_out / 1e6 * price["output"])
            estimated = True
        return self._add(CostEntry(
            ts=time.time(), agent=agent, kind="llm", model=model,
            tokens_in=tokens_in, tokens_out=tokens_out, units=1,
            usd=usd, gbp=usd * self._rate, estimated=estimated, note=note))

    def record_image(self, *, agent: str, model: str, images: int,
                     usd_actual: float | None = None,
                     note: str = "") -> CostEntry:
        if usd_actual is not None:
            usd, estimated = usd_actual, False
        else:
            usd = images * self.config.get("images.est_cost_usd_per_image", 0.0)
            estimated = True
        return self._add(CostEntry(
            ts=time.time(), agent=agent, kind="image", model=model,
            units=images, usd=usd, gbp=usd * self._rate,
            estimated=estimated, note=note))

    def record_search(self, *, agent: str, provider: str, queries: int,
                      usd_actual: float | None = None,
                      note: str = "") -> CostEntry:
        if usd_actual is not None:
            usd, estimated = usd_actual, False
        else:
            usd = queries * self.config.search_price(provider)
            estimated = True
        return self._add(CostEntry(
            ts=time.time(), agent=agent, kind="search", model=provider,
            units=queries, usd=usd, gbp=usd * self._rate,
            estimated=estimated, note=note))

    # ---------------------------------------------------------------- totals
    @property
    def _rate(self) -> float:
        return self.config.budget.get("usd_to_gbp", 0.79)

    @property
    def total_gbp(self) -> float:
        return round(sum(e.gbp for e in self.entries), 6)

    @property
    def total_usd(self) -> float:
        return round(sum(e.usd for e in self.entries), 6)

    def total_for(self, agent: str) -> float:
        return round(sum(e.gbp for e in self.entries if e.agent == agent), 6)

    # ---------------------------------------------------------------- budget
    def _add(self, entry: CostEntry) -> CostEntry:
        self.entries.append(entry)
        self._check_budget()
        return entry

    def _check_budget(self) -> None:
        budget = self.config.budget
        ceiling = budget.get("max_run_gbp") or 0.0
        if not ceiling:
            return
        total = self.total_gbp
        if total >= ceiling:
            message = (f"budget ceiling reached: £{total:.2f} of £{ceiling:.2f}")
            if budget.get("enforce"):
                raise BudgetExceeded(message)
            if not self._warned:
                configure_stdio()
                print(f"[budget] WARNING (enforcement disabled): {message}")
                self._warned = True
        elif not self._warned and total >= ceiling * budget.get("warn_at_fraction", 0.8):
            configure_stdio()
            print(f"[budget] approaching ceiling: £{total:.2f} of £{ceiling:.2f}")
            self._warned = True

    # ---------------------------------------------------------------- report
    def report(self) -> dict:
        by_agent: dict[str, float] = {}
        by_kind: dict[str, float] = {}
        for entry in self.entries:
            by_agent[entry.agent] = round(by_agent.get(entry.agent, 0.0) + entry.gbp, 6)
            by_kind[entry.kind] = round(by_kind.get(entry.kind, 0.0) + entry.gbp, 6)
        return {"total_gbp": self.total_gbp, "total_usd": self.total_usd,
                "calls": len(self.entries), "by_agent": by_agent,
                "by_kind": by_kind,
                "entries": [asdict(e) for e in self.entries]}

    def to_json(self) -> str:
        return json.dumps(self.report(), indent=2)
