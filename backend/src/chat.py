"""HTTP-адаптер чата и очередь для одного процесса FastAPI."""

import asyncio
import logging
import os
from collections import deque
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from pydantic import BaseModel, Field, StringConstraints

from .rag.config import create_rag
from .rag.service import RAGService

logger = logging.getLogger(__name__)
Status = Literal["queued", "processing", "completed", "failed", "escalated"]


class ChatMessage(BaseModel):
    session_id: UUID
    client_message_id: UUID
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Source(BaseModel):
    title: str
    page: int | None = None
    chunk_id: str
    excerpt: str | None = None


class Answer(BaseModel):
    text: str
    sources: list[Source] = Field(default_factory=list)


class Result(BaseModel):
    request_id: UUID
    status: Status
    answer: Answer | None = None
    error: str | None = None


@dataclass
class Session:
    pending: deque[tuple[ChatMessage, Result]] = field(default_factory=deque)
    by_message: dict[UUID, tuple[ChatMessage, Result]] = field(default_factory=dict)
    by_request: dict[UUID, Result] = field(default_factory=dict)
    worker: asyncio.Task[None] | None = None


async def answer_for(message: ChatMessage, rag: RAGService | None) -> tuple[Status, Answer]:
    """Точка подключения командного агента с контекстом по session_id."""
    question = message.message.casefold()
    if rag is None:
        await asyncio.sleep(1.8)

    if "оператор" in question or "сотрудник" in question:
        return "escalated", Answer(text="Для этого запроса нужна помощь оператора.")

    if rag is not None:
        matches = await asyncio.to_thread(rag.retrieve, message.message, top_k=3)
        if not matches:
            return "escalated", Answer(text="В индексе нет фрагментов для этого запроса.")
        return "completed", Answer(
            text="Вот фрагменты, которые поиск нашёл в загруженных документах.",
            sources=[
                Source(
                    title=match.title,
                    page=match.page,
                    chunk_id=f"{match.source}:{match.chunk_index}",
                    excerpt=match.text,
                )
                for match in matches
            ],
        )

    if "документ" in question:
        return "completed", Answer(
            text=(
                "Для подготовки заявки в учебном примере соберите сведения о компании, "
                "опишите цель финансирования и подготовьте финансовые документы. "
                "Точный перечень зависит от условий программы кредитования."
            ),
            sources=[Source(
                title="Учебный пример. Подготовка кредитной заявки",
                chunk_id="demo-documents",
                excerpt="Сведения о компании, цель финансирования и финансовые документы.",
            )],
        )
    if "рассмотрен" in question or "этап" in question:
        return "completed", Answer(
            text=(
                "В учебном сценарии рассмотрение начинается с проверки комплектности заявки. "
                "Затем специалист оценивает сведения о бизнесе и при необходимости запрашивает "
                "уточнения. Решение принимает кредитор."
            ),
        )
    return "escalated", Answer(
        text="В учебных материалах нет ответа на этот вопрос. Нужна консультация оператора.",
    )


async def process_queue(session: Session, rag: RAGService | None) -> None:
    try:
        while session.pending:
            message, result = session.pending.popleft()
            result.status = "processing"
            try:
                result.status, result.answer = await answer_for(message, rag)
            except Exception:
                logger.exception("Ошибка обработки запроса %s", result.request_id)
                result.status = "failed"
                result.error = "Не удалось подготовить ответ. Попробуйте ещё раз."
    finally:
        session.worker = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    mode = os.getenv("AGENT_MODE", "demo")
    if mode not in {"demo", "rag"}:
        raise ValueError("AGENT_MODE должен быть demo или rag")
    app.state.mode = mode
    app.state.rag = create_rag() if mode == "rag" else None
    sessions: dict[UUID, Session] = {}
    app.state.sessions = sessions
    try:
        yield
    finally:
        workers = [session.worker for session in sessions.values() if session.worker is not None]
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)


app = FastAPI(title="Агент поддержки кредитования МСБ", lifespan=lifespan)


@app.get("/api/v1/health")
async def health(request: Request) -> dict[str, str]:
    return {"status": "ok", "mode": request.app.state.mode}


@app.post("/api/v1/invoke", status_code=202, response_model_exclude_none=True)
async def invoke(message: ChatMessage, request: Request) -> Result:
    sessions: dict[UUID, Session] = request.app.state.sessions
    session = sessions.setdefault(message.session_id, Session())
    existing = session.by_message.get(message.client_message_id)
    if existing:
        original, result = existing
        if original.message != message.message:
            raise HTTPException(status_code=409, detail="Идентификатор уже занят")
        return result

    result = Result(request_id=uuid4(), status="queued")
    session.by_message[message.client_message_id] = (message, result)
    session.by_request[result.request_id] = result
    session.pending.append((message, result))
    if session.worker is None:
        session.worker = asyncio.create_task(process_queue(session, request.app.state.rag))
    return result


@app.get("/api/v1/get", response_model_exclude_none=True)
async def get_result(
    session_id: UUID, request_id: UUID, request: Request, response: Response,
) -> Result:
    session = request.app.state.sessions.get(session_id)
    result = session.by_request.get(request_id) if session else None
    if result is None:
        raise HTTPException(status_code=404, detail="Запрос не найден в этой сессии")
    response.headers["Cache-Control"] = "no-store"
    return result
