"""Проверки по редакции 01.03.2026. None означает нехватку данных."""

import calendar
import re
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from .bank import PRODUCTS, documented, table_row

PRODUCT_DOC = "01_credit_products.md"
APPLICATION = "02_application_process.md"
EARLY = "03_early_repayment.md"
RESTRUCTURE = "04_restructuring.md"
TURNOVER, INVEST, LIMIT, START, REFINANCE = PRODUCTS.values()
PRODUCT_SECTIONS = {TURNOVER: 1, INVEST: 2, LIMIT: 3, START: 4, REFINANCE: 5}
ACTIVE = {"Принята", "На рассмотрении", "Требуется уточнение", "Одобрена", "Одобрена с условиями"}


def shift(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def check_reapplication_date(app, today):
    decision = app.get("decision_date")
    if not decision or not today or decision > today:
        return None, None
    days = (
        60
        if app["product_code"] == "BUSINESS_START"
        else {
            "calculated": 30,
            "scoring": 90,
            "qualitative": 90,
        }.get(app.get("decision_reason_category"))
    )
    if days is None:
        return None, None
    earliest = decision + timedelta(days=days)
    return today >= earliest, earliest


def check_stop_factors(account, today):
    refusals = [a for a in account.applications if a["status"] == "Отказана"]
    count = sum(
        shift(today, -12) < a["decision_date"] <= today for a in refusals if a.get("decision_date")
    )
    if count >= 3 or any(
        loan["overdue_days"] > 30 for loan in account.loans if loan["has_overdue"]
    ):
        return False, count
    return (None if any(not a.get("decision_date") for a in refusals) else True), count


def calculate_debt_load(profile, amount, product, coverage=None):
    revenue = profile.get("annual_revenue")
    if str(profile.get("okved_main", ""))[:2] in {"01", "41", "42", "43"}:
        revenue = profile.get("average_annual_revenue_24m")
    if (
        not revenue
        or revenue < 0
        or amount is None
        or amount < 0
        or profile.get("current_debt_load") is None
    ):
        return None, None
    ratio = Decimal(profile["current_debt_load"] + amount) * 100 / Decimal(revenue)
    if product == INVEST and 50 < ratio <= 70:
        return (None if coverage is None else coverage >= 130), ratio
    return ratio <= 50, ratio


def check_restructuring(loan):
    if loan.get("restructuring_count") is None or loan.get("overdue_days") is None:
        return None, None
    days = loan["overdue_days"]
    if loan["restructuring_count"] >= 2 or days > 90:
        return False, None
    if loan.get("months_passed", 0) < 3:
        return None, None
    if days >= 30:
        if not loan.get("overdue_amount"):
            return None, None
        return True, (Decimal(loan["overdue_amount"]) * Decimal(".30")).quantize(
            Decimal(".01"), rounding=ROUND_CEILING
        )
    return True, None


def compatible(product, other):
    return {product, other} == {LIMIT, TURNOVER} or {product, other} == {LIMIT, INVEST}


def check_product_eligibility(account, product, today):
    p = account.profile
    months, minimum = {
        START: (6, 2400000),
        LIMIT: (12, None),
        TURNOVER: (12, 6000000),
        INVEST: (24, 15000000),
        REFINANCE: (18, 10000000),
    }[product]
    checks = {}

    def threshold(label, value, target):
        checks[label] = None if value is None else value >= target

    if p.get("legal_form") == "Самозанятый":
        checks["для самозанятых доступен только Бизнес-Старт"] = product == START
        months, minimum = 12, 1200000
    for field, term, label in (
        ("registration_date", months, "срок деятельности"),
        ("account_open_date", 3 if product == START else 6, "срок счёта"),
    ):
        d = p.get(field)
        checks[f"{label} от {term} мес."] = today >= shift(d, term) if d else None
    if minimum:
        threshold(f"выручка от {minimum} руб.", p.get("annual_revenue"), minimum)
    else:
        threshold("обороты от 500000 руб. в месяц", p.get("avg_monthly_turnover"), 500000)
    if product == START:
        checks["уже оформлен Бизнес-Старт"] = not any(
            loan["product_name"] == START for loan in account.loans
        )
        code = p.get("okved_main")
        checks[f"ограничение по ОКВЭД {code or ''}"] = (
            not re.match(r"^(?:64|65|66|92|02|47\.73|46\.35)(?:\.|$)", code) if code else None
        )
        if re.search(r"криптовалют|майнинг|оптов.*табачн", p.get("industry", ""), re.I):
            checks["ограничение по отрасли"] = False
        debt = p.get("current_debt_load")
        checks["обязательства до 3000000 руб."] = None if debt is None else debt <= 3000000
    if product in (LIMIT, START):
        checks["несовместимость Бизнес-Старт и Бизнес-Лимит"] = not any(
            {product, loan["product_name"]} == {LIMIT, START} for loan in account.loans
        )
    active = [a for a in account.applications if a["status"] in ACTIVE]
    checks["уже есть активная заявка"] = len(active) < 2 and all(
        compatible(product, PRODUCTS.get(a["product_code"])) for a in active
    )
    checks["стоп-фактор по просрочке или числу отказов"] = check_stop_factors(account, today)[0]
    return checks


def respond(store, text, reason, *refs):
    chunks = []
    for source, clause in refs:
        chunk = store.lookup(source, f"# {clause}. ")
        if not chunk or chunk.revision != "Редакция от 01.03.2026 (действующая)":
            return None
        chunks.append(chunk)
    result = documented(text, reason, *chunks)
    for citation, evidence, (_, clause) in zip(result.citations, result.evidence, refs):
        citation["clause"] = evidence["clause"] = clause
    return result


def money(text):
    matches = re.findall(
        r"(?<![\d.,-])(\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?)\s*"
        r"(тыс|миллион|миллиард|млрд|млн|руб|₽)",
        text.lower(),
    )
    if len(matches) != 1 or len(matches[0][0]) > 24:
        return None
    raw, unit = matches[0]
    value = Decimal("".join(raw.split()).replace(",", ".")) * {
        "тыс": 1000,
        "млрд": 1000000000,
        "миллиард": 1000000000,
        "миллион": 1000000,
        "млн": 1000000,
    }.get(unit, 1)
    if 0 < value < 10**15 and value == value.quantize(Decimal(".01")):
        return value
    return None


def _simplified_documents(profile, today, store):
    if not (
        profile.get("account_open_date")
        and today > shift(profile["account_open_date"], 12)
        and profile.get("simplified_rating")
        and (profile.get("avg_monthly_turnover") or 0) >= 500000
        and not profile.get("has_active_overdue")
    ):
        return None
    text = (
        "По данным профиля возможен упрощённый перечень. Нужно подтвердить обороты "
        "за последние 6 месяцев. Подготовьте паспорт руководителя или ИП, для ООО — "
        "паспорта собственников с долей от 25%, если ранее не сдавали, отчётность за "
        "последний квартал, справку о налоговой задолженности, сведения о кредитах в "
        "других банках и при необходимости документы по обеспечению."
    )
    if profile.get("has_payroll_project"):
        text += (
            " Если зарплатный проект действует от 12 месяцев, выписки из иных банков "
            "нужны за 3 месяца, справка ФНС об открытых счетах не нужна."
        )
    return respond(
        store, text, "documents", *((APPLICATION, n) for n in ("3.4.1", "3.4.2", "3.4.3"))
    )


def _debt_load_answer(profile, question, product, store):
    amount = money(question)
    allowed, ratio = calculate_debt_load(profile, amount, product)
    if ratio is None:
        detail = "Для расчёта нужны сумма кредита, текущий долг и выручка за нужный период."
    else:
        detail = (
            f"С учётом {amount} руб. нагрузка составит {ratio:.2f}%. "
            + {
                True: "Лимит соблюдён.",
                False: "Лимит превышен.",
                None: "Необходимо подтвердить покрытие обеспечения.",
            }[allowed]
        )
    return respond(
        store,
        detail + " Обычно предел 50% годовой выручки. Для Бизнес-Развития "
        "при покрытии от 130% — до 70%. Для строительства и сельского хозяйства "
        "нужна среднегодовая выручка за 24 месяца.",
        "debt",
        (PRODUCT_DOC, "3.4"),
        (PRODUCT_DOC, "2.2.5"),
    )


def _reapplication_answer(account, product, today, store):
    app = next(
        (
            a
            for a in account.applications
            if a["status"] == "Отказана"
            and (not product or PRODUCTS.get(a["product_code"]) == product)
        ),
        None,
    )
    if not app:
        return None
    passed, earliest = check_reapplication_date(app, today)
    category = {
        "scoring": "скоринговая",
        "calculated": "расчётная",
        "qualitative": "качественная",
        "formal": "формальная",
    }.get(app.get("decision_reason_category"))
    if not category:
        return None
    text = f"Категория отказа — {category}. "
    if category == "скоринговая":
        text += "Параметры модели не раскрываются. "
    if earliest:
        days = (earliest - app["decision_date"]).days
        left = (earliest - today).days
        text += (
            f"Решение от {app['decision_date']:%d.%m.%Y}. Для "
            f"«{PRODUCTS[app['product_code']]}» срок {days} календарных дней "
            f"истекает {earliest:%d.%m.%Y}. "
        )
        text += "Срок уже прошёл. " if passed else f"Осталось {left} дн. на {today:%d.%m.%Y}. "
        if category == "скоринговая" and days == 90:
            text += "Возможна также подача после планового пересмотра рейтинга. "
    elif category == "формальная" and app["product_code"] != "BUSINESS_START":
        text += "Можно подать после устранения формальных оснований. "
    else:
        return None
    _, count = check_stop_factors(account, today)
    text += f"За 12 месяцев отказов — {count}. Три и более являются стоп-фактором."
    return respond(
        store,
        text,
        "reapplication",
        (APPLICATION, "8.1"),
        (APPLICATION, "8.3"),
        (APPLICATION, "7.2"),
    )


def _eligibility_detail(name, checks):
    failed = [label for label, ok in checks.items() if ok is False]
    unknown = [label for label, ok in checks.items() if ok is None]
    detail = (
        "не выполнено — " + ", ".join(failed)
        if failed
        else "явных препятствий по проверенным данным нет"
    )
    if unknown:
        detail += ". Нужно уточнить — " + ", ".join(unknown)
    if name == START and not failed and not unknown:
        detail += ". Исключение по счёту — от 3 месяцев, для бизнеса — от 6 месяцев"
    return f"{name} — {detail.rstrip('.')}."


def _eligibility_answer(account, question, product, today, store):
    existing = {loan["product_name"] for loan in account.loans}
    if (
        not product
        and re.search(r"овердрафт|бизнес-лимит", question)
        and re.search(r"экспресс|бизнес-старт", question)
        and existing & {LIMIT, START}
    ):
        return respond(
            store,
            "Бизнес-Старт и Бизнес-Лимит несовместимы. Пока действует один "
            "из них, оформить второй нельзя.",
            "rejection",
            (PRODUCT_DOC, "2.3.5"),
        )
    self_employed = account.profile["legal_form"] == "Самозанятый"
    if self_employed:
        names = [START]
    elif product:
        names = [product]
    else:
        names = list(PRODUCTS.values())

    refs = [(PRODUCT_DOC, n) for n in ("1.3", "3.5", "3.6", "2.3.5", "2.4.4", "2.4.6")]
    refs.append((APPLICATION, "8.2"))
    lines = []
    evaluations = {}
    for name in names:
        refs.append((PRODUCT_DOC, f"2.{PRODUCT_SECTIONS[name]}.3"))
        checks = check_product_eligibility(account, name, today)
        evaluations[name] = checks
        lines.append(_eligibility_detail(name, checks))
    lines.append(
        "Это предварительная проверка. Нет данных обо всех стоп-факторах, "
        "включая банкротство. Решение принимает банк после проверки."
    )
    reason = "eligibility"
    if self_employed and any(value is False for value in evaluations[START].values()):
        reason = "rejection"
    result = respond(store, "\n".join(lines), reason, *refs)
    if result:
        result.evidence.append(
            {
                "kind": "rule",
                "source": "bank",
                "as_of": account.profile["as_of"],
                "revision": result.citations[0]["revision"],
                "conditions": evaluations,
            }
        )
    return result


def _rate_answer(loan, store):
    text = (
        f"По вашему договору «{loan['product_name']}» ставка {loan['interest_rate']}%. "
        "Бизнес-Перезагрузка предназначена для долгов перед другими банками. "
        "Через неё нельзя рефинансировать наш кредит. При подтверждённых трудностях "
        "можно обсудить реструктуризацию. Снижение ставки ограничено 3 п.п. и "
        "минимальной ставкой продукта. Решение принимает кредитный комитет."
    )
    refs = [(PRODUCT_DOC, "2.5.1"), (RESTRUCTURE, "2.1"), (RESTRUCTURE, "3.4.2")]
    if loan["product_name"] == TURNOVER and loan["interest_rate"] <= Decimal("18.5"):
        text += " Для Бизнес-Оборота минимум 18,5%, ниже него снизить ставку нельзя."
        refs.append((PRODUCT_DOC, "2.1.2"))
    return respond(store, text, "rejection", *refs)


def _restructuring_answer(loan, store):
    allowed, amount = check_restructuring(loan)
    text = (
        f"Реструктуризаций по договору — {loan['restructuring_count']}, максимум две. "
        "Каникулы допускаются один раз за календарный год, продление — один раз за договор. "
    )
    if allowed is False:
        text += "В рамках этого регламента реструктуризация недоступна."
    elif allowed is None:
        text += "Нужно уточнить данные и основания, включая чрезвычайные обстоятельства."
    elif amount:
        text += (
            f"Просрочка {loan['overdue_days']} дней, {loan['overdue_amount']} руб. "
            f"К подаче нужно погасить минимум 30% — {amount} руб. Это не гарантия одобрения."
        )
    else:
        text += "Потребуется подтвердить основания и проверить остальные ограничения."
    return respond(
        store,
        text,
        "restructuring",
        *((RESTRUCTURE, n) for n in ("4.1", "4.2", "4.3.2", "4.3.3")),
    )


def _partial_repayment_answer(loan, question, store):
    amount = money(question)
    if amount is None or loan["has_overdue"] or loan["restructuring_count"]:
        return None
    name = loan["product_name"]
    terms = store.lookup(EARLY, "3. Сводная таблица условий")
    label = name
    if name == INVEST:
        label += " (первые 6 мес)" if loan["months_passed"] < 6 else " (после 6 мес)"
    cells = table_row(terms, label)
    if len(cells) != 4 or name == LIMIT or amount >= loan["principal_outstanding"]:
        return None
    minimum = money(cells[1])
    if minimum is None:
        return None
    text = f"«{name}». Минимум для частичного погашения — {minimum} руб. "
    if amount < minimum:
        text += "Указанная сумма меньше минимума."
    else:
        fee = (
            max(25000, amount * Decimal(".01"))
            if name == INVEST and loan["months_passed"] < 6
            else 0
        )
        text += (
            f"На основной долг пойдёт {amount} руб., комиссия {fee} руб. "
            f"Останется {loan['principal_outstanding'] - amount} руб. долга. "
            "Дополнительно спишут проценты с последнего платежа. "
            "Без даты точный итог неизвестен."
        )
    refs = [(EARLY, "3"), (EARLY, "5.2")]
    if name == INVEST:
        refs.append((EARLY, "2.2.2"))
    if name == TURNOVER and amount >= minimum:
        text += " По умолчанию уменьшится платёж, можно выбрать сокращение срока."
        refs.append((EARLY, "2.1.3"))
    return respond(store, text, "partial", *refs)


def personal(account, action, store, question, product):
    snapshot = account.profile.get("as_of")
    if not snapshot:
        return None
    today = date.fromisoformat(snapshot)
    if action == "documents":
        return _simplified_documents(account.profile, today, store)
    if action == "debt":
        return _debt_load_answer(account.profile, question, product, store)
    if action == "refusal":
        return _reapplication_answer(account, product, today, store)
    if action == "eligibility":
        return _eligibility_answer(account, question, product, today, store)
    if len(account.loans) != 1:
        return account.answer("loan", store)
    loan = account.loans[0]
    if action == "rate":
        return _rate_answer(loan, store)
    if action == "restructure":
        return _restructuring_answer(loan, store)
    if action == "partial":
        return _partial_repayment_answer(loan, question, store)
    return None
