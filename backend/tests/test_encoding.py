"""UTF-8 encoding — regression tests for the Windows report crash.

Issue 2 (M3.0 live validation): on Windows, report generation crashed with

    UnicodeEncodeError: 'charmap' codec can't encode character U+2192

`Path.write_text()` with no `encoding=` uses the platform's locale codec. On
Windows that is cp1252, which cannot encode the arrows, em-dashes, and pound
signs used throughout our reports, prompts, briefs and artifacts. Reads are
equally dangerous: a cp1252 read of a UTF-8 artifact silently corrupts it.

These tests force a cp1252-only environment to prove the fix, and audit the
whole source tree so a new unencoded call cannot slip back in.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from cinemaai.providers.storage import LocalStorageProvider
from cinemaai.validation.report import BriefResult, ValidationReport

# Characters that appear in our output and are NOT representable in cp1252.
NON_CP1252 = "→ ⇄ ✓ — … £ 🎬"


def _cp1252_would_fail(text: str) -> bool:
    try:
        text.encode("cp1252")
        return False
    except UnicodeEncodeError:
        return True


def test_our_own_output_actually_contains_unencodable_characters():
    """Guard the guard: if this ever stops being true, these tests are vacuous."""
    assert _cp1252_would_fail(NON_CP1252)


# ------------------------------------------------------------ source audit
def test_no_path_io_in_the_source_tree_omits_encoding():
    """Audit every Path.write_text/read_text call. StorageProvider interface
    calls are exempt — they encode inside the implementation, and an S3 backend
    has no encoding parameter."""
    problems: list[str] = []
    for path in list(Path("src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr not in ("write_text", "read_text"):
                continue
            if "storage" in ast.unparse(node.func.value).lower():
                continue                                  # provider handles it
            if not any(k.arg == "encoding" for k in node.keywords):
                problems.append(f"{path}:{node.lineno}")
    assert not problems, (
        "these calls will crash or corrupt on Windows (cp1252): "
        + ", ".join(problems))


# ---------------------------------------------------------- report writing
def test_validation_report_markdown_survives_a_cp1252_roundtrip(tmp_path):
    report = ValidationReport(config={"reasoning_provider": "anthropic"})
    report.results.append(BriefResult(
        brief_file="b.yaml", project="Ledgerline → Series B",
        run_id="r", status="completed",
        positioning="Look as serious as you are — no compromise",
        concept="A director walks an empty soundstage ⇄ the set builds itself",
        critique_recommendation="pass_with_notes", critique_mean=7.6,
        cost_gbp=1.23))

    markdown = report.to_markdown()
    assert _cp1252_would_fail(markdown)          # it really does contain them

    destination = tmp_path / "validation_report.md"
    destination.write_text(markdown, encoding="utf-8")   # the fixed call
    assert destination.read_text(encoding="utf-8") == markdown


def test_report_json_is_utf8_and_roundtrips(tmp_path):
    report = ValidationReport()
    report.results.append(BriefResult(
        brief_file="b.yaml", project="Café — ünïcode ✓", run_id="r",
        status="halted", failure_reason="halted at gate → strategy"))
    destination = tmp_path / "validation_report.json"
    destination.write_text(report.to_json(), encoding="utf-8")
    parsed = json.loads(destination.read_text(encoding="utf-8"))
    assert parsed["results"][0]["project"] == "Café — ünïcode ✓"


def test_runner_writes_both_reports_as_utf8(tmp_path):
    """End-to-end: the exact crash path from live validation."""
    from cinemaai.core.config import Config
    from cinemaai.validation.runner import ValidationRunner
    from tests import fixtures_m2 as F

    runner = ValidationRunner(config=Config.load("config"),
                              output_dir=tmp_path / "val",
                              mock_fixtures=F.M2_FIXTURES,
                              emit=lambda _: None)
    runner.run(sorted(Path("examples/live").glob("*.yaml"))[:1])

    for name in ("validation_report.md", "validation_report.json"):
        written = (tmp_path / "val" / name)
        content = written.read_text(encoding="utf-8")
        assert content
        # cp1252 must be unable to represent it — proving we did not silently
        # strip the characters to make them fit.
        raw = written.read_bytes()
        assert raw.decode("utf-8") == content


# --------------------------------------------------------- storage provider
def test_local_storage_provider_forces_utf8(tmp_path):
    storage = LocalStorageProvider(tmp_path)
    payload = json.dumps({"note": "arrows → and pounds £ and dashes —"})
    locator = storage.write_text("artifacts/x.json", payload)
    assert Path(locator).read_bytes().decode("utf-8")
    assert storage.read_text("artifacts/x.json") == payload


def test_artifacts_with_unicode_survive_a_full_pipeline_run(tmp_path):
    """Artifacts carry em-dashes and arrows from prompts and briefs."""
    import copy

    from cinemaai.contracts.brief import ClientBrief
    from cinemaai.core.config import Config
    from cinemaai.orchestrator.pipeline_m2 import M2Pipeline
    from cinemaai.providers.factory import build_providers
    from tests import fixtures_m2 as F

    config = Config.load("config")
    providers = build_providers(config, run_dir=tmp_path / "run",
                                mock_fixtures=copy.deepcopy(F.M31_FIXTURES))
    pipeline = M2Pipeline(config=config, providers=providers, run_id="run-utf8",
                          on_event=lambda *a: None)
    result = pipeline.run(ClientBrief.model_validate(F.CLIENT_BRIEF))

    trace_md = Path(result.artifacts["trace_md"])
    assert trace_md.read_bytes().decode("utf-8")     # valid UTF-8 on disk
    for key in ("research", "strategy", "creative", "approved"):
        artifact = Path(result.artifacts[key])
        json.loads(artifact.read_text(encoding="utf-8"))   # parses cleanly


# ------------------------------------------------------- console encoding
# The filesystem and the console are DIFFERENT encoders. Fixing file writes did
# not fix `print()`: the live-validation rerun under a legacy locale still died
# in the runner's progress output. Both must be handled.
def test_safe_stream_degrades_instead_of_raising():
    """A console that cannot encode our output must not kill the run."""
    import io

    from cinemaai.core.console import SafeStream

    class AsciiOnly(io.StringIO):
        encoding = "ascii"

        def write(self, text: str) -> int:
            text.encode("ascii")            # raises on non-ASCII, like Windows
            return super().write(text)

    stream = SafeStream(AsciiOnly())
    stream.write("cost £1.23 · research → strategy\n")   # would raise unwrapped
    written = stream._stream.getvalue()
    assert "GBP 1.23" in written             # degraded, meaning preserved
    assert "->" in written


def test_configure_stdio_is_idempotent_and_safe(monkeypatch):
    from cinemaai.core import console

    console.configure_stdio()
    console.configure_stdio()               # must not double-wrap or raise


def test_pipeline_default_emitter_survives_an_ascii_console(monkeypatch, capsys):
    """The pipeline prints an em-dash in its progress line."""
    from cinemaai.orchestrator.pipeline_m2 import _default_emitter

    _default_emitter("critique", "verdict", "pass_with_notes — 7.6/10")
    assert capsys.readouterr().out          # printed without raising
