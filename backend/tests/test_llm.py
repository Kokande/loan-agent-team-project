import asyncio
import json

import httpx
import pytest

from src.agent.llm import DependencyError, ModelClient
from src.contracts import Review
from src.settings import Settings


@pytest.mark.parametrize("provider", ["ollama", "api"])
def test_structured_request_and_parsing(provider):
    def handler(request):
        body = json.loads(request.content)
        assert body["stream"] is False
        assert "supported" in body["messages"][0]["content"]
        if provider == "ollama":
            assert request.url.path == "/api/chat"
            assert body["format"]["type"] == "object"
            return httpx.Response(200, json={"message": {"content": '{"supported":true}'}})
        assert request.url.path == "/chat/completions"
        assert request.headers["Authorization"] == "Bearer synthetic-key"
        return httpx.Response(200, json={"choices": [{"message": {
            "content": '{"supported":true}',
        }}]})

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ModelClient(Settings(database_url="unused", llm_provider=provider,
                                         llm_key="synthetic-key"), client)
            result = await model.generate(Review, "Проверка", {"value": "synthetic"})
            assert result.supported
    asyncio.run(scenario())


@pytest.mark.parametrize("status,retry", [(401, False), (429, True), (503, True), (302, False)])
def test_provider_errors_are_sanitized_and_classified(status, retry):
    async def scenario():
        transport = httpx.MockTransport(lambda _: httpx.Response(status, text="SECRET"))
        async with httpx.AsyncClient(transport=transport) as client:
            model = ModelClient(Settings(database_url="unused"), client)
            with pytest.raises(DependencyError) as error:
                await model.generate(Review, "", {})
            assert error.value.retryable is retry
            assert "SECRET" not in str(error.value)
    asyncio.run(scenario())


def test_invalid_json_does_not_expose_model_output():
    async def scenario():
        transport = httpx.MockTransport(lambda _: httpx.Response(
            200, json={"message": {"content": "sensitive invalid JSON"}},
        ))
        async with httpx.AsyncClient(transport=transport) as client:
            with pytest.raises(DependencyError, match="invalid_model_response"):
                await ModelClient(Settings(database_url="unused"), client).generate(Review, "", {})
    asyncio.run(scenario())
