"""MVP orchestrator: Brief -> Strategy -> Creative <-> Critique ->
Story Architect -> Image Director -> Image Generation <-> Visual QA ->
Final Storyboard.

Loop guards and thresholds come from config, never constants. Every stage
writes its deliverable to the run directory; the ledger records every call.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..contracts import payloads as P
from ..contracts.envelope import Brief, Constraints, Deliverable, ProjectRef
from ..core.config import Config
from ..core.costs import CostLedger
from ..core.images import ImageProvider
from ..core.llm import LLMProvider
from ..agents.roster import (StrategyAgent, CreativeAgent, CritiqueAgent,
                             StoryArchitectAgent, ImageDirectorAgent,
                             VisualQAAgent)


class PipelineHalt(RuntimeError):
    """Raised when a loop guard exhausts — the human decides next."""


@dataclass
class RunLog:
    events: list[dict] = field(default_factory=list)

    def add(self, stage: str, event: str, detail: str = "") -> None:
        self.events.append({"ts": time.time(), "stage": stage,
                            "event": event, "detail": detail})
        print(f"[{stage}] {event}" + (f" — {detail}" if detail else ""))


class CreativePipeline:
    def __init__(self, config: Config, llm: LLMProvider,
                 images: ImageProvider, run_dir: Path):
        self.config = config
        self.run_dir = run_dir
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = CostLedger(config)
        self.log = RunLog()
        self.images = images
        self.agents = {
            "strategy": StrategyAgent(config, llm, self.ledger),
            "creative": CreativeAgent(config, llm, self.ledger),
            "critique": CritiqueAgent(config, llm, self.ledger),
            "story": StoryArchitectAgent(config, llm, self.ledger),
            "image_director": ImageDirectorAgent(config, llm, self.ledger),
            "visual_qa": VisualQAAgent(config, llm, self.ledger),
        }

    # ------------------------------------------------------------ helpers
    def _brief(self, to: str, project: ProjectRef, objective: str,
               context: dict, gate: str, required: str,
               constraints: Constraints | None = None) -> Brief:
        return Brief(to=to, project=project, objective=objective,
                     context=context, gate=gate, required_output=required,
                     constraints=constraints or Constraints())

    def _save(self, name: str, deliverable: Deliverable) -> None:
        (self.run_dir / f"{name}.json").write_text(
            deliverable.model_dump_json(indent=2))

    # ---------------------------------------------------------------- run
    def run(self, project_slug: str, client_brief: dict) -> P.FinalStoryboard:
        project = ProjectRef(slug=project_slug)
        th, limits = self.config.thresholds, self.config.iteration_limits

        # 1 — STRATEGY -----------------------------------------------------
        self.log.add("strategy", "start")
        d = self.agents["strategy"].run(self._brief(
            "strategy", project,
            objective=client_brief.get("objective", "Develop positioning and creative brief"),
            context={"client_brief": client_brief},
            gate="strategy_gate",
            required="StrategyOutput JSON"))
        strategy = P.StrategyOutput.model_validate(d.output)
        self._save("01_strategy", d)
        self.log.add("strategy", "locked", strategy.positioning.statement[:90])

        # 2 — CREATIVE <-> CRITIQUE loop ------------------------------------
        pass_floor = th["critique_pass"]          # "pass" or "pass_with_notes"
        acceptable = {"pass"} if pass_floor == "pass" else {"pass", "pass_with_notes"}
        max_rev = limits["critique_revisions"]
        findings_ctx: list[dict] = []
        creative: P.CreativeOutput | None = None
        critique: P.CritiqueOutput | None = None

        for attempt in range(max_rev + 1):
            self.log.add("creative", "start", f"attempt {attempt + 1}/{max_rev + 1}")
            d = self.agents["creative"].run(self._brief(
                "creative", project,
                objective="Develop the campaign concept, script, storyboard and visual language",
                context={"creative_brief": strategy.creative_brief.model_dump(),
                         "category_cliches": strategy.category_cliches,
                         "revision_findings": findings_ctx},
                gate="creative_gate",
                required="CreativeOutput JSON",
                constraints=Constraints(
                    scope_refs=[f"min_shots:{th['min_storyboard_shots']}"])))
            creative = P.CreativeOutput.model_validate(d.output)
            self._save(f"02_creative_a{attempt}", d)

            if len(creative.storyboard) < th["min_storyboard_shots"]:
                findings_ctx = [{"criterion": "incomplete", "severity": "structural",
                                 "specific": f"storyboard has {len(creative.storyboard)} shots",
                                 "required_fix": f"minimum {th['min_storyboard_shots']} shots"}]
                self.log.add("creative", "rejected_precheck", "shot count below floor")
                continue

            self.log.add("critique", "start")
            dc = self.agents["critique"].run(self._brief(
                "critique", project,
                objective="Adversarially review the creative concept before the creative gate",
                context={"deliverable": creative.model_dump(by_alias=True),
                         "creative_brief": strategy.creative_brief.model_dump(),
                         "positioning": strategy.positioning.statement},
                gate="creative_gate",
                required="CritiqueOutput JSON"))
            critique = P.CritiqueOutput.model_validate(dc.output)
            self._save(f"03_critique_a{attempt}", dc)

            if critique.recommendation.value in acceptable:
                self.log.add("critique", "verdict", critique.recommendation.value)
                break
            findings_ctx = [f.model_dump() for f in critique.findings
                            if f.severity in ("structural", "significant")]
            self.log.add("critique", "verdict",
                         f"fail — {len(findings_ctx)} blocking findings")
        else:
            raise PipelineHalt(
                f"creative failed critique after {max_rev + 1} attempts — human review required")

        assert creative is not None

        # 3 — STORY ARCHITECT ----------------------------------------------
        self.log.add("story", "start")
        ds = self.agents["story"].run(self._brief(
            "story", project,
            objective="Build the Fable 5 spine, EKG and gap map for the approved concept",
            context={"concept": creative.concept_one_line,
                     "script": creative.script,
                     "emotional_insight": strategy.creative_brief.emotional_insight,
                     "audience": strategy.creative_brief.audience.model_dump()},
            gate="creative_gate",
            required="StoryOutput JSON",
            constraints=Constraints(scope_refs=[
                f"ekg_points:{th['ekg_points']}",
                f"peak_window:{th['ekg_peak_window']}"])))
        story = P.StoryOutput.model_validate(ds.output)
        self._validate_story(story)
        self._save("04_story", ds)
        self.log.add("story", "locked", f"one feeling: {story.one_feeling}")

        # 4 — IMAGE DIRECTOR -------------------------------------------------
        self.log.add("image_director", "start")
        di = self.agents["image_director"].run(self._brief(
            "image_director", project,
            objective="Produce the master style block and per-shot generation prompts",
            context={"storyboard": [s.model_dump() for s in creative.storyboard],
                     "visual_language": creative.visual_language.model_dump(),
                     "concept": creative.concept_one_line},
            gate="pre_spend_gate",
            required="ImageDirectorOutput JSON"))
        imgdir = P.ImageDirectorOutput.model_validate(di.output)
        self._save("05_image_director", di)

        # 5 — GENERATION <-> VISUAL QA loop ----------------------------------
        frames = self._generate_with_qa(project, creative, imgdir)

        # 6 — FINAL STORYBOARD ------------------------------------------------
        beats = ["hook", "want", "wall", "turn", "echo"]
        n = max(len(frames), 1)
        for i, fr in enumerate(frames):
            fr.beat = beats[min(int(i / n * len(beats)), len(beats) - 1)]

        board = P.FinalStoryboard(
            project=project_slug,
            concept_one_line=creative.concept_one_line,
            one_feeling=story.one_feeling,
            positioning=strategy.positioning.statement,
            spine=story.spine,
            frames=frames,
            total_cost_gbp=self.ledger.total_gbp)
        (self.run_dir / "06_final_storyboard.json").write_text(
            board.model_dump_json(indent=2))
        (self.run_dir / "storyboard.md").write_text(render_storyboard(board))
        self.ledger.write(self.run_dir / "costs.json")
        (self.run_dir / "run_log.json").write_text(
            json.dumps(self.log.events, indent=2))
        self.log.add("pipeline", "complete",
                     f"£{self.ledger.total_gbp:.4f} · {len(frames)} frames")
        return board

    # ----------------------------------------------------------- generation
    def _generate_with_qa(self, project: ProjectRef, creative: P.CreativeOutput,
                          imgdir: P.ImageDirectorOutput) -> list[P.StoryboardFrame]:
        limits = self.config.iteration_limits
        min_ratio = self.config.thresholds["qa_min_pass_ratio"]
        img_model = self.config.get("images.model", "gpt-image")
        shots_by_no = {s.shot: s for s in creative.storyboard}
        prompts = {sp.shot: sp for sp in imgdir.shot_prompts}
        frames: list[P.StoryboardFrame] = []

        for shot_no, sp in sorted(prompts.items()):
            attempt, verdict, image_path, fix = 0, "fail", "", ""
            prompt = sp.prompt
            while attempt <= limits["qa_regenerations"]:
                out = self.run_dir / "images" / f"shot_{shot_no:02d}_v{attempt}.png"
                self.log.add("generate", f"shot {shot_no}", f"attempt {attempt + 1}")
                res = self.images.generate(prompt=f"{imgdir.master_style_block}\n{prompt}",
                                           negative=sp.negative, out_path=out)
                self.ledger.record_image("image_director", img_model, 1,
                                         usd_actual=res.usd_actual,
                                         note=f"shot {shot_no} v{attempt}")
                qa = self._qa_shot(project, shot_no, sp, creative, str(res.path))
                passed = sum(1 for c in qa.checks if c.result == "pass")
                applicable = sum(1 for c in qa.checks if c.result != "n_a") or 1
                verdict = "pass" if (qa.verdict == "pass"
                                     and passed / applicable >= min_ratio) else "fail"
                image_path, fix = str(res.path), qa.fix_note
                self.log.add("visual_qa", f"shot {shot_no}", verdict)
                if verdict == "pass":
                    break
                prompt = f"{sp.prompt}\nREVISION: {fix or 'address QA failures'}"
                attempt += 1
            if verdict == "fail":
                self.log.add("visual_qa", f"shot {shot_no}",
                             "ESCALATED — regeneration limit reached, flagged for human review")
            s = shots_by_no.get(shot_no)
            frames.append(P.StoryboardFrame(
                shot=shot_no,
                visual=s.visual if s else sp.prompt[:120],
                camera=s.camera if s else "",
                feeling=s.feeling if s else "",
                prompt=sp.prompt, image_path=image_path, qa_verdict=verdict))
        return frames

    def _qa_shot(self, project: ProjectRef, shot_no: int, sp: P.ShotPrompt,
                 creative: P.CreativeOutput, image_path: str) -> P.ShotQA:
        d = self.agents["visual_qa"].run(self._brief(
            "visual_qa", project,
            objective=f"QA generated image for shot {shot_no} against its contracts",
            context={"shot": shot_no, "image_path": image_path,
                     "prompt": sp.prompt,
                     "visual_language": creative.visual_language.model_dump(),
                     "storyboard_shot": next(
                         (s.model_dump() for s in creative.storyboard
                          if s.shot == shot_no), {})},
            gate="post_generation_gate",
            required="VisualQAOutput JSON"))
        qa_all = P.VisualQAOutput.model_validate(d.output)
        for s in qa_all.shots:
            if s.shot == shot_no:
                return s
        return qa_all.shots[0]

    # ----------------------------------------------------------- validators
    def _validate_story(self, story: P.StoryOutput) -> None:
        th = self.config.thresholds
        if len(story.ekg) != th["ekg_points"]:
            raise PipelineHalt(f"EKG has {len(story.ekg)} points, "
                               f"config requires {th['ekg_points']}")
        lo, hi = th["ekg_peak_window"]
        peak = max(story.ekg, key=lambda p: p.intensity)
        frac = peak.pct_runtime / 100.0
        if not (lo <= frac <= hi):
            raise PipelineHalt(
                f"EKG peak at {peak.pct_runtime}% outside window {lo}-{hi}")


def render_storyboard(board: P.FinalStoryboard) -> str:
    lines = [f"# Final Storyboard — {board.project}", "",
             f"**Concept:** {board.concept_one_line}",
             f"**One Feeling:** {board.one_feeling}",
             f"**Positioning:** {board.positioning}", "",
             "## Spine",
             f"- HOOK — {board.spine.hook}",
             f"- WANT — {board.spine.want}",
             f"- WALL — {board.spine.wall}",
             f"- TURN — {board.spine.turn}",
             f"- ECHO — {board.spine.echo}", "", "## Frames", ""]
    for f in board.frames:
        lines += [f"### Shot {f.shot} · {f.beat.upper()} · QA: {f.qa_verdict}",
                  f"- Visual: {f.visual}",
                  f"- Camera: {f.camera}",
                  f"- Feeling: {f.feeling}",
                  f"- Image: {f.image_path}", ""]
    lines += ["---", f"Total run cost: £{board.total_cost_gbp:.4f}"]
    return "\n".join(lines)
