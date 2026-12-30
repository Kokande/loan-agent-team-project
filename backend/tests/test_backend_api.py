"""HTTP-границы без БД; транзакции проверяются отдельно на PostgreSQL."""

from uuid import uuid4

from fastapi.testclient import TestClient

from src.app import create_app
from src.persistence.repository import StoreError
from src.settings import Settings

TOKEN = "synthetic-test-token-1234567890"


class RepositoryStub:
    def clients(self):
        return [{"client_id": "C-000001"}]

    def __init__(self):
        self.calls = []

    def ready(self):
        pass

    def invoke(self, owner, body):
        self.calls.append((owner, body))
        return dict(session_id=uuid4(), message_id=uuid4(), run_id=uuid4(), status="queued")

    def get(self, owner, sid, after, limit, *, history_id=None):
        raise StoreError(404, "session_not_found")

    def chats(self, owner, history_id, offset, limit):
        self.calls.append((owner, history_id, offset, limit))
        return {"chats": [], "has_more": False}


def client():
    repo = RepositoryStub()
    app = create_app(Settings(database_url="unused", api_tokens={"test": TOKEN}), repo)
    return TestClient(app), repo


def test_authentication_and_input_validation_before_acceptance():
    api, repo = client()
    body = dict(client_chat_id="chat", client_message_id="m1", text="Вопрос")
    assert api.post("/api/v1/invoke", json=body).status_code == 401
    response = api.post("/api/v1/invoke", json=body, headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 202
    assert repo.calls[0][0] == "test"
    assert response.json()["status"] == "queued"
    body["text"] = " "
    response = api.post("/api/v1/invoke", json=body, headers={"Authorization": f"Bearer {TOKEN}"})
    assert response.status_code == 422
    assert response.json() == {"detail": "invalid_request"}
    assert len(repo.calls) == 1


def test_get_validates_cursor_and_does_not_expose_foreign_sessions():
    api, _ = client()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    url = f"/api/v1/get?session_id={uuid4()}"
    assert api.get(url, headers=headers).status_code == 404
    assert api.get(url + "&after_event_id=-1", headers=headers).status_code == 422
    assert api.get(url + "&limit=1000", headers=headers).status_code == 422
    assert api.get("/health/ready").json() == {"status": "ready"}
    assert api.get("/api/v1/info").status_code == 401
    assert api.get("/api/v1/info", headers=headers).json() == {"mode": "agent"}
    assert api.get("/openapi.json").status_code == 200


def test_history_requires_owner_and_browser_identifier():
    api, repo = client()
    headers = {"Authorization": f"Bearer {TOKEN}"}
    url = "/api/v1/chats"
    assert api.get(url).status_code == 401
    assert api.get(url, headers=headers).status_code == 422
    assert api.get(url, headers={**headers, "X-Chat-History": "%"}).status_code == 422
    history_id = uuid4()
    headers["X-Chat-History"] = str(history_id)
    assert api.get(url + "?offset=-1", headers=headers).status_code == 422
    response = api.get(url + "?offset=2&limit=5", headers=headers)
    assert response.json() == {"chats": [], "has_more": False}
    assert response.headers["cache-control"] == "no-store"
    assert repo.calls == [("test", history_id, 2, 5)]


def test_only_sandbox_can_select_another_client():
    repo = RepositoryStub()
    tokens = {"sandbox": TOKEN, "bank:C-000001": TOKEN + "-fixed", "demo": TOKEN + "-demo"}
    api = TestClient(create_app(Settings(database_url="unused", api_tokens=tokens), repo))
    headers = {"Authorization": f"Bearer {TOKEN}", "X-Chat-History": str(uuid4())}
    assert api.get("/api/v1/info", headers=headers).json()["client_selection"]
    directory = api.get("/api/v1/clients", headers=headers)
    assert directory.headers["cache-control"] == "no-store"
    assert directory.json()["clients"] == repo.clients()
    body = dict(client_chat_id="test", client_message_id="1", text="Мой платёж")
    assert api.post("/api/v1/invoke", json=body, headers=headers).status_code == 422
    body["client_id"] = "invalid"
    assert api.post("/api/v1/invoke", json=body, headers=headers).status_code == 422
    body["client_id"] = "C-000001"
    assert api.post("/api/v1/invoke", json=body, headers=headers).status_code == 202
    assert api.get("/api/v1/chats?client_id=C-000001", headers=headers).status_code == 200
    assert [call[0] for call in repo.calls] == ["sandbox:C-000001"] * 2
    body["client_id"] = "C-000002"
    for owner in ("demo", "bank:C-000001"):
        headers["Authorization"] = f"Bearer {tokens[owner]}"
        assert api.get("/api/v1/clients", headers=headers).status_code == 403
        assert api.post("/api/v1/invoke", json=body, headers=headers).status_code == 403
        assert api.get("/api/v1/chats?client_id=C-000002", headers=headers).status_code == 403
