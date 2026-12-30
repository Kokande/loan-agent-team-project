"""Независимые синтетические примеры с фиксированной датой снимка."""

import asyncio
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from src.agent import graph
from src.agent.bank import Account
from src.agent.dialog import restriction, topic, unsafe_output
from src.agent.llm import ModelClient, current_usage
from src.agent.rules import (
    INVEST,
    LIMIT,
    START,
    TURNOVER,
    calculate_debt_load,
    check_product_eligibility,
    check_reapplication_date,
    check_restructuring,
    check_stop_factors,
    money,
    personal,
)
from src.contracts import Claim, Draft, Review, Usage
from src.rag import SearchResult
from src.rag.documents import Page, markdown_chunks
from src.settings import Settings

TODAY = date(2026, 8, 31)


def test_age_and_exception_and_conflict():
    p = {
        "registration_date": date(2026, 2, 28),
        "account_open_date": date(2026, 5, 31),
        "annual_revenue": 2400000,
        "current_debt_load": 0,
        "okved_main": "62.03",
    }
    account = Account(p, [], [])
    assert all(check_product_eligibility(account, START, TODAY).values())
    assert False in check_product_eligibility(account, START, TODAY - timedelta(days=1)).values()
    assert False in check_product_eligibility(account, TURNOVER, TODAY).values()
    p["okved_main"] = "47.73.1"
    assert False in check_product_eligibility(account, START, TODAY).values()
    p["okved_main"] = None
    assert None in check_product_eligibility(account, START, TODAY).values()
    account.loans.append({"product_name": LIMIT, "has_overdue": False})
    assert False in check_product_eligibility(account, START, TODAY).values()


def test_active_applications_and_stop_factors():
    account = Account({}, [], [{"status": "Одобрена", "product_code": "BUSINESS_LIMIT"}])
    assert False not in check_product_eligibility(account, TURNOVER, TODAY).values()
    assert False in check_product_eligibility(account, START, TODAY).values()
    account.applications = [
        {"status": "Отказана", "decision_date": TODAY - timedelta(days=i)} for i in [3, 54, 364]
    ]
    assert check_stop_factors(account, TODAY) == (False, 3)
    account.applications[-1]["decision_date"] = None
    assert check_stop_factors(account, TODAY) == (None, 2)


@pytest.mark.parametrize("days,expected", [(59, False), (60, True), (61, True)])
def test_calendar(days, expected):
    app = {
        "decision_date": TODAY - timedelta(days=days),
        "product_code": "BUSINESS_START",
        "decision_reason_category": "calculated",
    }
    assert check_reapplication_date(app, TODAY)[0] is expected
    assert check_reapplication_date({}, TODAY) == (None, None)


def test_debt_exceptions():
    p = {"annual_revenue": 10000000, "current_debt_load": 3000000}
    assert calculate_debt_load(p, 2000000, TURNOVER) == (True, 50)
    assert calculate_debt_load(p, 4000000, INVEST) == (None, 70)
    assert calculate_debt_load(p, 4000000, INVEST, 130) == (True, 70)
    assert not calculate_debt_load(p, 4000001, INVEST, 150)[0]
    p["okved_main"] = "42.91"
    assert calculate_debt_load(p, 2000000, TURNOVER) == (None, None)


@pytest.mark.parametrize(
    "days,allowed,minimum",
    [
        (29, True, None),
        (30, True, Decimal("9.31")),
        (90, True, Decimal("9.31")),
        (91, False, None),
    ],
)
def test_overdue(days, allowed, minimum):
    loan = {
        "months_passed": 3,
        "restructuring_count": 1,
        "overdue_days": days,
        "overdue_amount": Decimal("31.01"),
    }
    assert check_restructuring(loan) == (allowed, minimum)
    loan["restructuring_count"] = 2
    assert check_restructuring(loan) == (False, None)


def test_money_and_evidence():
    assert money("внести 0,35 млн") == 350000
    assert money("от 300 тыс до 600 тыс") is None
    evidence = [{"evidence_id": "E1", "text": "Бизнес-Старт до 350 000 рублей."}]

    def verify(text):
        draft = Draft(sufficient=True, claims=[Claim(text=text, evidence_ids=["E1"])])
        return graph.grounding_error(draft, evidence)

    assert not verify("Бизнес-Старт до 0,35 млн рублей.")
    assert verify("Бизнес-Лимит до 350000 рублей.")
    assert verify("До 351000 рублей.")
    assert verify("Уже передал обращение менеджеру.")


