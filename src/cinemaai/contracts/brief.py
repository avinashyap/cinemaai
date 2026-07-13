"""Client Brief contract — the pipeline's single input artifact."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class UploadedDocument(BaseModel):
    """Material the operator supplies. Provenance: UPLOADED_DOCUMENT."""
    name: str
    content: str


class UserSource(BaseModel):
    """A URL or note the operator supplies. Provenance: USER_INPUT."""
    label: str
    url: Optional[str] = None
    note: str = ""


class ClientBrief(BaseModel):
    """Structured intake. Everything the pipeline knows before Research runs."""
    project: str
    client_name: str
    industry: str = ""
    objective: str
    product_or_service: str = ""
    audience_hint: str = ""
    business_goal: str = ""
    known_competitors: list[str] = Field(default_factory=list)
    constraints: dict = Field(default_factory=dict)
    documents: list[UploadedDocument] = Field(default_factory=list)
    sources: list[UserSource] = Field(default_factory=list)

    @property
    def slug(self) -> str:
        """Filesystem- and URL-safe identifier derived from the project name."""
        cleaned = "".join(
            char if char.isalnum() else "-" for char in self.project.lower())
        while "--" in cleaned:
            cleaned = cleaned.replace("--", "-")
        return cleaned.strip("-") or "untitled"
