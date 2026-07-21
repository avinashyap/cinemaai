"""Cross-language parity: Python Atlas vs the JavaScript engine.

engine.js is what currently ships, so it defines correct. This runs a corpus of
utterances through both orchestrators and diffs every field of the resulting
plan — which specialists engage, who leads, the collaboration edges, the
consulted sources, the confidence values and the synthesized line.

The UI renders those fields directly, so a difference here is a visible
difference on screen. Exit code is non-zero on any mismatch.

    python scripts/verify_atlas_parity.py
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend" / "src"))

from cinemaai.atlas import Atlas  # noqa: E402
from cinemaai.memory import MemoryManager  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


#: Chosen to exercise every routing branch: single-domain, multi-domain,
#: no-signal fallback, every specialist as lead, punctuation, casing, and the
#: keyword edge cases ("$", "k project", "what's due").
CORPUS = [
    # the shipped demo missions
    "We just got a lead from a fintech founder — are they a fit, and how "
    "would we price a launch film?",
    "Plan the launch campaign for our new cinematic brand film.",
    "Turn this treatment into a finished sixty-second spot.",
    "How do we position CinemaAI so we stand out and stay memorable?",
    "Where is the Aurora account in our process, and what’s due next?",
    "Should we take this $30k project, and how would CinemaAI approach it?",
    # single-domain probes
    "qualify this prospect",
    "what should we charge for this package",
    "render the final shot",
    "tighten the story so it lands",
    "when is the next sign-off milestone",
    "grow our linkedin audience",
    # no-signal fallback -> Strategy + Creative
    "hello",
    "",
    "asdfghjkl",
    # Atlas-owned doc must never select a specialist on its own
    "who are we",
    "what is our value",
    # casing and punctuation
    "PRICE THIS PROJECT",
    "Price, this project!",
    # multi-domain stacking
    "we need a cinematic launch film, pricing, and a production pipeline",
    "qualify the lead, position the offer, and schedule the sign-off",
    # keyword edge cases
    "the budget is $50k",
    "k project scope",
    "what's due next",
    # long input
    "We are a Series B fintech and we want to stand out with a memorable "
    "cinematic brand film that we can launch across linkedin and email, "
    "with a clear proposal and a production pipeline we can trust.",
]

_results: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    _results.append((ok, name, detail))
    if not ok:
        print(f"[FAIL] {name}")
        if detail:
            print(f"       {detail}")


def js_plans(corpus: list[str]) -> list[dict]:
    result = subprocess.run(
        ["node", str(ROOT / "scripts" / "dump_js_plans.mjs"),
         json.dumps(corpus)],
        capture_output=True, text=True, encoding="utf-8", cwd=ROOT,
    )
    if result.returncode != 0:
        print("node failed:\n" + result.stderr)
        raise SystemExit(2)
    return json.loads(result.stdout)


def main() -> int:
    print(f"\nComparing {len(CORPUS)} utterances against engine.js\n")

    expected = js_plans(CORPUS)
    atlas = Atlas(MemoryManager(ROOT / ".parity-tmp"))

    for utterance, js in zip(CORPUS, expected):
        py = atlas.orchestrate(utterance)
        label = (utterance[:44] + "…") if len(utterance) > 45 else utterance
        label = label or "<empty>"

        check(f"{label} · engaged", py["engaged"] == js["engaged"],
              f"py={py['engaged']} js={js['engaged']}")
        check(f"{label} · primary", py["primary"] == js["primary"],
              f"py={py['primary']} js={js['primary']}")
        check(f"{label} · domains", py["domains"] == js["domains"],
              f"py={py['domains']} js={js['domains']}")
        check(f"{label} · sources", py["sources"] == js["sources"],
              f"py={py['sources']}\n       js={js['sources']}")
        # Edge order is not semantically meaningful, but the set is.
        check(f"{label} · edges",
              sorted(map(sorted, py["edges"])) == sorted(map(sorted, js["edges"])),
              f"py={py['edges']} js={js['edges']}")
        check(f"{label} · atlas line", py["atlas"] == js["atlas"],
              f"py={py['atlas']!r}\n       js={js['atlas']!r}")

        py_briefs = {str(k): v for k, v in py["briefs"].items()}
        check(f"{label} · brief keys",
              set(py_briefs) == set(js["briefs"]),
              f"py={sorted(py_briefs)} js={sorted(js['briefs'])}")
        for key, js_brief in js["briefs"].items():
            py_brief = py_briefs.get(key)
            if not py_brief:
                continue
            check(f"{label} · brief[{key}] confidence",
                  py_brief["conf"] == js_brief["conf"],
                  f"py={py_brief['conf']} js={js_brief['conf']}")
            check(f"{label} · brief[{key}] output",
                  py_brief["output"] == js_brief["output"])
            check(f"{label} · brief[{key}] reasoning",
                  py_brief["reasoning"] == js_brief["reasoning"])

    import shutil
    shutil.rmtree(ROOT / ".parity-tmp", ignore_errors=True)

    failures = [r for r in _results if not r[0]]
    print("=" * 64)
    print(f"{len(_results) - len(failures)}/{len(_results)} checks passed")
    if failures:
        print(f"\n{len(failures)} MISMATCHES — the Python plan differs from "
              f"what ships today.")
        return 1
    print("Atlas plan parity confirmed: identical to engine.js on every case.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
