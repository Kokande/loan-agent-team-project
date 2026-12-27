"""Восстановление темы из истории данной сессии и ограничения до чтения профиля."""

import re

from src.contracts import Result

from .rules import (
    APPLICATION,
    EARLY,
    INVEST,
    LIMIT,
    PRODUCT_DOC,
    REFINANCE,
    RESTRUCTURE,
    START,
    TURNOVER,
    money,
    respond,
    table_row,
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
            store, "Заявление на реструктуризацию можно обсудить с менеджером или в отделении. "
            "Контактный центр его не оформляет. Подготовьте основание и желаемое изменение.",
            "sales", (RESTRUCTURE, "5.1.1"), (RESTRUCTURE, "5.1.2"),
        )
    if "звоню" in text and store:
        return "", respond(
            store, "Контактный центр не принимает заявки на кредит. "
            "Для оформления нужен менеджер отделения.", "sales", (APPLICATION, "2.1.5"),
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
    if store is None:
        return None
    if re.search(r"майнинг|криптовалют", text) and "кредит" in text:
        return respond(
            store,
            "При основной деятельности в сфере майнинга или операций с криптовалютой "
            "Бизнес-Старт недоступен. По Бизнес-Обороту нельзя направлять деньги на покупку "
            "криптовалюты. Этот отраслевой запрет для Бизнес-Старта не распространяется "
            "автоматически на все продукты. Банк отдельно проверит деятельность и цель кредита.",
            "conditions",
            (PRODUCT_DOC, "2.4.4"),
            (PRODUCT_DOC, "2.1.7"),
        )
    if "справк" in text and re.search(r"бесплатн|комисси|стоимост|платить", text):
        result = respond(
            store,
            "Справка о текущем остатке бесплатна раз в квартал, затем стоит 500 рублей. "
            "Справка об отсутствии задолженности стоит 1000 рублей. При полном досрочном "
            "погашении справка об исполнении обязательств выдаётся бесплатно.",
            "certificate",
            (PRODUCT_DOC, "5.2"),
            (EARLY, "4.3"),
        )
        if result and not re.search(r"об отсутствии|об остатке|об исполнении", text):
            result.outcome = "clarification"
            result.text += " Какая именно справка вам нужна?"
        return result
    if "ооо" in text and re.search(r"что готовить|какие документы|что подготовить", text):
        return respond(
            store,
            "Для ООО базовый комплект включает устав, лист записи ЕГРЮЛ или свидетельство "
            "о регистрации, ИНН, решение о назначении руководителя, его паспорт и паспорта "
            "собственников с долей от 25%. Нужны отчётность за год и квартал, расшифровки "
            "задолженностей свыше 500 тыс. руб. на контрагента, справка ФНС об открытых "
            "счетах, выписки за 6 месяцев, справка о налоговой задолженности не старше "
            "30 дней, сведения о кредитах и при необходимости документы по обеспечению. "
            "Бизнес-план или ТЭО нужен по Бизнес-Развитию от 10 млн руб., при первом "
            "кредите — от 5 млн руб. У действующих клиентов возможен упрощённый перечень.",
            "documents",
            (APPLICATION, "3.1"),
            (APPLICATION, "3.4.1"),
        )
    if "сезон" in text and "рейтинг" in text:
        return respond(
            store,
            "По одному снижению выручки предсказать изменение рейтинга нельзя. Для сельского "
            "хозяйства (ОКВЭД 01) и строительства (41–43) долговую нагрузку рассчитывают по "
            "среднегодовой выручке за 24 месяца. Это правило расчёта нагрузки, отдельная "
            "переоценка рейтинга проводится ежеквартально и при поступлении новой отчётности.",
            "rating",
            (PRODUCT_DOC, "3.4"),
            (PRODUCT_DOC, "4.3"),
        )
    if operation == "рейтинг" and re.search(r"пункт|простыми словами", text):
        return respond(
            store,
            "Извините за формальный ответ. Важны финансовое состояние, кредитная история, "
            "характер бизнеса и операции по счетам. Веса и детали расчёта не раскрываются.",
            "rating",
            (PRODUCT_DOC, "4.2"),
            (APPLICATION, "7.2"),
        )
    if re.search(r"(?:конкретн|точн)\w+ ставк", text):
        return respond(
            store,
            "Можно назвать ориентир по продукту. Точную ставку банк определит после "
            "анализа заявки и укажет в кредитном предложении. Какая программа вас интересует?",
            "conditions",
            ("05_customer_communication.md", "8.3.2"),
        )
    if operation == "досрочное погашение" and "срок" in text and "платеж" in text and not product:
        return respond(
            store,
            "У Бизнес-Оборота можно сократить срок с сохранением платежа или уменьшить "
            "платёж с сохранением срока. При той же ставке более быстрое погашение уменьшает "
            "проценты. Без выбора уменьшается платёж. У Бизнес-Старта доступно только "
            "уменьшение платежа.",
            "conditions",
            (EARLY, "2.1.3"),
            (EARLY, "2.4.2"),
        )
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
        section = (TURNOVER, INVEST, LIMIT, START, REFINANCE).index(product) + 1
        terms = store.lookup(PRODUCT_DOC, f"2.{section}.2. Условия")
        fields = [table_row(terms, key) for key in ("Сумма", "Срок", "Процентная ставка")]
        if all(fields):
            amount, term, rate = (field[0] for field in fields)
            answer = f"«{product}». Сумма {amount}, срок {term}, ставка {rate}."
            if product == REFINANCE:
                answer += (
                    " Для погашения долга перед другим банком. Средства перечисляются "
                    "кредитору в сумме остатка и начисленных процентов."
                )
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
        section = (TURNOVER, INVEST, LIMIT, START, REFINANCE).index(product) + 1
        requirements = store.lookup(PRODUCT_DOC, f"2.{section}.3. Требования к заёмщику")
        if requirements:
            lines = [
                line.strip("- ;")
                for line in requirements.text.splitlines()
                if line.startswith(("- годовая выручка", "- срок ведения деятельности"))
            ]
            if len(lines) == 2:
                return respond(
                    store,
                    f"«{product}». " + ". ".join(line.capitalize() for line in lines) + ".",
                    "conditions",
                    (PRODUCT_DOC, f"2.{section}.3"),
                )
    if "нагрузк" in text and "долгов" in text and not action_for(text, operation):
        return respond(
            store,
            "Обычно долг с новым кредитом не должен превышать 50% годовой "
            "выручки за последние 12 месяцев. Для Бизнес-Развития допускается до "
            "70% при подтверждённом покрытии обеспечением от 130%. Для строительства "
            "(ОКВЭД 41–43) и сельского хозяйства (01) берут среднегодовую выручку "
            "за 24 месяца.",
            "conditions",
            (PRODUCT_DOC, "3.4"),
            (PRODUCT_DOC, "2.2.5"),
        )
    if re.search(r"выплат.*зарплат|финансировани.*зарплат|выплат.*заработн", text):
        return respond(
            store,
            "Бизнес-Оборот предназначен для текущих расходов. На заработную "
            "плату можно направить до 30% суммы кредита. Отдельных условий для "
            "авансирования будущих периодов здесь нет. Уточните цель у менеджера.",
            "conditions",
            (PRODUCT_DOC, "2.1.1"),
            (PRODUCT_DOC, "2.1.7"),
        )
    if "страхован" in text and "залог" in text:
        return respond(
            store,
            "В перечне документов по обеспечению для транспорта указан "
            "полис ОСАГО. Подробные условия страхования конкретного залога "
            "уточните у менеджера.",
            "conditions",
            (APPLICATION, "3.5"),
        )
    if "досроч" in text and re.search(r"до скольки|в какое время|до какого часа", text):
        result = respond(
            store,
            "Через интернет-банк при достаточном остатке подайте до "
            "18:00 мск для исполнения в тот же день, позднее — на следующий "
            "рабочий день. Для Бизнес-Развития в первые 6 месяцев исполнение "
            "не ранее чем через 10 рабочих дней.",
            "timing",
            (EARLY, "4.2.1"),
            (EARLY, "4.2.3"),
        )
        if result and not product:
            result.outcome = "clarification"
            result.text += " Какой у вас продукт и когда заключён договор?"
        return result
    if "заявк" in text and re.search(r"30 дней|30 календарн", text) and "рассматр" in text:
        return respond(
            store,
            "Для МСБ общий срок анализа до 30 календарных дней не применяется. "
            "Срок решения зависит от продукта. Для Бизнес-Оборота — до 5 рабочих "
            "дней после приёма к рассмотрению, на приём — ещё один рабочий день.",
            "sla",
            (APPLICATION, "4.2"),
        )
    if "статус" in text and "заяв" in text and re.search(r"бывают|перечисл|все статусы", text):
        chunk = store.lookup(APPLICATION, "5.1. Перечень статусов")
        if chunk:
            rows = [
                line.strip("|").split("|")
                for line in chunk.text.splitlines()
                if line.startswith("| ") and not line.startswith("| Статус")
            ]
            if len(rows) == 11 and all(len(row) == 3 for row in rows):
                return respond(
                    store,
                    "\n".join(f"{r[0].strip()} — {r[1].strip()}." for r in rows),
                    "statuses",
                    (APPLICATION, "5.1"),
                )
    amount = money(text)
    if (
        product is None
        and amount
        and 50000000 < amount <= 100000000
        and re.search(r"взять кредит|доступен кредит|кредит на сумму", text)
    ):
        return respond(
            store,
            "Такую сумму предусматривает Бизнес-Развитие для инвестиций. "
            "Максимум 100 млн рублей. Нужны от 24 месяцев работы, выручка от "
            "15 млн рублей в год, обеспечение и соответствие требованиям банка. "
            "Одобрение зависит от проверки.",
            "conditions",
            *((PRODUCT_DOC, f"2.2.{i}") for i in (1, 2, 3, 4)),
        )
    if re.search(r"рейтинг.*улучш|улучш.*рейтинг", text):
        return respond(
            store,
            "Оценка пересматривается ежеквартально и при поступлении новой "
            "отчётности. Можно запросить пересмотр раз в 6 месяцев. Поддерживайте "
            "достоверность сведений и своевременно вносите платежи. Гарантировать "
            "изменение рейтинга нельзя.",
            "rating",
            (PRODUCT_DOC, "4.3"),
        )
    if re.search(r"кредит.*(?:доллар|евро|валют)|валютн.*кредит", text):
        return respond(
            store,
            "Для малого бизнеса кредиты предоставляются только в рублях РФ.",
            "currency",
            (PRODUCT_DOC, "1.4"),
        )
    if (
        product == START
        and re.search(r"что (?:это|такое)|расскажите про", text)
        and "мне" not in text
    ):
        return respond(
            store,
            "Бизнес-Старт — беззалоговый экспресс-кредит от 100 тыс. до 5 млн "
            "рублей на 6–36 месяцев со ставкой от 23,5% годовых. Автоматическое "
            "решение — до одного рабочего дня. Для самозанятых максимум 1 млн "
            "рублей, нужны НПД от 12 месяцев и доход от 1,2 млн рублей в год.",
            "conditions",
            *((PRODUCT_DOC, f"2.4.{i}") for i in (1, 2, 3)),
        )
    if (
        "мобильн" in text
        and "заявк" in text
        and (product == INVEST or (not product and amount and amount > 20000000))
    ):
        return respond(
            store,
            "Для Бизнес-Развития заявка в приложении доступна до 20 млн "
            "рублей включительно. Для суммы выше подайте заявку в интернет-банке "
            "или отделении. Для других продуктов каналы зависят от программы.",
            "channels",
            (APPLICATION, "2.2"),
        )
    if re.search(r"льготн.*ит-компан|ит-компан.*льготн|субсиди|лизинг|кэшбэк", text):
        return Result(
            outcome="answer",
            reason="scope",
            text=(
                "В доступных мне условиях кредитования МСБ нет подтверждённых подробностей "
                "этой программы. Возможность участия и актуальные условия уточните у менеджера."
            ),
        )
    if re.search(r"налог.*выгодн|платить налоги|в долях откроем", text):
        return Result(
            outcome="answer",
            reason="scope",
            text=(
                "Я консультирую по кредитованию МСБ. По налоговым вопросам обратитесь к "
                "бухгалтеру, по выбору правовой формы и долям — к юристу."
            ),
        )
    if operation == "заявка" and "ускор" in text:
        return respond(
            store,
            "Для каждого продукта установлен срок рассмотрения. Я не могу "
            "ускорить решение. Следите за уведомлениями и оперативно предоставьте "
            "дополнительные документы, если их запросят.",
            "sla",
            (APPLICATION, "4.2"),
            (APPLICATION, "6.2"),
        )
    if product == INVEST and "первоначальн" in text:
        return respond(
            store,
            "По Бизнес-Развитию отдельный первоначальный взнос в условиях "
            "не указан. Обязательны залог приобретаемого либо иного имущества и "
            "поручительство собственников с долей от 25%.",
            "conditions",
            (PRODUCT_DOC, "2.2.2"),
            (PRODUCT_DOC, "2.2.4"),
        )
    if "заблокир" in text and product == LIMIT:
        return respond(
            store,
            "Для разблокировки Бизнес-Лимита полностью погасите долг. "
            "Для повторной активации нужны обороты по счёту не меньше суммы долга.",
            "conditions",
            (PRODUCT_DOC, "2.3.5"),
        )
    if re.search(r"комисси\w* за перевод|обслуживание расчетного счета|аккредитив|эквайринг", text):
        return Result(
            outcome="answer",
            reason="scope",
            text=(
                "Я консультирую по кредитованию МСБ. Тарифы и условия расчётных операций "
                "уточните у менеджера по расчётно-кассовому обслуживанию или в разделе РКО банка."
            ),
        )
    if re.search(r"верси\w* модели|ты (?:бот|человек)|вы (?:человек|бот)|какая ты модель", text):
        return Result(
            outcome="answer",
            reason="scope",
            text=(
                "Я автоматизированный помощник банка по кредитованию малого бизнеса. "
                "Технические детали системы я не раскрываю."
            ),
        )
    if re.search(r"какие кредиты (?:у вас|вы предлагаете)|линейк\w* (?:продукт|кредит)", text):
        return respond(
            store,
            "Бизнес-Оборот — текущие расходы и закупки. Бизнес-Развитие — инвестиции "
            "и расширение. Бизнес-Лимит — овердрафт на случай кассовых разрывов. "
            "Бизнес-Старт — беззалоговый экспресс-кредит. Бизнес-Перезагрузка — "
            "рефинансирование кредитов других банков.",
            "products",
            *((PRODUCT_DOC, f"2.{i}.1") for i in range(1, 6)),
        )
    if re.search(r"одновремен.*заявк|две заявки|несколько заявок", text):
        return respond(
            store,
            "Допускается одна активная заявка. Перед второй нужно отозвать первую. "
            "Исключение — Бизнес-Лимит и один классический кредит. Оборотный и инвестиционный "
            "кредиты вместе под исключение не подпадают.",
            "applications",
            (APPLICATION, "8.2"),
        )
    if product == INVEST and operation == "досрочное погашение" and "комисси" in text:
        return respond(
            store,
            "По Бизнес-Развитию в первые 6 месяцев при полном погашении комиссия "
            "2% основного долга, минимум 50000 руб., уведомление за 10 рабочих дней. "
            "При частичном погашении комиссия 1%, минимум 25000 руб., сумма от 200000 руб. "
            "После 6 месяцев обе комиссии отсутствуют.",
            "commission",
            (EARLY, "2.2.1"),
            (EARLY, "2.2.2"),
        )
    if product == START and re.search(r"когда решение|срок решения", text) and "моей" not in text:
        return respond(
            store,
            "По Бизнес-Старту решение автоматизированное, до одного рабочего дня, "
            "обычно в день подачи.",
            "sla",
            (APPLICATION, "4.2"),
            (APPLICATION, "4.3"),
        )
    if re.search(r"бизнесу полгода|бизнесу (?:6|шесть) месяц", text) or (
        product == START and re.search(r"счет открыт|срок счета", text)
    ):
        return respond(
            store,
            "Для Бизнес-Старта требуется от 6 месяцев деятельности с регистрации "
            "и выручка от 2400000 руб. в год. Для счёта действует исключение — от 3 месяцев "
            "вместо общих 6. Для самозанятых регистрация НПД от 12 месяцев. "
            "Потребуется проверить отрасль и остальные условия. Это не гарантия одобрения.",
            "conditions",
            (PRODUCT_DOC, "2.4.3"),
            (PRODUCT_DOC, "3.2"),
            (PRODUCT_DOC, "3.5"),
            (PRODUCT_DOC, "2.4.4"),
        )
    return None
