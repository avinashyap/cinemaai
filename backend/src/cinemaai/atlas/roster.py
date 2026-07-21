"""The organization: specialists, briefs, knowledge index, voices, stages.

Mirrored from the frontend's specialists.js and engine.js. These constants are
the shared vocabulary between the two orchestrators, so drift between them
would mean the Python Atlas and the JS engine quietly disagree about who owns
what — the exact failure that makes a migration untrustworthy.

`tests/test_atlas_parity.py` parses the JavaScript sources and asserts these
tables still match, so drift fails the build instead of surfacing as a subtly
different agent lighting up in the ring.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Specialist:
    name: str
    role: str
    owner: str
    skill: str
    phenom: str
    ang_deg: int


#: Index = ring agent index in the UI. Order is load-bearing.
SPECIALISTS: list[Specialist] = [
    Specialist("Mercer", "Strategy Director", "Strategy",
               "Marketing Strategy & Positioning", "ribbon", 232),
    Specialist("Ines", "Premium Digital Marketing Director", "Marketing",
               "Premium Digital Marketing Director", "aperture", 168),
    Specialist("Vale", "Agency CEO & Client Success", "Client Success",
               "Agency CEO and Client", "rings", 304),
    Specialist("Koto", "AI Production Supervisor", "Production",
               "AI PRODUCTION SUPERVISOR", "shards", 36),
    Specialist("Orion", "Enterprise Sales & Business Development", "Sales",
               "Enterprise Sales & Business Development", "vortex", 0),
    Specialist("Nova", "Executive Creative Director", "Creative",
               "Executive Creative Director", "arc", 144),
]

OWNER_IDX: dict[str, int] = {s.owner: i for i, s in enumerate(SPECIALISTS)}
OWNER_TO_NAME: dict[str, str] = {s.owner: s.name for s in SPECIALISTS}


@dataclass(frozen=True)
class KnowledgeDoc:
    id: str
    doc: str
    title: str
    owner: str
    priority: int
    keywords: tuple[str, ...]


#: Pointers only — mirrored from CinemaAI_Knowledge_Index.md.
KNOWLEDGE: list[KnowledgeDoc] = [
    KnowledgeDoc("playbook", "CinemaAI_Agency_Playbook.md", "Agency Playbook",
                 "Atlas", 5,
                 ("who are we", "value", "decide", "decision", "precedent",
                  "recommend", "should we", "principle", "approach it")),
    KnowledgeDoc("icp", "CinemaAI_Ideal_Client_Profile.md",
                 "Ideal Client Profile", "Sales", 4,
                 ("lead", "qualify", "prospect", "discovery", "pain", "fit",
                  "good client", "founder", "account")),
    KnowledgeDoc("marketing", "CinemaAI_Marketing_Operating_System.md",
                 "Marketing Operating System", "Strategy", 4,
                 ("market", "grow", "launch", "campaign", "content",
                  "linkedin", "seo", "email", "audience", "funnel", "nurture",
                  "convert")),
    KnowledgeDoc("creative", "CinemaAI_Creative_Standards.md",
                 "Creative Standards", "Creative", 4,
                 ("look", "feel", "cinematic", "concept", "script",
                  "treatment", "visual", "story", "creative", "spot", "film",
                  "aesthetic")),
    KnowledgeDoc("production", "CinemaAI_Production_Pipeline.md",
                 "Production Pipeline", "Production", 4,
                 ("build", "tool", "pipeline", "qc", "generate", "render",
                  "produce", "edit", "finish", "footage", "shot",
                  "deliverable")),
    KnowledgeDoc("services", "CinemaAI_Service_Catalogue.md",
                 "Service Catalogue", "Marketing", 3,
                 ("price", "pricing", "cost", "package", "scope", "quote",
                  "proposal", "sell", "budget", "$", "k project")),
    KnowledgeDoc("engagement", "CinemaAI_Engagement_Workflow.md",
                 "Engagement Workflow", "Client Success", 4,
                 ("meeting", "approval", "cadence", "timeline", "sign-off",
                  "milestone", "process", "status", "where is", "what's due",
                  "next")),
    KnowledgeDoc("prediction", "prediction-gap-framework.md",
                 "Prediction-Gap Framework", "Strategy", 3,
                 ("position", "differentiate", "stand out", "memorable",
                  "attention", "competitive", "frame", "angle")),
]

KNOWLEDGE_BY_ID: dict[str, KnowledgeDoc] = {k.id: k for k in KNOWLEDGE}


@dataclass(frozen=True)
class Brief:
    objective: str
    reasoning: tuple[str, ...]
    output: str
    conf: int


BRIEFS: dict[str, Brief] = {
    "Sales": Brief(
        "Qualify enterprise opportunities and drive them toward close.",
        ("Scoring the account against our ideal-client profile and buyer "
         "psychology.",
         "Building the relationship and business case with the economic "
         "buyer.",
         "Handing the qualified, scoped opportunity to Strategy and Client "
         "Success."),
        "Qualified opportunity + relationship plan.", 88),
    "Strategy": Brief(
        "Frame the play — positioning, growth and launch sequence.",
        ("Mapping the prediction gap to find the memorable angle.",
         "Selecting channels and sequencing the launch.",
         "Aligning positioning with Creative."),
        "Positioning angle + channel & launch plan.", 90),
    "Creative": Brief(
        "Hold every concept to the cinematic standard.",
        ("Pressure-testing the concept against our visual language.",
         "Tightening the story so it lands emotionally.",
         "Briefing Production on the treatment."),
        "Approved creative direction + treatment.", 92),
    "Production": Brief(
        "Build the deliverable through the pipeline with QC.",
        ("Selecting tools and sequencing the pipeline.",
         "Running QC on generation output.",
         "Conforming to Creative’s treatment."),
        "Production plan + QC checklist.", 91),
    "Marketing": Brief(
        "Grow reach and turn attention into qualified pipeline.",
        ("Matching scope to the right package and channel.",
         "Pricing the offer against our commercial standards.",
         "Drafting the growth plan and proposal."),
        "Growth plan + scoped proposal.", 86),
    "Client Success": Brief(
        "Map the client lifecycle and the next deliverables.",
        ("Placing the client on the engagement timeline.",
         "Setting communication cadence and approvals.",
         "Scheduling the next milestone."),
        "Engagement plan + next sign-off.", 90),
}


@dataclass(frozen=True)
class VoiceStyle:
    rate: float
    pitch: float
    persona: str
    volume: float | None = None


#: Thinking styles, not accents. Atlas moderates.
VOICE: dict[str, VoiceStyle] = {
    "Atlas": VoiceStyle(
        1.06, 0.8,
        "a calm, deep-voiced, precise, authoritative AI operating system "
        "directing a world-class organization — cinematic, slightly "
        "synthetic, emotionally restrained and executive, never cartoonish, "
        "never overly emotional, never cheerful-assistant energy, never "
        "customer-support tone", 1),
    "Sales": VoiceStyle(
        0.99, 0.97, "consultative and relationship-driven, direct about value"),
    "Strategy": VoiceStyle(0.94, 0.92, "executive and structured"),
    "Creative": VoiceStyle(1.0, 1.06, "imaginative and visual"),
    "Production": VoiceStyle(0.98, 0.96, "methodical and precise"),
    "Marketing": VoiceStyle(1.02, 1.0, "energetic and growth-minded"),
    "Client Success": VoiceStyle(0.97, 1.0, "human and emotional"),
}

#: Who naturally collaborates with whom.
AFFINITY: list[tuple[str, str]] = [
    ("Sales", "Strategy"), ("Strategy", "Creative"),
    ("Creative", "Production"), ("Marketing", "Client Success"),
    ("Sales", "Marketing"), ("Production", "Client Success"),
    ("Strategy", "Marketing"),
]


@dataclass(frozen=True)
class MissionStage:
    id: str
    label: str
    dept: str | None = None
    dynamic: bool = False


#: The fixed stage pipeline every turn travels through.
MISSION_STAGES: list[MissionStage] = [
    MissionStage("request", "User Request"),
    MissionStage("intent", "Intent Analysis"),
    MissionStage("research", "Research", dynamic=True),
    MissionStage("strategy", "Strategy", dept="Strategy"),
    MissionStage("creative", "Creative", dept="Creative"),
    MissionStage("validate", "Validation", dept="Production"),
    MissionStage("final", "Final Response"),
]

STEP_INDEX: dict[str, int] = {
    "Sleep": -1, "Listening": 0, "Understanding": 1, "Collaborating": 2,
    "Validation": 5, "Response": 6, "Settling": 7,
}

#: Rotating demo missions used only to animate idle visuals.
MISSIONS: list[str] = [
    "We just got a lead from a fintech founder — are they a fit, and how "
    "would we price a launch film?",
    "Plan the launch campaign for our new cinematic brand film.",
    "Turn this treatment into a finished sixty-second spot.",
    "How do we position CinemaAI so we stand out and stay memorable?",
    "Where is the Aurora account in our process, and what’s due next?",
    "Should we take this $30k project, and how would CinemaAI approach it?",
]
