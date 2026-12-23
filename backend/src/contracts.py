"""Внешние DTO и проверяемые результаты шагов агента."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InvokeRequest(StrictModel):
    session_id: UUID | None = None
    client_chat_id: str = Field(min_length=1, max_length=100, pattern=r"^[\w.-]+$")
    client_message_id: str = Field(min_length=1, max_length=100, pattern=r"^[\w.-]+$")
    text: str = Field(min_length=1, max_length=8000)


class InvokeResponse(StrictModel):
    session_id: UUID
    message_id: UUID
    run_id: UUID | None
    status: str


class Route(StrictModel):
    intent: Literal[
        "regulation", "clarification", "operator", "customer", "out_of_scope", "greeting"
    ]
    query: str = Field(default="", max_length=2000)
    question: str = Field(default="", max_length=1000)


class Claim(StrictModel):
    text: str = Field(min_length=1, max_length=1500)
    evidence_ids: list[str] = Field(min_length=1, max_length=10)


class Draft(StrictModel):
    sufficient: bool
    claims: list[Claim] = Field(default_factory=list, max_length=10)


class Review(StrictModel):
    supported: bool
    reason: str = Field(default="", max_length=1000)


class Result(StrictModel):
    outcome: Literal["answer", "clarification", "handoff_requested"]
    text: str = Field(min_length=1, max_length=20000)
    citations: list[dict] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)
    reason: str | None = None
