"""Учебный режим и просмотр результатов поиска через общий контракт агента."""

from src.contracts import Result


def demo_answer(question: str) -> Result:
    text = question.casefold()
    if "документ" in text:
        title = "Учебный пример. Подготовка кредитной заявки"
        answer = (
            "В учебном примере для заявки нужны сведения о компании, описание цели "
            "финансирования и финансовые документы. Точный перечень зависит от программы. [E1]"
        )
    elif "рассмотр" in text or "этап" in text:
        title = "Учебный пример. Этапы рассмотрения"
        answer = (
            "В учебном примере сначала проверяют комплектность заявки. Затем специалист "
            "оценивает сведения о бизнесе и при необходимости запрашивает уточнения. "
            "Решение принимает кредитор. [E1]"
        )
    else:
        return Result(
            outcome="clarification",
            text="В учебном режиме я могу рассказать о документах и этапах рассмотрения "
                 "заявки. Что вас интересует?",
        )
    return Result(outcome="answer", text=answer,
                  citations=[{"evidence_id": "E1", "title": title, "source": "demo"}])


def search_answer(evidence: list[dict]) -> Result:
    if not evidence:
        return Result(outcome="clarification", text="Фрагментов не найдено. Уточните запрос.")
    return Result(
        outcome="answer",
        text="\n\n".join(f"{item['text']} [{item['evidence_id']}]" for item in evidence),
        citations=[{k: v for k, v in item.items() if k not in {"text", "text_hash", "retrieved_at"}}
                   for item in evidence],
        evidence=evidence,
    )
