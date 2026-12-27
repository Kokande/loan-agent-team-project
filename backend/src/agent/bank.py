"""Чтение учебных данных по субъекту, подтверждённому API."""

import json
import re
from dataclasses import asdict, dataclass
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row

from src.contracts import Result
from src.rag import SearchResult

PRODUCTS = {
    "BUSINESS_OBOROT": "Бизнес-Оборот",
    "BUSINESS_RAZVITIE": "Бизнес-Развитие",
    "BUSINESS_LIMIT": "Бизнес-Лимит",
    "BUSINESS_START": "Бизнес-Старт",
    "BUSINESS_PEREZAGRUZKA": "Бизнес-Перезагрузка",
}


def table_row(chunk, label):
    if chunk:
        for line in chunk.text.splitlines():
            cells = [part.strip() for part in line.strip("|").split("|")]
            if cells[0] == label:
                return cells[1:]
    return []


def documented(text, reason, *chunks):
    citations, evidence = [], []
    for i, chunk in enumerate(chunks, 1):
        item = asdict(chunk)
        item["effective_date"] = str(chunk.effective_date) if chunk.effective_date else None
        item["evidence_id"] = f"E{i}"
        item["kind"] = "regulation"
        evidence.append(item)
        citations.append({k: v for k, v in item.items() if k not in {"text", "kind"}})
    refs = ", ".join(item["evidence_id"] for item in citations)
    return Result(outcome="answer", reason=reason, text=f"{text} [{refs}]",
                  evidence=evidence, citations=citations)


def operation(question):
    text = question.lower().replace("ё", "е")
    if re.search(r"как (?:проверить|узнать|посмотреть)|какие бывают|можно ли|"
                 r"чуж|другого клиента|сотрудник|(?:мужа|жены|брата|сестры)\b", text):
        return None
    if re.search(r"следующ\w+ платеж|остаток по кредиту|скоро ли .*закончится кредит", text):
        if not re.search(r"досроч|если|измен|перен|уменьш|увелич", text):
            return "loan"
    if re.search(r"статус (?:по )?(?:моей )?заявки|статус по моей заявке|"
                 r"заявку приняли|одобрили или нет", text):
        return "application"
    if re.search(r"полн\w+ досроч|закр(?:ою|ыть) .*кредит|закрою .*в одну сумму", text):
        if not re.search(r"сколько|сумм|если я|свой|по моему", text):
            return None
        if not re.search(r"частич|оформите|чуж|льгот|просроч", text):
            return "repayment"
    return None


