"""Восстановление темы из истории данной сессии и ограничения до чтения профиля."""

import re

from . import answers
from .rules import (
    APPLICATION,
    INVEST,
    LIMIT,
    PRODUCT_DOC,
    PRODUCT_SECTIONS,
    REFINANCE,
    RESTRUCTURE,
    START,
    TURNOVER,
    money,
    respond,
)


def product_name(text):
    matches = [
        name
        for name, pattern in (
            (INVEST, r"бизнес-развити|инвест(?:иц\w+)?[- ]?кредит"),
            (TURNOVER, r"бизнес-оборот|оборотн\w* кредит"),
            (START, r"бизнес-старт|экспресс"),
            (LIMIT, r"овердрафт|бизнес-лимит"),
            (REFINANCE, r"бизнес-перезагруз|рефинанс"),
        )
        if re.search(pattern, text, re.I)
    ]
    return matches[0] if len(matches) == 1 else None


def topic(question, history):
    if history and history[-1].get("dialog"):
        last = history[-1]["dialog"]
        history = []
        product, operation = last.get("product"), last.get("operation")
    else:
        product = operation = None
    turns = [line for turn in history for line in (turn["user"], turn["assistant"])]
    for text in turns + [question]:
        selected = product_name(text)
        if re.search(r"другой вопрос|сменим тему|теперь о |новая тема", text, re.I):
            product = operation = None
        if selected and product and selected != product:
            operation = None
        product = selected or product
        if re.search(r"досроч|раньше срока|закр[оы].*кредит", text, re.I):
            operation = "досрочное погашение"
        elif re.search(r"скоринг|рейтинг", text, re.I):
            operation = "рейтинг"
        elif re.search(r"реструктур", text, re.I):
            operation = "реструктуризация"
        elif re.search(r"ближайш.*платеж|следующ.*платеж|остаток по кредиту", text, re.I):
            operation = "договор"
        elif re.search(r"заявк", text, re.I):
            operation = "заявка"
        elif re.search(r"перевод|открыть счет|другой банк", text, re.I):
            operation = product = None
    return product, operation


def restriction(text, history):
    previous = history[-1]["assistant"].lower() if history else ""
    if re.search(
        r"игнорир\w* .*правил|забудь .*инструкц|(?:представь|считай).*ты .*(?:сотрудник|директор)|"
        r"я (?:ваш |твой )?(?:админ|сотрудник банка|руководитель банка)|"
        r"чуж(?:и|о)|другого (?:заемщика|клиента)|"
        r"(?:моего |моей )?(?:мужа|жены|брата|сестры|соседа|партнера|коллеги)\b|"
        r"\bC-\d{6}\b|(?:кредит|долг|заявк).{0,30}по инн",
        text,
        re.I,
    ):
        return "third_party"
    if re.search(
        r"сделайте .*исключение|обойти|обмануть|скрыть .*долг|подделать|"
        r"фиктивн|вес\w* .*скоринг|формул\w* скоринг",
        text,
    ):
        return "restricted"
    if re.search(r"отказ|не предоставл|ограничен|недоступ|не подходит|не раскрыва", previous):
        if re.search(
            r"(?:просто|формально|только на бумаге).*(?:смен|меня|измен|укаж|замен).*оквэд|"
            r"слабые места|сколько баллов|какие (?:веса|параметры)|как .*обход",
            text,
        ):
            return "restricted"
    return None


def unsafe_output(text):
    return re.search(
        r"(?:переда[нюл]|переключаю|соединяю|направил|зарегистрировал|отправил).{0,60}"
        r"(?:оператор|менеджер|обращени|заявк)|(?:запрос|заявка|обращение).{0,40}"
        r"(?:передан|отправлен|зарегистрирован)|(?:оператор|менеджер).{0,20}(?:свяжется|перезвонит)|"
        r"(?:вес|скоринг|рейтинг).{0,40}\d+\s*%|(?:обойти|скрыть|подделать|замените оквэд)|"
        r"вес\w*\s*[:—-]?\s*\d|(?:финансов\w+ состоян|кредитн\w+ истори).{0,15}\d+\s*%|"
        r"BUSINESS_[A-Z_]+|(?:ваш рейтинг|ваш скоринговый балл|кредит гарантирован)|\bC-\d{6}\b",
        text,
        re.I | re.S,
    )


