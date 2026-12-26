"""Настройки backend. Файл .env читает Compose, Python использует окружение."""

import json
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit


def endpoint(value: str, *, local_service: bool = False) -> str:
    value = value.strip().rstrip("/")
    parts = urlsplit(value)
    if (not parts.hostname or parts.scheme not in {"http", "https"}
            or parts.username or parts.password or parts.query or parts.fragment
            or any(char.isspace() for char in value)):
        raise ValueError("Некорректный URL сервиса")
    if (parts.scheme == "http" and not local_service
            and parts.hostname not in {"localhost", "127.0.0.1", "::1"}):
        raise ValueError("Для внешнего сервиса требуется HTTPS")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    api_tokens: dict[str, str] = field(default_factory=dict, repr=False)
    mode: str = "agent"
    llm_provider: str = "ollama"
    llm_url: str = "http://localhost:11434"
    llm_model: str = "qwen2.5:7b"
    llm_key: str = field(default="", repr=False)
    llm_timeout: float = 120
    run_timeout: float = 600
    lease_seconds: int = 45
    poll_seconds: float = 1
    max_attempts: int = 3
    queue_limit: int = 20
    context_turns: int = 8
    top_k: int = 5
    min_score: float | None = None
    handoff_url: str = ""
    handoff_token: str = field(default="", repr=False)

    def __post_init__(self):
        if not self.database_url.strip():
            raise ValueError("Укажите AGENT_DATABASE_URL или RAG_DATABASE_URL")
        if self.mode not in {"agent", "demo", "rag"}:
            raise ValueError("AGENT_MODE должен быть agent, demo или rag")
        if self.llm_provider not in {"ollama", "api", "gigachat"} or not self.llm_model.strip():
            raise ValueError("Нужны провайдер ollama|api|gigachat и модель генерации")
        endpoint(self.llm_url, local_service=self.llm_provider == "ollama")
        if self.llm_url.rstrip("/").endswith(("/api/chat", "/chat/completions")):
            raise ValueError("AGENT_LLM_URL должен быть базовым адресом без конечного маршрута")
        if self.llm_provider == "api" and not self.llm_key.strip():
            raise ValueError("Для API генерации нужен AGENT_LLM_API_KEY")
        if self.handoff_url:
            endpoint(self.handoff_url)
        if any(not secret.isascii() or "\n" in secret or "\r" in secret
               for secret in (self.llm_key, self.handoff_token)):
            raise ValueError("Ключи сервисов должны быть ASCII без переводов строк")
        if not (1 <= self.llm_timeout <= 600 and 1 <= self.run_timeout <= 3600
                and 15 <= self.lease_seconds <= 600 and 0.1 <= self.poll_seconds <= 60
                and 1 <= self.max_attempts <= 10 and 1 <= self.queue_limit <= 1000
                and 1 <= self.context_turns <= 30 and 1 <= self.top_k <= 20):
            raise ValueError("Настройки таймаутов, очереди или лимитов вне допустимого диапазона")
        if self.min_score is not None and not -1 <= self.min_score <= 1:
            raise ValueError("AGENT_MIN_SCORE должен быть в [-1, 1]")
        if not isinstance(self.api_tokens, dict) or any(
            not isinstance(principal, str) or not 1 <= len(principal) <= 100
            or not isinstance(token, str) or len(token) < 24 or token != token.strip()
            or not token.isascii() or any(char.isspace() for char in token)
            or token.lower().startswith(("replace", "your_", "change"))
            for principal, token in self.api_tokens.items()
        ):
            raise ValueError("AGENT_API_TOKENS: субъект → уникальный секрет минимум 24 символа")
        if len(set(self.api_tokens.values())) != len(self.api_tokens):
            raise ValueError("Секреты разных субъектов должны отличаться")

    @classmethod
    def from_env(cls):
        provider = os.getenv("AGENT_LLM_PROVIDER", "ollama")
        score = os.getenv("AGENT_MIN_SCORE", "")
        return cls(
            database_url=os.getenv("AGENT_DATABASE_URL") or os.getenv("RAG_DATABASE_URL", ""),
            api_tokens=json.loads(os.getenv("AGENT_API_TOKENS") or "{}"),
            mode=os.getenv("AGENT_MODE", "agent"),
            llm_provider=provider,
            llm_url=os.getenv("AGENT_LLM_URL", "http://localhost:11434"),
            llm_model=os.getenv("AGENT_LLM_MODEL", "qwen2.5:7b"),
            llm_key=os.getenv("AGENT_LLM_API_KEY", ""),
            llm_timeout=float(os.getenv("AGENT_LLM_TIMEOUT", "120")),
            run_timeout=float(os.getenv("AGENT_RUN_TIMEOUT", "600")),
            lease_seconds=int(os.getenv("AGENT_LEASE_SECONDS", "45")),
            poll_seconds=float(os.getenv("AGENT_POLL_SECONDS", "1")),
            max_attempts=int(os.getenv("AGENT_MAX_ATTEMPTS", "3")),
            queue_limit=int(os.getenv("AGENT_QUEUE_LIMIT", "20")),
            context_turns=int(os.getenv("AGENT_CONTEXT_TURNS", "8")),
            top_k=int(os.getenv("AGENT_TOP_K", "5")),
            min_score=float(score) if score else None,
            handoff_url=os.getenv("AGENT_HANDOFF_URL", ""),
            handoff_token=os.getenv("AGENT_HANDOFF_TOKEN", ""),
        )
