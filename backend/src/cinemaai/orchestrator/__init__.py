"""Orchestration. Communicates only with abstract providers."""
from .pipeline_m2 import M2Pipeline, PipelineHalt, PipelineResult

__all__ = ["M2Pipeline", "PipelineHalt", "PipelineResult"]
