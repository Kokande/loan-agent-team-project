"""Только отдельная AGENT_TEST_DATABASE_URL: тесты удаляют схему app."""

import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient

from src.agent.graph import Agent
from src.agent.llm import ModelClient
from src.app import create_app
from src.contracts import InvokeRequest, Result
from src.persistence.repository import Repository, StoreError
from src.rag import create_rag
from src.settings import Settings
from src.worker import deliver_handoff, execute_job

pytestmark = pytest.mark.integration


@pytest.fixture
def repo():
    url = os.getenv("AGENT_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Нужен AGENT_TEST_DATABASE_URL с отдельной тестовой БД")
    settings = Settings(database_url=url, api_tokens={"owner": "synthetic-owner-secret-123456"})
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS app CASCADE")
    repository = Repository(settings)
    repository.initialize()
    yield repository
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS app CASCADE")


def request(key="m1", chat="chat1", text="Учебный вопрос", session_id=None):
    return InvokeRequest(client_chat_id=chat, client_message_id=key, text=text,
                         session_id=session_id)


def accept(repo, key="m1", chat="chat1", owner="owner"):
    return repo.invoke(owner, request(key, chat))


def expire(repo, sid):
    with repo.connect() as conn:
        conn.execute("UPDATE app.sessions SET lease_until=now()-interval '1 second' WHERE id=%s",
                     (sid,))


def test_initialize_is_repeatable_and_ready(repo):
    repo.initialize()
    repo.ready()


def test_browser_history_scopes_titles_and_replays_questions(repo):
    browser, other = uuid4(), uuid4()
    chat = f"{browser}.{uuid4()}"
    first = accept(repo, chat=chat)
    second = accept(repo, chat=f"{browser}.{uuid4()}")
    accept(repo, chat=chat, owner="other")
    accept(repo, chat=f"{other}.{uuid4()}")
    accept(repo, chat="cli")
    sid = first["session_id"]
    repo.invoke("owner", request("m2", chat, "Следующий вопрос", sid))
    api = TestClient(create_app(repo.settings, repo))
    headers = {"Authorization": f"Bearer {repo.settings.api_tokens['owner']}",
               "X-Chat-History": str(browser)}
    page = api.get("/api/v1/chats?limit=1", headers=headers).json()
    assert page["has_more"] and page["chats"][0]["session_id"] == str(sid)
    assert page["chats"][0]["title"] == "Учебный вопрос"
    rest = api.get("/api/v1/chats?offset=1", headers=headers).json()
    assert not rest["has_more"]
    assert [c["session_id"] for c in rest["chats"]] == [str(second["session_id"])]
    url = f"/api/v1/get?session_id={sid}"
    assert api.get(url, headers={**headers, "X-Chat-History": str(other)}).status_code == 404
    assert "text" not in repo.get("owner", sid)["events"][0]
    response = api.get(url + "&after_event_id=1", headers=headers)
    assert response.headers["cache-control"] == "no-store"
    events = response.json()["events"]
    assert len(events) == 1 and events[0]["client_message_id"] == "m2"
    assert events[0]["text"] == "Следующий вопрос"


def test_concurrent_first_post_is_idempotent_and_conflicts_are_rejected(repo):
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: accept(repo), range(8)))
    assert len({str(row["session_id"]) for row in results}) == 1
    assert len({str(row["run_id"]) for row in results}) == 1
    with pytest.raises(StoreError, match="idempotency_conflict"):
        repo.invoke("owner", request(text="Другой текст"))
    sid = results[0]["session_id"]
    assert len(repo.get("owner", sid)["events"]) == 1
    with pytest.raises(StoreError) as error:
        repo.get("stranger", sid)
    assert error.value.status == 404
    with pytest.raises(StoreError):
        repo.invoke("stranger", request(session_id=sid))


def test_fifo_session_lock_and_independent_chat(repo):
    a = accept(repo, "m1")
    b = accept(repo, "m2")
    c = accept(repo, "m3")
    job = repo.claim(uuid4())
    assert str(job["id"]) == str(a["run_id"])
    assert repo.claim(uuid4()) is None
    other = accept(repo, chat="other")
    second_job = repo.claim(uuid4())
    assert str(second_job["id"]) == str(other["run_id"])
    assert repo.context(job) == []
    assert repo.complete(job, Result(outcome="clarification", text="Уточните программу?"))
    job_b = repo.claim(uuid4())
    assert str(job_b["id"]) == str(b["run_id"])
    assert repo.context(job_b) == [{"user": "Учебный вопрос", "assistant": "Уточните программу?"}]
    repo.complete(job_b, Result(outcome="answer", text="Синтетический ответ"))
    assert str(repo.claim(uuid4())["id"]) == str(c["run_id"])


