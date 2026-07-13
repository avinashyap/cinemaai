"""Cost ledger — every model call recorded; budget enforcement configurable."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .config import Config


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class CostEntry:
    ts: float
    agent: str
    kind: str               # llm | image
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    images: int = 0
    usd: float = 0.0
    gbp: float = 0.0
    note: str = ""


@dataclass
class CostLedger:
    config: Config
    entries: list[CostEntry] = field(default_factory=list)
    warned: bool = False

    # ------------------------------------------------------------------ llm
    def record_llm(self, agent: str, model: str, tokens_in: int, tokens_out: int,
                   note: str = "") -> CostEntry:
        price = self.config.llm_price(model)
        usd = tokens_in / 1e6 * price["input"] + tokens_out / 1e6 * price["output"]
        return self._add(CostEntry(time.time(), agent, "llm", model,
                                   tokens_in, tokens_out, 0, usd,
                                   usd * self.config.budget["usd_to_gbp"], note))

    def record_image(self, agent: str, model: str, images: int,
                     usd_actual: float | None = None, note: str = "") -> CostEntry:
        usd = usd_actual if usd_actual is not None else \
            images * self.config.get("images.est_cost_usd_per_image", 0.0)
        return self._add(CostEntry(time.time(), agent, "image", model,
                                   0, 0, images, usd,
                                   usd * self.config.budget["usd_to_gbp"], note))

    def _add(self, e: CostEntry) -> CostEntry:
        self.entries.append(e)
        self._check_budget()
        return e

    # --------------------------------------------------------------- totals
    @property
    def total_gbp(self) -> float:
        return round(sum(e.gbp for e in self.entries), 6)

    @property
    def total_usd(self) -> float:
        return round(sum(e.usd for e in self.entries), 6)

    def _check_budget(self) -> None:
        b = self.config.budget
        ceiling = b.get("max_run_gbp")
        if not ceiling:
            return
        if self.total_gbp >= ceiling:
            msg = f"budget ceiling reached: £{self.total_gbp:.2f} >= £{ceiling:.2f}"
            if b.get("enforce"):
                raise BudgetExceeded(msg)
            if not self.warned:
                print(f"[budget] WARNING (enforcement off): {msg}")
                self.warned = True
        elif not self.warned and self.total_gbp >= ceiling * b.get("warn_at_fraction", 0.8):
            print(f"[budget] approaching ceiling: £{self.total_gbp:.2f} of £{ceiling:.2f}")
            self.warned = True

    # ---------------------------------------------------------------- report
    def report(self) -> dict:
        by_agent: dict[str, float] = {}
        for e in self.entries:
            by_agent[e.agent] = round(by_agent.get(e.agent, 0.0) + e.gbp, 6)
        return {"total_gbp": self.total_gbp, "total_usd": self.total_usd,
                "calls": len(self.entries), "by_agent": by_agent,
                "entries": [asdict(e) for e in self.entries]}

    def write(self, path: Path) -> None:
        path.write_text(json.dumps(self.report(), indent=2))
