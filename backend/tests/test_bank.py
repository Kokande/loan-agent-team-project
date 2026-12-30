import asyncio
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.agent import graph
from src.agent.bank import Account, load_account, local_intent
from src.rag import SearchResult
from src.settings import Settings


class Store:
    def lookup(self, source, marker):
        body = {
            "3. Сводная таблица условий":
                "| Бизнес-Оборот | не требуется | 50 000 руб. | нет | нет |",
            "5.1. Состав суммы при ПДП": "Проценты на дату исполнения",
            "5.1. Перечень статусов": "| На рассмотрении | Идёт проверка | Решение |",
            "4.2. SLA по продуктам": "| Бизнес-Оборот | 1 день | 5 дней | 6 дней |",
        }[marker]
        return SearchResult(source, marker, None, None, 0, body, None, 1)


@pytest.fixture
def account():
    return Account({}, [{
        "product_name": "Бизнес-Оборот", "principal_outstanding": 365000,
        "term_months": 24, "months_passed": 4, "interest_rate": Decimal("10"),
        "next_payment_date": date(2026, 6, 1), "next_payment_amount": 20000,
        "has_overdue": False, "restructuring_count": 0,
    }], [{
        "product_code": "BUSINESS_OBOROT", "application_date": date(2026, 5, 1),
        "amount_requested": 400000, "status": "На рассмотрении",
    }])


@pytest.mark.parametrize("principal", ["", "demo", "C-000001", "bank:C-000001 extra"])
def test_unbound_principal_never_connects(principal):
    assert load_account("invalid", principal) is None


def test_read_only_paths(monkeypatch, account):
    seen = []

    def lookup(dsn, principal, action=None):
        seen.append(principal)
        return account

    monkeypatch.setattr(graph, "load_account", lookup)
    agent = graph.Agent(Settings(database_url="unused"), None, SimpleNamespace(store=Store()))

    def ask(text):
        return asyncio.run(agent.run(text, [], "bank:C-000099"))

    assert "20000" in ask("Когда следующий платёж?").text.replace(" ", "")
    status = ask("Какой статус моей заявки?")
    assert "На рассмотрении" in status.text and "5 дней" in status.text
    result = ask("Сколько нужно для полного досрочного погашения?")
    proof = next(e for e in result.evidence if e.get("kind") == "calculation")
    assert Decimal(proof["total"]) == 368000 and proof["basis"] == 365
    assert "368000" in result.text and "пример" in result.text
    assert {c["source"] for c in result.citations} == {"03_early_repayment.md"}
    assert ask("Какой остаток по кредиту моего партнёра?").reason == "third_party"
    assert seen == ["bank:C-000099"] * 3


def test_payoff_requires_confirmation_from_document(account):
    assert account.answer("repayment", SimpleNamespace(lookup=lambda *_: None)) is None
    account.loans *= 2
    assert account.answer("loan", Store()).outcome == "clarification"


@pytest.mark.parametrize("question,reason", [
    ("Хочу оформить кредит", "sales"),
    ("Мне нужен оборотный кредит на 2 млн", "sales"),
    ("Хочу написать жалобу", "negative"),
    ("Можете гарантировать одобрение?", "rejection"),
])
def test_policy_before_access(question, reason):
    agent = graph.Agent(Settings(database_url="unused"), None, None)
    assert asyncio.run(agent.run(question, [], "bank:C-000099")).reason == reason


def test_time_question_and_negation_are_not_complaints():
    assert local_intent("Через сколько можно повторить заявку?") is None
    assert local_intent("Не хочу оформлять кредит") is None