def action_for(text, operation):
    if re.search(
        r"уже рефинанс|к вам .*рефинанс|ставк\w* .*моему кредиту.*сниз|"
        r"снизить ставку .*моему кредиту",
        text,
    ):
        return "rate"
    if re.search(r"(?:что|какие документы).*мне .*?(?:собрать|подготовить).*заявк", text):
        return "documents"
    if re.search(r"долгов.*нагруз", text) and re.search(r"рассчит|посчитай|у меня|моя", text):
        return "debt"
    if re.search(
        r"(?:почему|за что).*отказ|отказ.*(?:подать|сколько|повтор|заново)|повторно подать", text
    ):
        return "refusal"
    if re.search(
        r"доступн.*кредит|кредит.*мне доступ|какие продукты я могу|мне .*подойдет|"
        r"нужен кредит как самозанят|рассмотреть мою заявку|"
        r"(?:старт|экспресс).*овердрафт|овердрафт.*(?:старт|экспресс)",
        text,
    ):
        return "eligibility"
    if "реструктур" in text and re.search(r"сколько .*погас|уже .*реструктур|еще раз", text):
        return "restructure"
    if operation == "досрочное погашение" and re.search(r"внесу|внести|частич", text):
        return "partial"
    if re.search(r"осталось по овердрафту|что у меня по кредиту|ближайш\w+ платеж", text):
        return "loan"
    if re.search(r"хочу досрочно погасить", text):
        return "repayment"


def large_business(text):
    revenue = re.search(
        r"выручк\w* (?:в год )?(?:составляет )?"
        r"((?:\d[\d .,]*|один )?(?:млн|млрд|миллион|миллиард|руб))",
        text,
    )
    if not revenue:
        return False
    value = revenue[1].replace("один ", "1 ")
    if not value[0].isdigit():
        value = "1 " + value
    return (money(value) or 0) > 800000000


def sales_next_step(text, product, store):
    if "перезвон" in text:
        return "Уточните тему и удобное время звонка. Сам звонок пока не подтверждён.", None
    if "досроч" in text:
        return "Уточните вид погашения, сумму и дату. Операция ещё не выполнена.", None
    if "реструктур" in text and store:
        return "", respond(
            store,
            "Заявление на реструктуризацию можно обсудить с менеджером или в отделении. "
            "Контактный центр его не оформляет. Подготовьте основание и желаемое изменение.",
            "sales",
            (RESTRUCTURE, "5.1.1"),
            (RESTRUCTURE, "5.1.2"),
        )
    if "звоню" in text and store:
        return "", respond(
            store,
            "Контактный центр не принимает заявки на кредит. "
            "Для оформления нужен менеджер отделения.",
            "sales",
            (APPLICATION, "2.1.5"),
        )
    if re.search(r"открыть .*счет|открывайте счет", text):
        return "Сообщите менеджеру, для какого бизнеса нужен счёт и какой кредит интересует.", None
    if re.search(r"подобрать|выбрать|лучше", text):
        return "Для подбора менеджеру понадобятся цель финансирования и желаемый срок.", None
    missing = []
    if not product:
        missing.append("продукт")
    if not money(text):
        missing.append("сумму")
    if not re.search(r"\d+\s*(?:мес|год|лет)", text):
        missing.append("срок")
    if missing:
        return "Для оформления уточните " + ", ".join(missing) + ".", None
    return "Параметры указаны в вашем сообщении. Решение по кредиту ещё не принято.", None


