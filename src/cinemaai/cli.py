"""Command line interface.

    cinemaai run      --brief examples/brief_orbit.yaml
    cinemaai validate --briefs examples/live --set providers.reasoning=anthropic
    cinemaai prompts
    cinemaai knowledge
    cinemaai cache --stats | --clear | --purge

No vendor is named here: providers are resolved from configuration by the
provider factory.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import yaml

from .contracts.brief import ClientBrief
from .core.config import Config
from .core.console import configure_stdio
from .observability.knowledge import KnowledgeRegistry
from .observability.prompts import PromptRegistry
from .orchestrator.pipeline_m2 import M2Pipeline, PipelineHalt
from .providers.factory import build_providers
from .validation.runner import ValidationRunner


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
    brief = ClientBrief.model_validate(yaml.safe_load(Path(args.brief).read_text(encoding="utf-8")))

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


def _cmd_validate(args: argparse.Namespace) -> int:
    """Run multiple real briefs and produce the validation report."""
    config = _apply_overrides(Config.load(args.config), args.set or [])

    briefs = sorted(Path(args.briefs).glob("*.yaml")) if Path(args.briefs).is_dir() \
        else [Path(args.briefs)]
    if not briefs:
        raise SystemExit(f"no .yaml briefs found in {args.briefs}")

    output = Path(args.out or f"validation/{time.strftime('%Y%m%d-%H%M%S')}")
    provider = config.get("providers.reasoning")

    print(f"Validating {len(briefs)} brief(s)")
    print(f"  reasoning provider : {provider}")
    print(f"  search provider    : {config.get('search.provider')}")
    print(f"  output             : {output}")
    if provider == "mock":
        print("\n  WARNING: reasoning provider is 'mock'. This validates the "
              "MACHINERY,\n           not the prompts. For live validation:\n"
              "           --set providers.reasoning=anthropic\n")

    fixtures = None
    if provider == "mock":
        from tests.fixtures_m2 import M2_FIXTURES
        fixtures = M2_FIXTURES

    runner = ValidationRunner(config=config, output_dir=output,
                              mock_fixtures=fixtures)
    report = runner.run(briefs)

    print(f"\n{'=' * 62}")
    print(f"OVERALL: {'PASS' if report.overall_pass else 'FAIL'} — "
          f"{report.passed}/{report.total} briefs completed")
    print(f"Total cost: £{report.total_cost_gbp:.4f}")
    critique = report.critique_summary()
    if critique:
        print(f"First-pass approval: {critique['first_pass_approval_rate']:.0%} · "
              f"mean score {critique['mean_score']}/10")
    print(f"\nReport: {output / 'validation_report.md'}")
    print(f"        {output / 'validation_report.json'}")
    print("\nRecommendations:")
    for note in report.recommendations():
        print(f"  - {note}")
    return 0 if report.overall_pass else 3


def _cmd_knowledge(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    registry = KnowledgeRegistry(config.get("knowledge.root", "knowledge"),
                                 pinned=config.get("knowledge.versions", {}) or {})
    for doc_id in registry.available():
        document = registry.load(doc_id)
        print(f"{doc_id:24} {document.version:6} "
              f"{document.line_count:5} lines  hash {document.content_hash}")
    return 0


def _cmd_cache(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    root = Path(config.get("run.output_dir", "runs")).parent / "runs" / "_search_cache"
    if not root.exists():
        print("no cache directory yet")
        return 0
    entries = list(root.rglob("*.json"))
    if args.clear:
        for entry in entries:
            entry.unlink()
        print(f"cleared {len(entries)} cache entries")
        return 0
    ttl = config.get("search.cache.ttl_seconds", 0)
    stale = 0
    if ttl:
        now = time.time()
        for entry in entries:
            try:
                cached_at = json.loads(entry.read_text(encoding="utf-8")).get("cached_at", 0)
            except (ValueError, OSError):
                continue
            if now - cached_at > ttl:
                stale += 1
                if args.purge:
                    entry.unlink()
    print(f"cache entries : {len(entries)}")
    print(f"ttl_seconds   : {ttl or 'never expires'}")
    print(f"stale entries : {stale}" + (" (purged)" if args.purge else ""))
    return 0


def _cmd_prompts(args: argparse.Namespace) -> int:
    config = Config.load(args.config)
    registry = PromptRegistry(
        root=config.get("prompts.root"), pinned=config.prompt_versions(),
        default_version=config.get("prompts.default_version"))
    for agent in ("research_plan", "research_assess", "research", "strategy",
                  "creative", "critique"):
        versions = registry.available_versions(agent)
        active = registry.resolve_version(agent) if versions else "—"
        print(f"{agent:16} available: {', '.join(versions) or '—':20} active: {active}")
    return 0


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to a legacy code page that cannot encode the
    # characters we print. Make the streams safe before anything writes.
    configure_stdio()

    parser = argparse.ArgumentParser(prog="cinemaai")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="execute the reasoning pipeline")
    run_parser.add_argument("--brief", required=True, help="client brief YAML")
    run_parser.add_argument("--config", default="config")
    run_parser.add_argument("--set", action="append", metavar="KEY=VALUE",
                            help="override any config key")
    run_parser.set_defaults(func=_cmd_run)

    validate_parser = sub.add_parser(
        "validate", help="run real briefs and produce a validation report")
    validate_parser.add_argument("--briefs", required=True,
                                 help="directory of .yaml briefs, or one file")
    validate_parser.add_argument("--out", default=None,
                                 help="report directory (default: validation/<ts>)")
    validate_parser.add_argument("--config", default="config")
    validate_parser.add_argument("--set", action="append", metavar="KEY=VALUE")
    validate_parser.set_defaults(func=_cmd_validate)

    prompts_parser = sub.add_parser("prompts", help="show prompt versions")
    prompts_parser.add_argument("--config", default="config")
    prompts_parser.set_defaults(func=_cmd_prompts)

    knowledge_parser = sub.add_parser("knowledge", help="show knowledge versions")
    knowledge_parser.add_argument("--config", default="config")
    knowledge_parser.set_defaults(func=_cmd_knowledge)

    cache_parser = sub.add_parser("cache", help="inspect or manage the search cache")
    cache_parser.add_argument("--config", default="config")
    cache_parser.add_argument("--clear", action="store_true",
                              help="delete every cache entry")
    cache_parser.add_argument("--purge", action="store_true",
                              help="delete only entries past their TTL")
    cache_parser.set_defaults(func=_cmd_cache)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
