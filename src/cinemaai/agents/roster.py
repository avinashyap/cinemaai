"""The six MVP agents. Each is the base runtime + a payload contract +
a prompt template in prompts/<name>.md. Domain behavior lives in the
prompts (editable without code changes); code owns only validation."""
from __future__ import annotations

from ..contracts import payloads as P
from .base import Agent


class StrategyAgent(Agent):
    name = "strategy"
    payload_model = P.StrategyOutput


class CreativeAgent(Agent):
    name = "creative"
    payload_model = P.CreativeOutput


class CritiqueAgent(Agent):
    name = "critique"
    payload_model = P.CritiqueOutput


class StoryArchitectAgent(Agent):
    name = "story"
    payload_model = P.StoryOutput


class ImageDirectorAgent(Agent):
    name = "image_director"
    payload_model = P.ImageDirectorOutput


class VisualQAAgent(Agent):
    name = "visual_qa"
    payload_model = P.VisualQAOutput


ROSTER = {a.name: a for a in
          (StrategyAgent, CreativeAgent, CritiqueAgent,
           StoryArchitectAgent, ImageDirectorAgent, VisualQAAgent)}
