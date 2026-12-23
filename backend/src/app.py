"""HTTP-транспорт. Длительные вычисления выполняет отдельный worker."""

import secrets
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.contracts import InvokeRequest, InvokeResponse
from src.persistence.repository import Repository, StoreError
from src.settings import Settings


def create_app(settings=None, repository=None):
    cfg = settings or Settings.from_env()
    if not cfg.api_tokens:
        raise ValueError("Для API нужно задать AGENT_API_TOKENS")
    repo = repository or Repository(cfg)

    @asynccontextmanager
    async def lifespan(app):
        yield

    app = FastAPI(title="Агент поддержки кредитования МСБ", version="0.2.0", lifespan=lifespan)
    bearer = HTTPBearer(auto_error=False)

    def principal(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if credentials and credentials.credentials.isascii():
            for owner, token in cfg.api_tokens.items():
                if secrets.compare_digest(credentials.credentials, token):
                    return owner
        raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})

    @app.exception_handler(StoreError)
    async def store_error(request, exc):
        headers = {"Retry-After": "5"} if exc.status == 429 else None
        return JSONResponse({"detail": exc.code}, status_code=exc.status, headers=headers)

    @app.exception_handler(psycopg.Error)
    async def database_error(request, exc):
        return JSONResponse({"detail": "database_unavailable"}, status_code=503)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Не отражаем пользовательские тексты и секреты в сообщениях валидации.
        return JSONResponse({"detail": "invalid_request"}, status_code=422)

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready():
        try:
            repo.ready()
        except (psycopg.Error, RuntimeError):
            raise HTTPException(503, "schema_unavailable") from None
        return {"status": "ready"}

    @app.get("/api/v1/info", dependencies=[Depends(principal)])
    def info():
        ready()
        return {"mode": cfg.mode}

    @app.post("/api/v1/invoke", status_code=202, response_model=InvokeResponse)
    def invoke(body: InvokeRequest, owner: Annotated[str, Depends(principal)]):
        return repo.invoke(owner, body)

    @app.get("/api/v1/chats")
    def chats(
        response: Response, owner: Annotated[str, Depends(principal)],
        x_chat_history: Annotated[UUID, Header()],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
    ):
        response.headers["Cache-Control"] = "no-store"
        return repo.chats(owner, x_chat_history, offset, limit)

    @app.get("/api/v1/get")
    def get_events(
        response: Response, session_id: UUID, owner: Annotated[str, Depends(principal)],
        after_event_id: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=100)] = 100,
        x_chat_history: Annotated[UUID | None, Header()] = None,
    ):
        response.headers["Cache-Control"] = "no-store"
        return repo.get(owner, session_id, after_event_id, limit, history_id=x_chat_history)

    return app
