"""Deterministic fixtures for MockProvider. Lists are consumed in order,
letting tests script fail-then-pass loops (critique, visual QA)."""

def _shots(n):
    return [{"shot": i + 1,
             "visual": f"Beat visual {i + 1}: engineer alone with a glowing render farm",
             "camera": "slow push" if i % 2 == 0 else "static wide",
             "audio_intent": "low room tone",
             "feeling": "resolve" if i > n // 2 else "doubt"}
            for i in range(n)]


STRATEGY = {
    "research_findings": [
        {"claim": "Series B SaaS brands outgrow their visual identity before their product",
         "basis": "inference", "source": "category analysis"}],
    "category_cliches": ["UI screenshots floating in space", "generic office b-roll",
                         "upbeat ukulele score", "diverse-team-laughing stock shots",
                         "dashboard zooms"],
    "positioning": {
        "statement": "CinemaAI is the only creative partner that delivers cinema-grade brand films at software speed for venture-backed technology companies.",
        "frame_of_reference": "premium brand film production",
        "defensibility": "AI-native pipeline with continuity discipline"},
    "campaign_objective_metric": "2 qualified £50K+ discovery calls within 60 days",
    "creative_brief": {
        "business_objective": "Prove AI-native cinema quality to enterprise buyers",
        "audience": {"who": "Series B-C SaaS CMOs",
                     "believes_now": "AI video looks cheap and inconsistent",
                     "must_believe_after": "AI-native production can carry a premium brand"},
        "positioning_verbatim": "Cinema-grade brand films at software speed.",
        "emotional_insight": "The fear that your company looks smaller than it actually is",
        "key_message": "Generation is cheap. Knowing what to keep is the entire job.",
        "format": "hero",
        "success_deliverable": "60s hero film storyboard with QA-passed frames"}}

CREATIVE_FAIL = {
    "concept_one_line": "A montage of impressive AI renders with bold captions",
    "concept_rationale": "Shows off the technology",
    "prediction_gap": {"familiar_pattern": "tech showreel", "expectation": "more renders",
                       "break": "even more renders", "brand_reinforcement": "we make renders"},
    "script": "Renders. Captions. Logo.",
    "storyboard": _shots(8),
    "visual_language": {"palette": [{"hex": "#080808", "meaning": "premium dark"}],
                        "light_logic": "chiaroscuro", "aesthetic_tier": "cinematic_realism",
                        "motif": "light through frames", "forbidden": ["ui screenshots"]},
    "prompt_strategy": "one master style block"}

CREATIVE_PASS = {
    "concept_one_line": "A director walks an empty soundstage that builds itself, shot by shot, from her decisions — until we realize the crew was never missing; it was never needed",
    "concept_rationale": "Dramatizes judgment (what to keep) as the product, directly against the 'AI looks cheap' belief; the reveal reframes AI from replacement to amplification of taste",
    "prediction_gap": {
        "familiar_pattern": "behind-the-scenes film set documentary",
        "expectation": "the crew will arrive and the shoot will begin",
        "break": "the set assembles itself from the director's spoken choices — the film was being made the whole time",
        "brand_reinforcement": "only CinemaAI's discipline makes generation feel like direction, not automation"},
    "script": "Open on an empty soundstage. A director speaks a shot into being...",
    "storyboard": _shots(10),
    "visual_language": {"palette": [{"hex": "#080808", "meaning": "the undecided dark"},
                                    {"hex": "#C9A84C", "meaning": "a decision landing"}],
                        "light_logic": "single motivated source, chiaroscuro",
                        "aesthetic_tier": "cinematic_realism",
                        "motif": "light switching on, one lamp per decision",
                        "forbidden": ["ui screenshots", "ukulele", "stock laughter"]},
    "prompt_strategy": "master style block + fixed director character block"}

CRITIQUE_FAIL = {
    "recommendation": "fail",
    "findings": [
        {"criterion": "prediction_gap_failure", "severity": "structural",
         "specific": "break: 'even more renders' — the twist is the expectation",
         "why": "no prediction is violated; attention has no reason to spike",
         "required_fix": "construct a genuine expectation reversal that reframes the brand"},
        {"criterion": "generic", "severity": "significant",
         "specific": "concept: 'montage of impressive AI renders'",
         "why": "could be any AI content shop's showreel",
         "required_fix": "root the concept in the one human truth from the brief"}],
    "cmo_test_survives": False,
    "cmo_test_reasoning": "A montage does not justify £50K of judgment"}

CRITIQUE_PASS = {
    "recommendation": "pass_with_notes",
    "findings": [
        {"criterion": "incomplete", "severity": "cosmetic",
         "specific": "script is an opening fragment",
         "why": "sufficient for storyboard stage",
         "required_fix": "expand VO in production phase"}],
    "cmo_test_survives": True,
    "cmo_test_reasoning": "Concept dramatizes the exact fear the buyer holds"}

STORY = {
    "one_feeling": "quiet inevitability",
    "expect": "a film about tools", "get": "a film about judgment",
    "feel": "this partner sees what I'm afraid of",
    "spine": {
        "hook": "A director calls 'action' on a completely empty soundstage.",
        "want": "She wants the film in her head to exist exactly as she feels it.",
        "wall": "Every conventional path needs a crew, weeks, and budget she doesn't have.",
        "turn": "The stage begins building itself from her spoken decisions — the making was the film.",
        "echo": "She calls 'cut' and the empty stage now holds a finished world; emptiness was capacity."},
    "ekg": [{"pct_runtime": p, "valence": v, "intensity": i, "feeling": f}
            for p, v, i, f in [
                (10, "mixed", 4, "curiosity"), (20, "negative", 5, "unease"),
                (30, "positive", 5, "want"), (40, "negative", 6, "doubt"),
                (50, "negative", 7, "pressure"), (60, "mixed", 7, "suspicion"),
                (70, "positive", 8, "realization"), (80, "positive", 9, "awe"),
                (90, "positive", 7, "settling"), (100, "positive", 6, "quiet inevitability")]],
    "gap_map": [{"gap": "who built the set", "rating": "fillable", "planted_clue": None},
                {"gap": "why the crew never arrives", "rating": "broken",
                 "planted_clue": "call sheet on the wall lists one name"}]}

IMAGE_DIRECTOR = {
    "master_style_block": "Cinematic realism, chiaroscuro single-source lighting, palette #080808 base with #C9A84C accents, 35mm lens feel, fine film grain, no text, no watermark",
    "character_block": "The Director: woman, late 30s, close-cropped hair, charcoal workwear jacket, calm focused expression — identical in every frame",
    "shot_prompts": [
        {"shot": i + 1, "purpose": "hero",
         "prompt": f"Shot {i + 1}: the Director on an empty soundstage as set piece {i + 1} assembles from darkness, single warm key light",
         "negative": "ui screenshots, ukulele, stock laughter, extra fingers, warped text, watermark",
         "continuity_notes": "same jacket, same stage geometry"}
        for i in range(10)],
    "est_images": 10, "est_cost_gbp": 0.5}

QA_PASS = {"shots": [{"shot": 0, "image_path": "", "verdict": "pass",
                      "checks": [{"item": "palette", "result": "pass", "evidence": "dark base, gold key"},
                                 {"item": "subject_match", "result": "pass", "evidence": "director present"},
                                 {"item": "artifacts", "result": "pass", "evidence": "clean"},
                                 {"item": "composition", "result": "pass", "evidence": "matches camera note"},
                                 {"item": "continuity", "result": "pass", "evidence": "wardrobe consistent"}],
                      "fix_note": ""}]}

QA_FAIL = {"shots": [{"shot": 0, "image_path": "", "verdict": "fail",
                      "checks": [{"item": "palette", "result": "fail",
                                  "evidence": "cool blue cast contradicts locked palette"},
                                 {"item": "subject_match", "result": "pass", "evidence": ""},
                                 {"item": "artifacts", "result": "pass", "evidence": ""},
                                 {"item": "composition", "result": "pass", "evidence": ""},
                                 {"item": "continuity", "result": "pass", "evidence": ""}],
                      "fix_note": "enforce warm #C9A84C key light, remove blue grade"}]}

# Happy-path fixture set: critique fails once (forcing one revision), then passes.
MOCK_FIXTURES = {
    "strategy": STRATEGY,
    "creative": [CREATIVE_FAIL, CREATIVE_PASS],
    "critique": [CRITIQUE_FAIL, CRITIQUE_PASS],
    "story": STORY,
    "image_director": IMAGE_DIRECTOR,
    "visual_qa": QA_PASS,
}
