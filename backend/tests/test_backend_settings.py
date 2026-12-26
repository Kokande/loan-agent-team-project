import pytest

from src.app import create_app
from src.settings import Settings


@pytest.mark.parametrize("values", [
    {"api_tokens": {"one": "short"}},
    {"api_tokens": {"one": "x" * 32, "two": "x" * 32}},
    {"llm_provider": "api", "llm_key": ""},
    {"llm_url": "https://example.test/v1/chat/completions"},
    {"handoff_url": "http://remote.example/operator"},
    {"handoff_url": "https://secret@example.test/operator"},
    {"handoff_token": "secret\nheader"},
    {"lease_seconds": 1},
    {"min_score": float("nan")},
    {"llm_timeout": float("inf")},
])
def test_invalid_configuration_is_rejected(values):
    with pytest.raises(ValueError):
        Settings(database_url="unused", **values)


def test_api_has_no_anonymous_default():
    with pytest.raises(ValueError, match="AGENT_API_TOKENS"):
        create_app(Settings(database_url="unused"))
