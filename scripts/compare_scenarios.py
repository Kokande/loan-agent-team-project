"""Сопоставление отчёта после --review с исходным прогоном, включая пропуски."""

import argparse
import csv
from collections import Counter
from pathlib import Path

from score_scenarios import read_rows


def export(previous, current, labels, output):
    transitions = Counter()
    with output.open("x", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file, delimiter=";")
        writer.writerow([
            "ID", "Категория", "С историей", "Маршрут до", "Маршрут после", "Исход",
            "Причина", "Отклонения", "Оценка до", "Оценка модели", "Комментарий модели",
            "Время до, с", "Время после, с", "Вызовы", "Вход", "Выход", "Всего токенов",
            "Полный замер", "Токены оценки", "Оценка из файла", "Вопрос", "Ответ", "Ссылки",
        ])
        for key in sorted(previous.keys() | current.keys()):
            old, row = previous.get(key, {}), current.get(key, {})
            usage, judge = row.get("usage", {}), row.get("judge", {})
            new_route = row.get("route_check", "missing")
            old_route = old.get("route_check", "missing")
            transitions[old_route, new_route] += 1
            question = row.get("question") or ""
            if not question and row.get("history"):
                question = row["history"][-1]["text"]
            values = [
                key, row.get("category"), bool(row.get("history")), old_route, new_route,
                row.get("outcome"), row.get("reason") or row.get("error") or row.get("skipped"),
                ", ".join(f"{e['attempt']} {e['code']}" for e in row.get("checks", [])),
                labels.get(key), {True: "Да", False: "Нет"}.get(judge.get("supported"), "Нет оценки"),
                judge.get("reason") or row.get("judge_error"), old.get("seconds"), row.get("seconds"),
                usage.get("calls"), usage.get("prompt_tokens"), usage.get("completion_tokens"),
                usage.get("total_tokens"), usage.get("complete"),
                row.get("judge_usage", {}).get("total_tokens"), row.get("judge_reused"),
                question, row.get("text"),
                ", ".join(c["source"] + ("#" + c["clause"] if c.get("clause") else "")
                          for c in row.get("citations", [])),
            ]
            writer.writerow(
                "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@"))
                else v for v in values
            )
    return transitions


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous", type=Path)
    parser.add_argument("current", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--labels", type=Path, help="Исходная таблица с колонками ID и Оценка")
    args = parser.parse_args()
    labels = {}
    if args.labels:
        with args.labels.open(encoding="utf-8-sig", newline="") as file:
            labels = {r["ID"]: r["Оценка"] for r in csv.DictReader(file, delimiter=";")}
    result = export(read_rows(args.previous), read_rows(args.current), labels, args.output)
    for (before, after), count in sorted(result.items()):
        print(before, "→", after, count)