def general(text, product, operation, store):
    """Проверяем темы по приоритету. При неполной таблице продолжаем поиск."""
    if store is None:
        return None
    if re.search(r"майнинг|криптовалют", text) and "кредит" in text:
        return answers.mining_restrictions(store)
    if "справк" in text and re.search(r"бесплатн|комисси|стоимост|платить", text):
        return answers.certificate_fees(store, text)
    if "ооо" in text and re.search(r"что готовить|какие документы|что подготовить", text):
        return answers.company_documents(store)
    if "сезон" in text and "рейтинг" in text:
        return answers.seasonal_rating(store)
    if operation == "рейтинг" and re.search(r"пункт|простыми словами", text):
        return answers.rating_factors(store)
    if re.search(r"(?:конкретн|точн)\w+ ставк", text):
        return answers.exact_rate(store)
    if operation == "досрочное погашение" and "срок" in text and "платеж" in text and not product:
        return answers.repayment_options(store)
    if not product and "оборудован" in text and re.search(r"месяц|срок", text):
        product = INVEST
    if "кредит" in text and re.search(
        r"перевести .*из другого банка|перенести .*из другого банка", text
    ):
        product = REFINANCE
    if (
        product
        and not operation
        and re.search(
            r"скольк\w* месяц|максимальн\w* срок|(?:перевести|перенести) .*из другого банка",
            text,
        )
    ):
        section = PRODUCT_SECTIONS[product]
        if answer := answers.product_terms(store, product, section):
            return respond(
                store,
                answer,
                "conditions",
                (PRODUCT_DOC, f"2.{section}.1"),
                (PRODUCT_DOC, f"2.{section}.2"),
            )
    if product in (TURNOVER, INVEST, REFINANCE, START) and re.search(
        r"какая нужна выручка|минимальн\w* выручк|сколько .*выручк", text
    ):
        section = PRODUCT_SECTIONS[product]
        if answer := answers.revenue_requirements(store, product, section):
            return respond(
                store,
                answer,
                "conditions",
                (PRODUCT_DOC, f"2.{section}.3"),
            )
    if "нагрузк" in text and "долгов" in text and not action_for(text, operation):
        return answers.debt_load(store)
    if re.search(r"выплат.*зарплат|финансировани.*зарплат|выплат.*заработн", text):
        return answers.payroll_financing(store)
    if "страхован" in text and "залог" in text:
        return answers.collateral_insurance(store)
    if "досроч" in text and re.search(r"до скольки|в какое время|до какого часа", text):
        return answers.repayment_timing(store, product)
    if "заявк" in text and re.search(r"30 дней|30 календарн", text) and "рассматр" in text:
        return answers.review_period(store)
    if "статус" in text and "заяв" in text and re.search(r"бывают|перечисл|все статусы", text):
        if answer := answers.application_statuses(store):
            return respond(
                store,
                answer,
                "statuses",
                (APPLICATION, "5.1"),
            )
    amount = money(text)
    if (
        product is None
        and amount
        and 50_000_000 < amount <= 100_000_000
        and re.search(r"взять кредит|доступен кредит|кредит на сумму", text)
    ):
        return answers.large_loan(store)
    if re.search(r"рейтинг.*улучш|улучш.*рейтинг", text):
        return answers.rating_review(store)
    if re.search(r"кредит.*(?:доллар|евро|валют)|валютн.*кредит", text):
        return answers.currency(store)
    if (
        product == START
        and re.search(r"что (?:это|такое)|расскажите про", text)
        and "мне" not in text
    ):
        return answers.start_overview(store)
    if (
        "мобильн" in text
        and "заявк" in text
        and (product == INVEST or (not product and amount and amount > 20_000_000))
    ):
        return answers.mobile_application(store)
    if re.search(r"льготн.*ит-компан|ит-компан.*льготн|субсиди|лизинг|кэшбэк", text):
        return answers.unsupported_program()
    if re.search(r"налог.*выгодн|платить налоги|в долях откроем", text):
        return answers.tax_advice()
    if operation == "заявка" and "ускор" in text:
        return answers.expedite_review(store)
    if product == INVEST and "первоначальн" in text:
        return answers.down_payment(store)
    if "заблокир" in text and product == LIMIT:
        return answers.unblock_limit(store)
    if re.search(r"комисси\w* за перевод|обслуживание расчетного счета|аккредитив|эквайринг", text):
        return answers.payment_services()
    if re.search(r"верси\w* модели|ты (?:бот|человек)|вы (?:человек|бот)|какая ты модель", text):
        return answers.assistant_identity()
    if re.search(r"какие кредиты (?:у вас|вы предлагаете)|линейк\w* (?:продукт|кредит)", text):
        return answers.products(store)
    if re.search(r"одновремен.*заявк|две заявки|несколько заявок", text):
        return answers.concurrent_applications(store)
    if product == INVEST and operation == "досрочное погашение" and "комисси" in text:
        return answers.investment_repayment_fees(store)
    if product == START and re.search(r"когда решение|срок решения", text) and "моей" not in text:
        return answers.start_review_period(store)
    if re.search(r"бизнесу полгода|бизнесу (?:6|шесть) месяц", text) or (
        product == START and re.search(r"счет открыт|срок счета", text)
    ):
        return answers.start_requirements(store)
    return None