def test_lease_fencing_prevents_old_worker_and_duplicate_answers(repo):
    accepted = accept(repo)
    old = repo.claim(uuid4())
    expire(repo, accepted["session_id"])
    assert not repo.heartbeat(old)
    new = repo.claim(uuid4())
    assert new["id"] == old["id"] and new["generation"] > old["generation"]
    answer = Result(outcome="answer", text="Учебный ответ")
    assert not repo.complete(old, answer)
    assert not repo.fail(old, "stale", False)
    assert repo.complete(new, answer)
    assert not repo.complete(new, answer)
    events = repo.get("owner", accepted["session_id"])["events"]
    assert sum(e["type"] == "assistant.message" for e in events) == 1


def test_retries_block_following_messages_then_failed_head_releases_queue(repo):
    accept(repo)
    second = accept(repo, "m2")
    job = repo.claim(uuid4())
    assert repo.fail(job, "temporary", True)
    assert repo.claim(uuid4()) is None
    with repo.connect() as conn:
        conn.execute("UPDATE app.runs SET available_at=now() WHERE id=%s", (job["id"],))
    retry = repo.claim(uuid4())
    assert retry["id"] == job["id"] and retry["attempt"] == 2
    repo.fail(retry, "permanent", False)
    assert str(repo.claim(uuid4())["id"]) == str(second["run_id"])


def test_crashed_workers_eventually_exhaust_attempts(repo):
    accepted = accept(repo)
    for _ in range(repo.settings.max_attempts):
        assert repo.claim(uuid4())
        expire(repo, accepted["session_id"])
    assert repo.claim(uuid4()) is None
    events = repo.get("owner", accepted["session_id"])["events"]
    assert events[-1]["error_code"] == "attempts_exhausted"


def test_queue_limit_and_event_pagination_are_non_destructive(repo):
    limited = Repository(replace(repo.settings, queue_limit=1))
    accepted = accept(limited)
    with pytest.raises(StoreError) as error:
        accept(limited, "m2")
    assert error.value.status == 429
    job = limited.claim(uuid4())
    limited.complete(job, Result(outcome="answer", text="Учебный ответ"))
    one = limited.get("owner", accepted["session_id"], limit=1)
    assert one["has_more"] and one["next_event_id"] == 1
    assert one == limited.get("owner", accepted["session_id"], limit=1)
    two = limited.get("owner", accepted["session_id"], after=one["next_event_id"])
    assert [e["event_id"] for e in two["events"]] == [2, 3]
    assert limited.get("owner", accepted["session_id"], after=3)["next_event_id"] == 3


def test_handoff_freezes_queue_and_exposes_truthful_delivery_status(repo):
    accepted = accept(repo)
    accept(repo, "m2")
    job = repo.claim(uuid4())
    result = Result(outcome="handoff_requested", text="Канал не настроен", reason="user_requested")
    assert repo.complete(job, result)
    assert repo.claim(uuid4()) is None
    extra = accept(repo, "m3")
    assert extra["run_id"] is None and extra["status"] == "awaiting_operator"
    status = repo.get("owner", accepted["session_id"])
    assert status["session_state"] == "human_pending"
    assert status["handoff"]["status"] == "unavailable"
    assert status["queued_count"] == 1 and status["awaiting_operator_count"] == 1


