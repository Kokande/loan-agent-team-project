"""Внешние DTO и проверяемые результаты шагов агента."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InvokeRequest(StrictModel):
    client_id: str | None = Field(default=None, pattern=r"^C-[0-9]{6}$")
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
        "regulation", "clarification", "operator", "customer", "out_of_scope", "greeting",
        "sales", "negative", "restricted", "third_party", "unknown_product",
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


class Usage(StrictModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    complete: bool = True

    def record(self, response):
        if not isinstance(response, dict):
            return False
        stats = response.get("usage")
        if not isinstance(stats, dict):
            stats = {}
        prompt = stats.get("prompt_tokens", response.get("prompt_eval_count"))
        output = stats.get("completion_tokens", response.get("eval_count"))
        if all(type(n) is int and n >= 0 for n in (prompt, output)):
            self.prompt_tokens += prompt
            self.completion_tokens += output
            self.total_tokens += prompt + output
            return True
        return False


class Result(StrictModel):
    usage: Usage = Field(default_factory=Usage)
    dialog: dict = Field(default_factory=dict)
    checks: list[dict] = Field(default_factory=list)
    outcome: Literal["answer", "clarification", "handoff_requested"]
    text: str = Field(min_length=1, max_length=20000)
    citations: list[dict] = Field(default_factory=list)
    evidence: list[dict] = Field(default_factory=list)
    reason: str | None = None