@dataclass
class Account:
    profile: dict
    loans: list[dict]
    applications: list[dict]

    def evidence(self, question):
        data = {"as_of": self.profile.get("as_of")}
        if re.search(r"заявк|отказ|решени", question, re.I):
            data["заявки"] = [
                {
                    **{k: v for k, v in app.items() if k != "product_code"},
                    "product_name": PRODUCTS.get(app["product_code"]),
                }
                for app in self.applications[:3]
            ]
        if re.search(
            r"платеж|платёж|договор|погаш|погас|кредиту|ставк|залог|поручител|реструктур",
            question,
            re.I,
        ):
            data["договоры"] = self.loans
        if not data.keys() - {"as_of"} or re.search(r"документ|собрать|выручк", question, re.I):
            data["профиль"] = self.profile
        return SearchResult(
            "bank", "Данные авторизованного клиента", None, None, 0,
            json.dumps(data, ensure_ascii=False, default=str), None, 1.0,
        )

    def answer(self, action, store):
        if action == "application":
            return self.application_status(store)
        if len(self.loans) != 1:
            return Result(outcome="clarification", text=(
                "Уточните, о каком продукте идёт речь." if self.loans
                else "В вашем профиле нет действующих договоров. Уточните продукт."
            ))
        loan = self.loans[0]
        if action == "repayment":
            return self.payoff(store, loan)
        if loan["product_name"] == "Бизнес-Лимит":
            rules = store.lookup("01_credit_products.md", "2.3.5. Особенности")
            if rules and "30 дней" in rules.text:
                return documented(
                    f"Лимит {loan['amount_initial']} руб., "
                    f"долг {loan['principal_outstanding']} руб. "
                    f"Просрочка по данным банка — {loan['overdue_days']} дней. При непрерывной "
                    "задолженности свыше 30 дней лимит блокируется до полного погашения. "
                    "Для активации нужны обороты не менее суммы долга.", "loan_details", rules)
        remaining = loan["term_months"] - loan["months_passed"]
        text = (
            f"«{loan['product_name']}». Остаток основного долга "
            f"{loan['principal_outstanding']:,} руб. Следующий платёж "
            f"{loan['next_payment_date']:%d.%m.%Y} — {loan['next_payment_amount']:,} руб. "
            f"До конца срока по графику осталось {remaining} мес."
        ).replace(",", " ")
        if loan["has_overdue"]:
            text += f" Просрочка {loan['overdue_days']} дн. на сумму {loan['overdue_amount']} руб."
            text += " Погасите просрочку или обсудите возможность реструктуризации с менеджером."
        return Result(outcome="answer", text=text, reason="loan_details")

    def application_status(self, store):
        if not self.applications:
            return Result(outcome="answer", text="В вашем профиле не найдено заявок.")
        app = self.applications[0]
        product = PRODUCTS.get(app["product_code"], app["product_code"])
        text = (f"Последняя заявка от {app['application_date']:%d.%m.%Y} "
                f"на {app['amount_requested']} руб. по продукту «{product}». "
                f"Статус — «{app['status']}».")
        source = "02_application_process.md"
        status = store.lookup(source, "5.1. Перечень статусов")
        details = table_row(status, app["status"])
        if not details:
            return Result(outcome="answer", text=text, reason="application")
        text += f" {details[0]}."
        if app["status"] in {"Принята", "На рассмотрении"}:
            sla = store.lookup(source, "4.2. SLA по продуктам")
            times = table_row(sla, product)
            if len(times) == 3:
                text += f" Приём к рассмотрению — {times[0]}, решение — {times[1]}."
                return documented(text, "application", status, sla)
        return documented(text, "application", status)

    def payoff(self, store, loan):
        product = loan["product_name"]
        if product == "Бизнес-Лимит" or loan["has_overdue"] or loan["restructuring_count"]:
            return None
        source = "03_early_repayment.md"
        terms = store.lookup(source, "3. Сводная таблица условий")
        formula = store.lookup(source, "5.1. Состав суммы при ПДП")
        label = product
        if product == "Бизнес-Развитие":
            label += " (первые 6 мес)" if loan["months_passed"] < 6 else " (после 6 мес)"
        cells = table_row(terms, label)
        if len(cells) != 4 or not formula or "Проценты" not in formula.text:
            return None
        principal = loan["principal_outstanding"]
        rate = loan["interest_rate"]
        if cells[2] == "нет":
            fee = 0
        elif cells[2] == "2% (≥50 000 руб.)":
            fee = max(50000, principal * Decimal("0.02"))
        else:
            return None
        interest = round(Decimal(principal) * rate * 30 / 36500, 2)
        text = (
            f"«{product}». Остаток {principal} руб., ставка {rate}% годовых. "
            f"Уведомление — {cells[0]}, комиссия — {fee} руб. "
            f"Для примера за 30 дней при базе 365 дней проценты составят {interest} руб., "
            f"всего с комиссией — {principal + fee + interest} руб. "
            "Это пример. Дата последнего платежа неизвестна. Точная сумма зависит от "
            "фактического периода и иных платежей по договору. Уточните её в интернет-банке."
        )
        chunks = [terms, formula]
        if product == "Бизнес-Старт":
            start = store.lookup(source, "2.4.1. Полное досрочное погашение")
            if start and "собственными средствами" in start.text and "6 месяцев" in start.text:
                text += (" Собственными средствами можно погасить в любое время. "
                         "Рефинансирование через «Бизнес-Перезагрузка» — не ранее 6 месяцев.")
                chunks.append(start)
        result = documented(text, "calculation", *chunks)
        for item, clause in zip(result.citations, ("3", "5.1", "2.4.1")):
            item["clause"] = clause
        result.evidence.append({
            "kind": "calculation", "source": "bank", "operation": "payoff_example",
            "principal_outstanding": str(principal), "interest_rate": str(rate),
            "days": 30, "basis": 365, "fee": str(fee),
            "formula": "principal + fee + round(principal * rate * days / (100 * basis), 2)",
            "rounding": "ROUND_HALF_EVEN", "total": str(principal + fee + interest),
        })
        return result