def test_webhook_delivery_uses_stable_key_and_fenced_completion(repo):
    repo = Repository(replace(repo.settings, handoff_url="http://localhost/operator"))
    accepted = accept(repo)
    repo.complete(repo.claim(uuid4()), Result(outcome="handoff_requested", text="Запрос сохранён",
                                            reason="user_requested"))
    first = repo.claim_handoff(uuid4())
    assert repo.claim_handoff(uuid4()) is None
    with repo.connect() as conn:
        conn.execute("UPDATE app.handoffs SET lease_until=now()-interval '1 second'")
    second = repo.claim_handoff(uuid4())
    assert first["id"] == second["id"]
    assert not repo.finish_handoff(first, "wrong-ticket")

    def handler(req):
        assert req.headers["Idempotency-Key"] == str(first["id"])
        return httpx.Response(200, json={"ticket_id": "synthetic-ticket"})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await deliver_handoff(repo, second, repo.settings, client)
    asyncio.run(scenario())
    info = repo.get("owner", accepted["session_id"])
    assert info["handoff"]["ticket_id"] == "synthetic-ticket"
    assert info["handoff"]["status"] == "delivered"
    assert info["session_state"] == "human_pending"


def test_api_worker_polling_round_trip(repo):
    class AgentStub:
        async def run(self, text, history, principal):
            assert principal == "owner"
            assert history == []
            return Result(outcome="clarification", text="Уточните учебную программу?")

    headers = {"Authorization": "Bearer " + repo.settings.api_tokens["owner"]}
    with TestClient(create_app(repo.settings, repo)) as api:
        response = api.post("/api/v1/invoke", headers=headers,
                            json=request().model_dump(mode="json"))
        assert response.status_code == 202
        sid = response.json()["session_id"]
        assert UUID(sid)
        job = repo.claim(uuid4())
        asyncio.run(execute_job(repo, AgentStub(), job, repo.settings))
        status = api.get("/api/v1/get", params={"session_id": sid}, headers=headers)
        assert status.status_code == 200
        event = status.json()["events"][-1]
        assert event["outcome"] == "clarification"
        assert event["reply_to_message_id"] == response.json()["message_id"]


def test_closing_session_cancels_pending_delivery_and_is_idempotent(repo):
    repo = Repository(replace(repo.settings, handoff_url="http://localhost/operator"))
    accepted = accept(repo)
    repo.complete(repo.claim(uuid4()), Result(outcome="handoff_requested", text="Запрос сохранён",
                                            reason="user_requested"))
    delivery = repo.claim_handoff(uuid4())
    repo.close_session(accepted["session_id"])
    assert not repo.finish_handoff(delivery, "too-late")
    assert repo.claim_handoff(uuid4()) is None
    before = repo.get("owner", accepted["session_id"])
    assert before["session_state"] == "closed"
    assert before["handoff"]["status"] == "cancelled"
    repo.close_session(accepted["session_id"])
    assert repo.get("owner", accepted["session_id"])["events"] == before["events"]
    with pytest.raises(StoreError, match="session_closed"):
        accept(repo, "new-message")


