"""Deterministic fixtures for the Milestone 2 pipeline.

Lists are consumed in order, which lets tests script fail-then-pass loops.
These double as the offline dry-run data used by `cinemaai run` when
providers.reasoning is 'mock'.
"""
from __future__ import annotations

# --------------------------------------------------------------- search data
CANNED_SEARCH = {
    "*": [
        {"title": "CinemaAI — cinematic AI brand films",
         "url": "https://example.com/cinemaai-overview",
         "snippet": "CinemaAI produces cinema-grade brand films using an "
                    "AI-native pipeline for venture-backed technology companies.",
         "published": "2026-05-01"},
        {"title": "State of B2B brand video 2026",
         "url": "https://example.com/b2b-brand-video-2026",
         "snippet": "Series B SaaS marketing leaders report that their brand "
                    "presentation lags their product maturity.",
         "published": "2026-03-11"},
    ]
}
ALLOWED_URLS = {hit["url"] for hit in CANNED_SEARCH["*"]}


def _finding(claim, provenance, url=None, ref=None, confidence="medium"):
    return {"claim": claim, "provenance": provenance, "source_url": url,
            "source_ref": ref, "confidence": confidence}


# ------------------------------------------------------------------ dossiers
DOSSIER_OFFLINE = {
    "company_analysis": "CinemaAI is a boutique AI-native film studio selling "
                        "creative judgment, not generation volume.",
    "product_analysis": "Cinematic brand films produced through an AI pipeline "
                        "with continuity discipline as the differentiator.",
    "market_analysis": "B2B tech brands are outgrowing their visual identity; "
                       "AI video supply is abundant but taste is scarce.",
    "positioning_analysis": "The category frames itself around tools and speed. "
                            "Nobody frames around judgment.",
    "existing_advertising_analysis": "Category advertising is dominated by UI "
                                     "montages and upbeat stock scoring.",
    "competitors": [
        {"name": "Traditional brand film agencies",
         "positioning": "Craft and prestige at enterprise budgets",
         "advertising_pattern": "Showreels of past prestige work",
         "weakness": "Cost and cycle time",
         "findings": [_finding("Traditional agencies quote 8-12 week cycles",
                               "internal_knowledge", confidence="low")]},
        {"name": "Low-cost AI video shops",
         "positioning": "Volume and speed at commodity prices",
         "advertising_pattern": "Before/after generation demos",
         "weakness": "Inconsistency and absence of taste",
         "findings": [_finding("Commodity AI video output shows character drift "
                               "across shots", "internal_knowledge",
                               confidence="medium")]},
    ],
    "audiences": [
        {"segment": "Series B-C SaaS CMOs",
         "demographics": "35-50, US/UK, VC-backed",
         "psychographics": "Status-aware, risk-averse about brand quality",
         "current_beliefs": "AI video looks cheap and inconsistent",
         "unmet_needs": "Premium brand presentation at a startup's clock speed",
         "where_they_are": "LinkedIn, peer networks, board decks"}
    ],
    "emotional_opportunities": [
        {"insight": "Founders fear their company looks smaller than it actually is",
         "tension": "The product is enterprise-grade; the brand still looks seed-stage",
         "why_unexploited": "The category sells tooling speed, not the dignity of "
                            "looking as serious as you are",
         "supporting_findings": [
             _finding("Series B SaaS leaders report brand presentation lagging "
                      "product maturity", "internal_knowledge",
                      confidence="medium")]}
    ],
    "findings": [
        _finding("Positioning thesis is FRAMEWORKS > RENDERS",
                 "user_input", ref="Positioning thesis"),
        _finding("Brand line: generation is cheap, knowing what to keep is the job",
                 "uploaded_document", ref="brand_line.txt"),
        _finding("Target is Series B-C SaaS CMOs", "client_brief",
                 ref="audience_hint"),
    ],
    "open_questions": [
        "External search disabled — competitor claims are unverified",
        "No first-party data on buyer objections",
    ],
    "search_enabled": False,
    "confidence": 0.45,
}

DOSSIER_WITH_SEARCH = {
    **DOSSIER_OFFLINE,
    "search_enabled": True,
    "confidence": 0.78,
    "findings": DOSSIER_OFFLINE["findings"] + [
        _finding("CinemaAI produces cinema-grade brand films via an AI-native "
                 "pipeline", "search_provider",
                 url="https://example.com/cinemaai-overview", confidence="high"),
        _finding("Series B SaaS marketing leaders report brand presentation "
                 "lagging product maturity", "search_provider",
                 url="https://example.com/b2b-brand-video-2026",
                 confidence="high"),
    ],
    "open_questions": ["No first-party data on buyer objections"],
}

DOSSIER_FABRICATED = {
    **DOSSIER_OFFLINE,
    "search_enabled": True,
    "findings": DOSSIER_OFFLINE["findings"] + [
        _finding("CinemaAI raised a $12M Series A in March 2026",
                 "search_provider",
                 url="https://techcrunch.com/2026/03/cinemaai-series-a",  # never returned
                 confidence="high"),
    ],
}

DOSSIER_THIN = {**DOSSIER_OFFLINE, "competitors": [],
                "emotional_opportunities": []}

