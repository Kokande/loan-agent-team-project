import asyncio
import json
import time
from uuid import UUID

import httpx
import pytest

from src.agent.llm import DependencyError, ModelClient
from src.contracts import Review
from src.gigachat import GigaChatClient, GigaChatConfig, GigaChatError
from src.settings import Settings


def token_response(token="synthetic-access", expires=None):
    return httpx.Response(200, json={
        "access_token": token, "expires_at": expires or (time.time() + 1800) * 1000,
    })


def test_oauth_cached_and_refresh_once_after_401():
    requests, auth_count = [], 0

    def handler(request):
        nonlocal auth_count
        requests.append(request)
        if request.url.path.endswith("/oauth"):
            auth_count += 1
            assert request.headers["authorization"] == "Basic synthetic-credentials"
            assert UUID(request.headers["rquid"]).version == 4
            assert request.content == b"scope=GIGACHAT_API_PERS"
            return token_response(f"token-{auth_count}")
        assert "synthetic-credentials" not in str(request.headers)
        if request.headers["authorization"] == "Bearer token-1":
            return httpx.Response(401)
        return httpx.Response(200, json={"data": []})

    client = GigaChatClient(GigaChatConfig(credentials="synthetic-credentials"),
                            transport=httpx.MockTransport(handler))
    assert client.request("/models") == {"data": []}
    assert client.request("/models") == {"data": []}
    assert auth_count == 2 and len(requests) == 5


def test_expiring_cached_token_refreshed_before_request():
    auth_count = 0

    def handler(request):
        nonlocal auth_count
        if request.url.path.endswith("/oauth"):
            auth_count += 1
            return token_response()
        return httpx.Response(200, json={"data": []})

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    client.request("/models")
    client._expires = time.time() + 30
    client.request("/models")
    assert auth_count == 2


@pytest.mark.parametrize("status,retry", [(401, False), (429, True), (503, True), (302, False)])
def test_oauth_errors_sanitized_and_redirects_not_followed(status, retry):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, text="PRIVATE", headers={"Location": "https://evil.test"})

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    with pytest.raises(GigaChatError) as error:
        client.request("/models")
    assert "PRIVATE" not in str(error.value) and error.value.retryable is retry
    assert len(seen) == 1


def test_repeated_api_401_does_not_loop_forever():
    seen = []

    def handler(request):
        seen.append(request)
        return token_response() if request.url.path.endswith("/oauth") else httpx.Response(401)

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    with pytest.raises(GigaChatError, match="gigachat_http_401"):
        client.request("/models")
    assert len(seen) == 4


@pytest.mark.parametrize("expires", [0, -1, float("nan"), "not-a-date"])
def test_invalid_token_expiry_rejected(expires):
    def handler(_):
        # NaN передаём строкой: JSON сериализатор HTTP-клиента отвергает float NaN.
        return httpx.Response(200, json={"access_token": "secret", "expires_at": str(expires)})

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    with pytest.raises(GigaChatError, match="invalid_token_response"):
        client.request("/models")


def test_gigachat_structured_output_contract(monkeypatch):
    calls = []

    def handler(request):
        if request.url.path.endswith("/oauth"):
            return token_response()
        body = json.loads(request.content)
        calls.append(body)
        if request.url.path.endswith("/chat/completions"):
            assert body["response_format"]["type"] == "json_schema"
            assert body["response_format"]["schema"]["properties"]["supported"]
            assert body["response_format"]["strict"] is True
            return httpx.Response(200, json={"choices": [{"message": {
                "content": '{"supported":true}',
            }}]})
        raise AssertionError("Unexpected endpoint")

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    monkeypatch.setattr("src.agent.llm.GigaChatClient", lambda *_: client)

    async def scenario():
        model = ModelClient(Settings(database_url="unused", llm_provider="gigachat",
                                     llm_model="GigaChat-2"))
        try:
            assert (await model.generate(Review, "Проверка", {})).supported
        finally:
            await model.close()

    asyncio.run(scenario())
    assert len(calls) == 1


def test_config_does_not_expose_credentials_or_require_network(monkeypatch):
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "synthetic-secret")
    assert "synthetic-secret" not in repr(GigaChatConfig.from_env())


def test_tls_verification_can_be_explicitly_disabled(monkeypatch):
    monkeypatch.setenv("GIGACHAT_VERIFY_SSL", "false")
    assert GigaChatClient(GigaChatConfig.from_env())._tls is False
    monkeypatch.setenv("GIGACHAT_VERIFY_SSL", "true")
    assert GigaChatClient(GigaChatConfig.from_env())._tls.check_hostname
    monkeypatch.setenv("GIGACHAT_VERIFY_SSL", "typo")
    with pytest.raises(ValueError):
        GigaChatConfig.from_env()


def test_credentials_not_sent_to_http_url():
    with pytest.raises(ValueError):
        GigaChatConfig(auth_url="http://remote.test/oauth")


@pytest.mark.parametrize("content", ["", "  ", None])
def test_empty_gigachat_completion_is_retryable(monkeypatch, content):
    def handler(request):
        if request.url.path.endswith("/oauth"):
            return token_response()
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = GigaChatClient(GigaChatConfig(credentials="synthetic"),
                            transport=httpx.MockTransport(handler))
    monkeypatch.setattr("src.agent.llm.GigaChatClient", lambda *_: client)

    async def scenario():
        model = ModelClient(Settings(database_url="unused", llm_provider="gigachat"))
        try:
            with pytest.raises(DependencyError, match="llm_empty_response") as error:
                await model.generate(Review, "", {})
            assert error.value.retryable
        finally:
            await model.close()

    asyncio.run(scenario())