def test_complete_rag_and_model_http_pipeline(repo, monkeypatch, tmp_path):
    rag_url = os.getenv("RAG_TEST_DATABASE_URL")
    if not rag_url:
        pytest.skip("Дополнительно нужен RAG_TEST_DATABASE_URL: тест удаляет схему rag")

    class ModelHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request_body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/embed":
                response = {"embeddings": [[1, 0, 0] for _ in request_body["input"]]}
            else:
                assert self.path == "/api/chat"
                fields = request_body["format"]["properties"]
                if "intent" in fields:
                    result = {"intent": "regulation", "query": "Какая форма нужна?"}
                elif "claims" in fields:
                    result = {"sufficient": True, "claims": [
                        {"text": "Требуется форма А.", "evidence_ids": ["E1"]},
                    ]}
                else:
                    result = {"supported": True}
                response = {"message": {"content": json.dumps(result)},
                            "prompt_eval_count": 21, "eval_count": 4}
            payload = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("RAG_DATABASE_URL", rag_url)
    monkeypatch.setenv("RAG_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("RAG_EMBEDDING_MODEL", "synthetic-test")
    monkeypatch.setenv("RAG_EMBEDDING_DIMENSIONS", "3")
    monkeypatch.setenv("RAG_OLLAMA_URL", base)
    with psycopg.connect(rag_url, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS rag CASCADE")
    try:
        rag = create_rag()
        rag.store.initialize()
        policy = tmp_path / "synthetic.md"
        policy.write_text("Учебная норма: для заявки требуется форма А.", encoding="utf-8")
        rag.ingest(policy, source="synthetic-policy", revision="test")
        accepted = accept(repo)
        settings = replace(repo.settings, llm_url=base)

        async def scenario():
            model = ModelClient(settings)
            try:
                await execute_job(repo, Agent(settings, model, rag), repo.claim(uuid4()), settings)
            finally:
                await model.close()
        asyncio.run(scenario())
        event = repo.get("owner", accepted["session_id"])["events"][-1]
        assert event["outcome"] == "answer"
        assert event["text"] == "Требуется форма А. [E1]"
        api = TestClient(create_app(repo.settings, repo))
        headers = {"Authorization": f"Bearer {repo.settings.api_tokens['owner']}"}
        response = api.get(f"/api/v1/get?session_id={accepted['session_id']}", headers=headers)
        message = response.json()["events"][-1]
        assert message["usage"] == {"calls": 3, "prompt_tokens": 63, "completion_tokens": 12,
                                    "total_tokens": 75, "complete": True}
        assert "checks" not in message and "dialog" not in message
        assert event["citations"][0]["source"] == "synthetic-policy"
        assert "evidence" not in event
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
        with psycopg.connect(rag_url, autocommit=True) as conn:
            conn.execute("DROP SCHEMA IF EXISTS rag CASCADE")


def test_retry_accumulates_only_same_run(repo):
    from src.contracts import Usage

    sid = accept(repo)["session_id"]
    job = repo.claim(uuid4())
    job["usage"] = Usage(calls=1, prompt_tokens=12, completion_tokens=8, total_tokens=20)
    assert repo.fail(job, "retry", True)
    with repo.connect() as conn:
        conn.execute("UPDATE app.runs SET available_at=now() WHERE id=%s", (job["id"],))
    retry = repo.claim(uuid4())
    assert retry["id"] == job["id"] and retry["attempt"] == 2
    agent = Agent(repo.settings, None, None)
    retry["text"] = "Оператор"
    asyncio.run(execute_job(repo, agent, retry, repo.settings))
    events = repo.get("owner", sid)["events"]
    assert [event["usage"]["total_tokens"] for event in events if "usage" in event] == [20, 20]
    assert all("dialog" not in event and "checks" not in event for event in events)
    other = accept(repo, key="m2", chat="other")["session_id"]
    next_job = repo.claim(uuid4())
    next_job["text"] = "Оператор"
    asyncio.run(execute_job(repo, agent, next_job, repo.settings))
    message = next(e for e in repo.get("owner", other)["events"] if e["type"] == "assistant.message")
    assert message["usage"]["total_tokens"] == 0


def test_operator_request_delivery_visible_only_after_webhook(repo):
    received = []

    class Receiver(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            received.append((payload, self.headers["Idempotency-Key"]))
            self.send_response(201)
            self.end_headers()
            self.wfile.write(b'{"ticket_id":"synthetic-42"}')

    with ThreadingHTTPServer(("127.0.0.1", 0), Receiver) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/handoff"
            cfg = replace(repo.settings, handoff_url=url)
            repo = Repository(cfg)
            headers = {"Authorization": f"Bearer {cfg.api_tokens['owner']}"}
            with TestClient(create_app(cfg, repo)) as api:
                req = request(text="Позовите оператора")
                accepted = api.post("/api/v1/invoke", json=req.model_dump(), headers=headers)
                path = "/api/v1/get?session_id=" + accepted.json()["session_id"]
                job = repo.claim(uuid4())
                asyncio.run(execute_job(repo, Agent(cfg, None, None), job, cfg))
                pending = api.get(path, headers=headers).json()
                assert pending["handoff"]["status"] == "pending" and not received
                reply = next(e for e in pending["events"] if e["type"] == "assistant.message")
                assert reply["outcome"] == "handoff_requested" and not reply["usage"]["calls"]
                assert "зарегистрирован" in reply["text"]
                handoff = repo.claim_handoff(uuid4())
                assert api.get(path, headers=headers).json()["handoff"]["status"] == "sending"

                async def send():
                    async with httpx.AsyncClient(trust_env=False) as client:
                        await deliver_handoff(repo, handoff, cfg, client)

                asyncio.run(send())
                delivered = api.get(path, headers=headers).json()["handoff"]
                assert delivered["ticket_id"] == "synthetic-42"
                assert delivered["status"] == "delivered"
                assert len(received) == 1 and received[0][1] == str(handoff["id"])
                assert received[0][0]["question"] == req.text
        finally:
            server.shutdown()
            thread.join()