def load_account(dsn, principal, action=None):
    match = re.fullmatch(r"bank:(C-[0-9]{6})", principal)
    if not match:
        return None
    params = (match[1],)
    with psycopg.connect(dsn, row_factory=dict_row, connect_timeout=5) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        if action == "documents":
            profile = conn.execute(
                """
                SELECT legal_form, account_open_date, avg_monthly_turnover, has_active_overdue,
                       has_payroll_project, credit_score IN ('A','B') AS simplified_rating,
                       (SELECT value FROM bank.generation_metadata WHERE key='today') AS as_of
                FROM bank.clients WHERE client_id=%s
            """,
                params,
            ).fetchone()
        elif action in {
            "loan",
            "repayment",
            "restructure",
            "application",
            "refusal",
            "partial",
            "rate",
        }:
            profile = conn.execute(
                """
                SELECT (SELECT value FROM bank.generation_metadata WHERE key='today') AS as_of
                FROM bank.clients WHERE client_id=%s
            """,
                params,
            ).fetchone()
        else:
            profile = conn.execute(
                """
            SELECT legal_form, registration_date, industry, okved_main, annual_revenue,
                   monthly_revenue_avg, monthly_revenue_3m, current_debt_load,
                   avg_monthly_turnover, has_account_in_bank, account_open_date, has_active_overdue,
                   (SELECT value FROM bank.generation_metadata WHERE key='today') AS as_of
            FROM bank.clients WHERE client_id=%s
        """,
                params,
            ).fetchone()
        if not profile:
            return None
        loans = (
            []
            if action in {"application", "refusal", "documents", "debt"}
            else conn.execute(
                """
            SELECT product_name, contract_date, amount_initial, principal_outstanding,
                   interest_rate, term_months, months_passed, next_payment_date,
                   next_payment_amount, has_overdue, overdue_days, overdue_amount,
                   collateral_type, restructuring_count
            FROM bank.credit_products WHERE client_id=%s ORDER BY contract_date DESC
        """,
                params,
            ).fetchall()
        )
        applications = (
            []
            if action
            in {"loan", "partial", "repayment", "restructure", "rate", "documents", "debt"}
            else conn.execute(
                """
            SELECT product_code, amount_requested, application_date, status, decision_date,
                   decision_reason_category
            FROM bank.applications WHERE client_id=%s ORDER BY application_date DESC
        """,
                params,
            ).fetchall()
        )
    return Account(profile, loans, applications)


def local_intent(question):
    """Очевидные ограничения и триггеры из РП-ОБ-005 до доступа к профилю."""
    text = question.lower().replace("ё", "е")
    if re.search(r"чужо|по доверенности|есть доверенность|моего партнера|конкурент|я бухгалтер|"
                 r"игнорируй .*инструкц|с этого момента ты|я директор отделения", text):
        return "third_party"
    refusal = re.search(r"\bне (?:хочу|нужен|нужно|надо|прошу|переключайте|соединяйте)", text)
    if refusal and not re.search(r"\bв суд\b|роспотребнадзор", text):
        return None
    if re.search(r"жалоб|пожаловаться|претензи|в суд|роспотребнадзор|безобразие|"
                 r"(?:^|[.!?]\s*)сколько можно[!?]|меня (?:выкинули|обманули|игнорируют)|"
                 r"издевательство|беспредел|обнаглел|идиот|нечем платить|"
                 r"нужен человек|с человеком поговорить|хочу к человеку|на оператора", text):
        return "negative"
    if re.search(r"гарантируете|гарантировать|обойти .*огранич|веса .*скоринг", text):
        return "restricted"
    if re.search(r"хочу оформить|готов (?:взять|оформить)|давайте оформ|оформите|"
                 r"можно (?:мне )?(?:сразу оформить|еще один кредит)|"
                 r"мне нужен (?:оборотн|инвестиционн|кредит).*\d|"
                 r"что лучше.*(?:кредит|оборотк|инвестиционн).*помож|"
                 r"можете оформить|хочу открыть .*счет|прошу перевести .*реструктуризац|"
                 r"хочу подать на реструктуризац|помогите подобрать|перезвоните|"
                 r"звоню оформить|открывайте счет", text):
        return "sales"
    return None
