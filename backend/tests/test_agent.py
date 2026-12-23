"""Синтетические сценарии графа: не оценка качества настоящей модели."""

import asyncio
from datetime import date

import pytest

from src.agent.graph import Agent
from src.contracts import Claim, Draft, Review, Route
from src.rag import SearchResult
from src.settings import Settings


class Model:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def generate(self, schema, instruction, data):
        self.calls.append((schema, data))
        value = self.outputs.pop(0)
        return value if isinstance(value, schema) else schema.model_validate(value)


class Rag:
    def __init__(self, chunks=None):
        self.chunks = chunks or []
        self.queries = []

    def retrieve(self, query, **kwargs):
        self.queries.append(query)
        return self.chunks


def chunk():
    return SearchResult("synthetic", "Учебные правила", "test", date(2026, 1, 1), 0,
                        "Для учебной заявки требуется форма А. Рассмотрение занимает 3 дня.",
                        2, 0.9)


def run(model, rag, question="Какая форма нужна?", history=None):
    agent = Agent(Settings(database_url="unused"), model, rag)
    return asyncio.run(agent.run(question, history or []))


def test_supported_answer_has_real_citations_and_evidence_snapshot():
    model = Model([
        Route(intent="regulation", query="Форма заявки"),
        Draft(sufficient=True, claims=[Claim(text="Требуется форма А.", evidence_ids=["E1"])]),
        Review(supported=True),
    ])
    result = run(model, Rag([chunk()]))
    assert result.outcome == "answer"
    assert result.text == "Требуется форма А. [E1]"
    assert result.citations[0]["source"] == "synthetic"
    assert result.citations[0]["page"] == 2
    assert "text" not in result.citations[0]
    assert result.evidence[0]["text"] == chunk().text
    assert len(result.evidence[0]["text_hash"]) == 64


@pytest.mark.parametrize("claim", [
    Claim(text="Требуется форма А.", evidence_ids=["invented"]),
    Claim(text="Срок 99 дней.", evidence_ids=["E1"]),
])
def test_invalid_citation_or_number_cannot_pass_even_without_critic(claim):
    draft = Draft(sufficient=True, claims=[claim])
    model = Model([Route(intent="regulation"), draft, draft])
    result = run(model, Rag([chunk()]))
    assert result.outcome == "handoff_requested"
    assert result.reason == "verification_failed"
    assert len(model.calls) == 3


def test_semantic_critic_rejects_twice_then_handoff():
    draft = Draft(sufficient=True, claims=[Claim(text="Нужна форма Б.", evidence_ids=["E1"])])
    model = Model([Route(intent="regulation"), draft, Review(supported=False),
                   draft, Review(supported=False)])
    result = run(model, Rag([chunk()]))
    assert result.outcome == "handoff_requested"
    assert len(model.calls) == 5


def test_empty_corpus_rewrites_once_then_reports_no_operator_channel():
    model = Model([Route(intent="regulation"), {"query": "Переформулированный вопрос"}])
    rag = Rag()
    result = run(model, rag)
    assert len(rag.queries) == 2
    assert result.reason == "insufficient_evidence"
    assert "не настроен" in result.text
    assert not result.citations


def test_explicit_operator_request_needs_neither_llm_nor_rag():
    model, rag = Model([]), Rag()
    assert run(model, rag, "Позовите оператора").reason == "user_requested"
    assert not model.calls and not rag.queries


@pytest.mark.parametrize("mode", ["demo", "rag"])
def test_preview_modes_use_the_same_public_result_without_a_language_model(mode):
    model, rag = Model([]), Rag([chunk()])
    agent = Agent(Settings(database_url="unused", mode=mode), model, rag)
    result = asyncio.run(agent.run("Какие документы нужны?", []))
    assert result.outcome == "answer" and "[E1]" in result.text
    assert result.citations[0]["evidence_id"] == "E1"
    assert "text" not in result.citations[0]
    assert bool(rag.queries) == (mode == "rag")
    if mode == "rag":
        assert chunk().text in result.text and result.citations[0]["page"] == 2
    assert asyncio.run(agent.run("Позовите оператора", [])).outcome == "handoff_requested"
    assert not model.calls


def test_mentioning_operator_is_not_an_explicit_handoff_request():
    model = Model([Route(intent="clarification", question="Неподтверждённая ставка 99%?")])
    result = run(model, Rag(), "Оператор не нужен. Уточните условия.")
    assert result.outcome == "clarification"
    assert len(model.calls) == 1
    assert "99" not in result.text


def test_customer_tool_cannot_be_invented_by_model():
    model, rag = Model([Route(intent="customer")]), Rag()
    assert run(model, rag, "Каков статус моей заявки?").reason == "customer_tools_disabled"
    assert not rag.queries


def test_clarification_uses_history_without_generating_a_norm():
    model = Model([Route(intent="clarification", question="Какая программа вас интересует?")])
    history = [{"user": "Нужен кредит", "assistant": "Уточните вопрос"}]
    result = run(model, Rag(), history=history)
    assert result.outcome == "clarification"
    assert model.calls[0][1]["history"] == history
    assert not result.citations
