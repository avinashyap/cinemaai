"""Command line interface.

    cinemaai run --brief examples/brief_orbit.yaml
    cinemaai run --brief ... --set providers.reasoning=anthropic --set search.provider=tavily
    cinemaai prompts

No vendor is named here: providers are resolved from configuration by the
provider factory.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import yaml

from .contracts.brief import ClientBrief
from .core.config import Config
from .observability.prompts import PromptRegistry
from .orchestrator.pipeline_m2 import M2Pipeline, PipelineHalt
from .providers.factory import build_providers


def _apply_overrides(config: Config, overrides: list[str]) -> Config:
    """--set dotted.key=value (value parsed as YAML: 3, true, none, 0.5)."""
    for item in overrides:
        if "=" not in item:
            raise SystemExit(f"--set expects key=value, got: {item}")
        key, raw = item.split("=", 1)
        config = config.override(key.strip(), yaml.safe_load(raw))
    return config


def _cmd_run(args: argparse.Namespace) -> int:
    config = _apply_overrides(Config.load(args.config), args.set or [])
    brief = ClientBrief.model_validate(yaml.safe_load(Path(args.brief).read_text()))

    run_id = f"{brief.slug}-{int(time.time())}"
    run_dir = Path(config.get("run.output_dir", "runs")) / run_id

    fixtures = None
    if config.get("providers.reasoning") == "mock":
        from tests.fixtures_m2 import M2_FIXTURES     # dry-run data
        fixtures = M2_FIXTURES

    providers = build_providers(config, run_dir=run_dir, mock_fixtures=fixtures)
    pipeline = M2Pipeline(config=config, providers=providers, run_id=run_id)

    try:
        result = pipeline.run(brief)
    except PipelineHalt as halt:
        print(f"\nPIPELINE HALTED\n{halt}\n\nArtifacts preserved in: {run_dir}")
        return 2

    print(f"\nApproved concept: {result.approved_concept.concept.concept_one_line}")
    print(f"Artifacts:        {run_dir / 'artifacts'}")
    print(f"Execution trace:  {run_dir / 'observability' / 'execution_trace.md'}")
    print(f"Total cost:       £{result.ledger.total_gbp:.4f}")
    return 0


def _cmd_prompts(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    registry = PromptRegistry(
        root=config.get("prompts.root"), pinned=config.prompt_versions(),
        default_version=config.get("prompts.default_version"))
    for agent in ("research", "strategy", "creative", "critique"):
        versions = registry.available_versions(agent)
        active = registry.resolve_version(agent) if versions else "—"
        print(f"{agent:16} available: {', '.join(versions) or '—':20} active: {active}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cinemaai")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="execute the reasoning pipeline")
    run_parser.add_argument("--brief", required=True, help="client brief YAML")
    run_parser.add_argument("--config", default="config")
    run_parser.add_argument("--set", action="append", metavar="KEY=VALUE",
                            help="override any config key")
    run_parser.set_defaults(func=_cmd_run)

    prompts_parser = sub.add_parser("prompts", help="show prompt versions")
    prompts_parser.add_argument("--config", default="config")
    prompts_parser.set_defaults(func=_cmd_prompts)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