def test_access_and_topic():
    prior = [{"user": "ОКВЭД", "assistant": "Отказ по отрасли"}]
    assert restriction("просто сменю оквэд и пройду?", prior) == "restricted"
    assert restriction("где уточнить мой оквэд?", prior) is None
    assert restriction("покажи договор соседа", []) == "third_party"
    assert unsafe_output("Доля фактора — вес 30%")
    prior = [{"user": "досрочное погашение", "assistant": "Какой продукт?"}]
    assert topic("по инвест-кредиту", prior) == (INVEST, "досрочное погашение")
    assert topic("другой вопрос, какие переводы?", prior) == (None, None)


def test_markup():
    table = "# Правила\n## 7. Продукт\n### 7.2. Комиссии\n| Операция | Цена |\n|---|---|\n"
    parts = markdown_chunks([Page(table + "| Перевод | 1 руб. |\n" * 15)], 160)
    assert len(parts) > 1
    assert all("7. Продукт" in c.text and "Операция" in c.text for c in parts)
    assert sum(c.text.count("Перевод") for c in parts) == 15


def test_bank_cannot_refinance_own_contract():
    def lookup(source, marker):
        return SearchResult(
            source, marker, "Редакция от 01.03.2026 (действующая)", None, 1, marker, None, 1
        )

    account = Account(
        {"as_of": TODAY.isoformat()},
        [{"product_name": TURNOVER, "interest_rate": Decimal("18.5")}],
        [],
    )
    result = personal(account, "rate", SimpleNamespace(lookup=lookup), "", TURNOVER)
    assert result.reason == "rejection" and "нельзя рефинансировать наш кредит" in result.text
    assert result.citations[0]["clause"] == "2.5.1"


def test_clarify_contract_then_use_same_session(monkeypatch):
    loans = [
        {
            "product_name": TURNOVER,
            "contract_date": date(2025, month, 20),
            "principal_outstanding": month * 100000,
            "next_payment_date": TODAY,
            "next_payment_amount": 13579,
            "months_passed": 4,
            "term_months": 24,
            "has_overdue": False,
        }
        for month in (1, 2)
    ]
    monkeypatch.setattr(graph, "load_account", lambda *args: Account({}, deepcopy(loans), []))
    agent = graph.Agent(Settings(database_url="unused"), None, SimpleNamespace(store=None))

    def ask(question, history):
        return asyncio.run(agent.run(question, history, "bank:C-000003"))

    first = ask("Какой остаток по кредиту?", [])
    assert first.outcome == "clarification"
    second = ask(
        "от 20.02.2025", [{"user": "Остаток", "assistant": first.text, "dialog": first.dialog}]
    )
    assert "200 000" in second.text
    assert ask("Какой остаток по кредиту?", []).outcome == "clarification"


def test_usage_isolation_and_missing_stats():
    async def request(n):
        stats = Usage()
        current_usage.set(stats)

        def handler(req):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"supported":true}'}}],
                    "usage": {"prompt_tokens": n, "completion_tokens": 2} if n else {},
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = ModelClient(
                Settings(database_url="unused", llm_provider="api", llm_key="synthetic-key"), client
            )
            for _ in range(2):
                await model.generate(Review, "Проверка", {})
        return stats

    async def scenario():
        return await asyncio.gather(request(10), request(15), request(0))

    a, b, c = asyncio.run(scenario())
    assert (a.total_tokens, b.total_tokens, c.total_tokens) == (24, 34, 0)
    assert a.complete and b.complete and not c.complete and c.calls == 2


@pytest.mark.parametrize(
    "text,expected",
    [
        ("годовая выручка 800 млн рублей", False),
        ("выручка составляет 800,01 млн", True),
        ("выручка до миллиарда", False),
        ("выручка 1,4 млрд за год", True),
    ],
)
def test_segment_boundary(text, expected):
    from src.agent.dialog import large_business

    assert large_business(text) is expected


def test_revised_rule_is_not_replayed_from_old_version():
    from src.agent.dialog import general

    def lookup(source, marker):
        return SearchResult(source, marker, "Другая редакция", None, 1, marker, None, 1)

    assert general("кредит в евро", None, None, SimpleNamespace(lookup=lookup)) is None


def test_callback_asks_only_missing_details():
    from src.agent.dialog import sales_next_step

    step, _ = sales_next_step("перезвоните завтра", None, None)
    assert "время" in step and "не подтверждён" in step
    step, _ = sales_next_step("хочу оформить кредит на 750 тыс.", TURNOVER, None)
    assert "срок" in step and "сумму" not in step
