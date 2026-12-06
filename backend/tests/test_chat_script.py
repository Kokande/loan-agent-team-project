"""Поведение терминального клиента при потерях связи и продолжении диалога."""

import runpy
from pathlib import Path
from urllib.error import URLError

import pytest

module = runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/chat.py"))
Chat = module["Chat"]


def test_lost_first_post_is_retried_with_identical_idempotency_key():
    chat = Chat("http://unused", "synthetic", output=lambda _: None)
    sent = []

    def call(path, body=None):
        sent.append(dict(body))
        if len(sent) == 1:
            raise URLError("lost_response")
        return {"session_id": "s1", "run_id": "r1"}

    chat.call = call
    with pytest.raises(URLError):
        chat.submit("Первое сообщение")
    with pytest.raises(ValueError):
        chat.submit("Не должно создать второй запуск")
    chat.submit()
    assert sent[0] == sent[1]
    assert chat.session_id == "s1" and chat.run_id == "r1"


def test_next_message_keeps_session_and_cursor_but_changes_message_id():
    output = []
    chat = Chat("http://unused", "synthetic", output=output.append)
    sent = []

    def call(path, body=None):
        if body:
            sent.append(dict(body))
            return {"session_id": "s1", "run_id": "r1"}
        return {"session_state": "active", "next_event_id": 3, "has_more": False,
                "events": [{"type": "assistant.message", "run_id": "r1",
                            "text": "Учебный ответ", "citations": []}]}

    chat.call = call
    chat.submit("Первый вопрос")
    assert chat.wait(1)
    chat.submit("Уточнение")
    assert sent[0]["client_chat_id"] == sent[1]["client_chat_id"]
    assert sent[0]["client_message_id"] != sent[1]["client_message_id"]
    assert sent[1]["session_id"] == "s1" and chat.cursor == 3
    assert any("Учебный ответ" in item for item in output)
    old_chat = chat.chat_id
    chat.reset()
    assert chat.chat_id != old_chat and chat.session_id is None and chat.cursor == 0


def test_failed_run_is_not_reported_as_success():
    chat = Chat("http://unused", "synthetic", output=lambda _: None)
    chat.run_id, chat.session_id, chat.pending = "r1", "s1", {"text": "q"}
    chat.call = lambda *_: {
        "session_state": "active", "next_event_id": 3, "has_more": False,
        "events": [{"type": "run.failed", "run_id": "r1", "error_code": "llm_unavailable"}],
    }
    with pytest.raises(ValueError, match="llm_unavailable"):
        chat.wait(1)
    assert chat.pending is None and chat.run_id is None and chat.cursor == 3


def test_wait_does_not_consume_status_page_before_actual_wait():
    chat = Chat("http://unused", "synthetic", output=lambda _: None)
    chat.run_id, chat.session_id = "r1", "s1"
    chat.call = lambda *_: {"session_state": "active", "next_event_id": 5}
    chat.status()
    assert chat.cursor == 0


def test_operator_queued_message_does_not_wait_for_nonexistent_run():
    output = []
    chat = Chat("http://unused", "synthetic", output=output.append)
    chat.call = lambda *_: {"session_id": "s1", "run_id": None}
    chat.submit("Дополнение оператору")
    assert chat.pending is None and chat.run_id is None
    assert chat.session_state == "human_pending"
    assert output