# ------------------------------------------------------------------ strategy
STRATEGY = {
    "research_findings": [
        {"claim": "The category sells speed; nobody sells judgment",
         "basis": "inference", "source": "dossier positioning_analysis"}],
    "category_cliches": ["UI screenshots floating in space",
                         "generic office b-roll", "upbeat ukulele score",
                         "diverse-team-laughing stock footage",
                         "dashboard zoom transitions"],
    "positioning": {
        "statement": "CinemaAI is the only creative partner that makes a "
                     "venture-backed company look as serious as it actually is.",
        "frame_of_reference": "premium brand film production",
        "defensibility": "AI-native pipeline plus continuity discipline"},
    "campaign_objective_metric": "2 qualified £50K+ discovery calls within 60 days",
    "creative_brief": {
        "business_objective": "Prove AI-native cinema quality to enterprise buyers",
        "audience": {"who": "Series B-C SaaS CMOs",
                     "believes_now": "AI video looks cheap and inconsistent",
                     "must_believe_after": "AI-native production can carry a "
                                           "premium brand"},
        "positioning_verbatim": "Look as serious as you actually are.",
        "emotional_insight": "The fear that your company looks smaller than it is",
        "key_message": "Generation is cheap. Knowing what to keep is the entire job.",
        "format": "hero",
        "success_deliverable": "60s hero film concept, approved through critique"},
    "dossier_dependencies": [
        "emotional_opportunity: founders fear looking smaller than they are",
        "positioning_analysis: category frames on tools, not judgment"],
    "confidence": 0.72,
}

STRATEGY_WEAK = {**STRATEGY, "category_cliches": ["stock footage"]}

# ------------------------------------------------------------------ creative
def _shots(count):
    return [{"shot": i + 1,
             "visual": f"Beat {i + 1}: the director alone on a darkened soundstage",
             "camera": "slow push" if i % 2 == 0 else "locked wide",
             "audio_intent": "low room tone",
             "feeling": "resolve" if i > count // 2 else "doubt"}
            for i in range(count)]


CREATIVE_FAIL = {
    "concept_one_line": "A montage of impressive AI renders with bold captions",
    "concept_rationale": "Shows off the technology",
    "prediction_gap": {"familiar_pattern": "tech showreel",
                       "expectation": "more renders",
                       "break": "even more renders",
                       "brand_reinforcement": "we make renders"},
    "script": "Renders. Captions. Logo.",
    "storyboard": _shots(8),
    "visual_language": {"palette": [{"hex": "#080808", "meaning": "premium dark"}],
                        "light_logic": "chiaroscuro",
                        "aesthetic_tier": "cinematic_realism",
                        "motif": "light through frames",
                        "forbidden": ["ui screenshots"]},
    "prompt_strategy": "one master style block",
    "confidence": 0.4,
}

CREATIVE_PASS = {
    "concept_one_line": "A director walks an empty soundstage that builds itself "
                        "from her decisions — until we realise the crew was never "
                        "missing; it was never needed",
    "concept_rationale": "Dramatises judgment as the product, directly against "
                         "the belief that AI output is cheap; the reveal reframes "
                         "AI from replacement to amplification of taste",
    "prediction_gap": {
        "familiar_pattern": "behind-the-scenes film set documentary",
        "expectation": "the crew will arrive and the shoot will begin",
        "break": "the set assembles itself from the director's spoken choices — "
                 "the film was being made the whole time",
        "brand_reinforcement": "only CinemaAI's discipline makes generation feel "
                               "like direction rather than automation"},
    "script": "Open on an empty soundstage. A director speaks a shot into being...",
    "storyboard": _shots(10),
    "visual_language": {
        "palette": [{"hex": "#080808", "meaning": "the undecided dark"},
                    {"hex": "#C9A84C", "meaning": "a decision landing"}],
        "light_logic": "single motivated source, chiaroscuro",
        "aesthetic_tier": "cinematic_realism",
        "motif": "one lamp switching on per decision",
        "forbidden": ["ui screenshots", "ukulele", "stock laughter"]},
    "prompt_strategy": "master style block plus fixed character block",
    "confidence": 0.86,
}

CREATIVE_SHORT = {**CREATIVE_PASS, "storyboard": _shots(3)}

# ------------------------------------------------------------------ critique
CRITIQUE_FAIL = {
    "recommendation": "fail",
    "findings": [
        {"criterion": "prediction_gap_failure", "severity": "structural",
         "specific": "break: 'even more renders' — the twist is the expectation",
         "why": "no prediction is violated, so attention has no reason to spike",
         "required_fix": "construct a genuine expectation reversal that reframes "
                         "the brand"},
        {"criterion": "generic", "severity": "significant",
         "specific": "concept: 'montage of impressive AI renders'",
         "why": "could be any AI content shop's showreel",
         "required_fix": "root the concept in the human truth from the brief"}],
    "cmo_test_survives": False,
    "cmo_test_reasoning": "A montage does not justify £50K of judgment",
    "confidence": 0.9,
}

CRITIQUE_PASS = {
    "recommendation": "pass_with_notes",
    "findings": [
        {"criterion": "incomplete", "severity": "cosmetic",
         "specific": "script is an opening fragment",
         "why": "sufficient at concept stage",
         "required_fix": "expand voiceover during production"}],
    "cmo_test_survives": True,
    "cmo_test_reasoning": "The concept dramatises the exact fear the buyer holds",
    "confidence": 0.83,
}

# Default dry-run set: creative fails critique once, then passes.
M2_FIXTURES = {
    "research": DOSSIER_OFFLINE,
    "strategy": STRATEGY,
    "creative": [CREATIVE_FAIL, CREATIVE_PASS],
    "critique": [CRITIQUE_FAIL, CRITIQUE_PASS],
}

CLIENT_BRIEF = {
    "project": "Test Project",
    "client_name": "CinemaAI",
    "industry": "AI",
    "objective": "Prove the reasoning pipeline",
    "product_or_service": "Cinematic AI brand films",
    "business_goal": "Two £50K engagements",
    "known_competitors": ["Traditional agencies"],
    "documents": [{"name": "brand_line.txt",
                   "content": "Generation is cheap."}],
    "sources": [{"label": "Thesis", "note": "FRAMEWORKS > RENDERS"}],
}
