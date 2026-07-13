"""CLI: run the pipeline.

  cinemaai run --brief examples/brief_orbit.yaml [--mock] [--config config]
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import yaml

from .core.config import Config
from .core.images import GptImageProvider, MockImageProvider
from .core.llm import AnthropicProvider, MockProvider
from .orchestrator.pipeline import CreativePipeline, PipelineHalt


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cinemaai")
    sub = ap.add_subparsers(dest="cmd", required=True)
    runp = sub.add_parser("run", help="run the creative pipeline")
    runp.add_argument("--brief", required=True, help="YAML client brief")
    runp.add_argument("--config", default="config")
    runp.add_argument("--mock", action="store_true",
                      help="use mock providers (offline dry run)")
    args = ap.parse_args(argv)

    config = Config.load(args.config)
    brief = yaml.safe_load(Path(args.brief).read_text())
    slug = brief.get("project", "untitled").lower().replace(" ", "-")
    run_dir = Path(config.get("run.output_dir", "runs")) / f"{slug}-{int(time.time())}"

    if args.mock:
        from tests.fixtures import MOCK_FIXTURES  # reuse test fixtures for dry runs
        llm, images = MockProvider(MOCK_FIXTURES), MockImageProvider()
    else:
        llm = AnthropicProvider()
        provider = config.get("images.provider", "mock")
        images = (MockImageProvider() if provider == "mock"
                  else GptImageProvider(config.get("images.model")))

    pipeline = CreativePipeline(config, llm, images, run_dir)
    try:
        board = pipeline.run(slug, brief)
    except PipelineHalt as halt:
        print(f"\nPIPELINE HALTED: {halt}\nArtifacts so far: {run_dir}")
        return 2
    print(f"\nDone. Storyboard: {run_dir / 'storyboard.md'}")
    print(f"Costs: {run_dir / 'costs.json'} (total £{board.total_cost_gbp:.4f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
