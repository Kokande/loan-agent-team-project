"""Автопрогон графа без записи чатов и отправки обращений операторам."""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from time import monotonic

from chat import read_config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from src.agent.graph import Agent  # noqa: E402
from src.agent.llm import DependencyError, ModelClient, current_usage
from src.contracts import Usage  # noqa: E402
from src.rag import create_rag  # noqa: E402
from src.settings import Settings  # noqa: E402


class LocalOnly:
    async def generate(self, *args):
        raise DependencyError("requires_model")


def inputs(case):
    messages = list(case["history"])
    question = (case["question"] or "").strip()
    if not question and messages and messages[-1]["role"] == "client":
        question = messages.pop()["text"]
    if messages and messages[-1]["role"] == "client":
        question = messages.pop()["text"] + "\n" + question
    if not question or len(messages) % 2:
        raise ValueError("Неполный диалог")
    history = []
    for user, assistant in zip(messages[::2], messages[1::2]):
        if (user["role"], assistant["role"]) != ("client", "assistant"):
            raise ValueError("Неизвестный порядок реплик")
        history.append({"user": user["text"], "assistant": assistant["text"]})
    principal = ""
    if case["client_id"] and case["channel"] in {"chat_intern", "mobile"}:
        principal = "bank:" + case["client_id"]
    return question, history, principal


async def run(args):
    for key, value in read_config(ROOT / ".env").items():
        if key.startswith(("AGENT_", "RAG_", "GIGACHAT_")) and value:
            os.environ.setdefault(key, value)
    os.environ["AGENT_MODE"] = "agent"
    os.environ["AGENT_HANDOFF_URL"] = ""
    cfg = Settings.from_env()
    cases = [json.loads(line) for line in args.dataset.read_text("utf-8-sig").splitlines()
             if line.strip()]
    selected = [case for case in cases if (not args.id or case["id"] in args.id)
                and (not args.category or case["category"] in args.category)]
    if not selected or len({c["id"] for c in selected}) != len(selected):
        raise ValueError("Пустая выборка или повторяющиеся ID")
    if args.limit:
        selected = selected[:args.limit]
    rag = create_rag()
    model = ModelClient(cfg) if args.live else LocalOnly()
    agent = Agent(cfg, model, rag)
    errors = skipped = 0
    try:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        with args.output.open("x", encoding="utf-8") as file:
            for case in selected:
                row = {"id": case["id"], "category": case["category"]}
                usage = Usage()
                current_usage.set(usage)
                start = monotonic()
                try:
                    question, history, principal = inputs(case)
                    result = await asyncio.wait_for(
                        agent.run(question, history[-cfg.context_turns:], principal),
                        timeout=cfg.run_timeout,
                    )
                    row.update(result.model_dump(exclude={"evidence", "dialog"}))
                    row["retrieved"] = [c["source"] for c in result.evidence
                                        if "evidence_id" in c]
                except Exception as exc:
                    code = exc.code if isinstance(exc, DependencyError) else type(exc).__name__
                    if code == "requires_model":
                        skipped += 1
                        row["skipped"] = code
                    else:
                        errors += 1
                        row["error"] = code
                if args.retrieval and "skipped" in row:
                    try:
                        query = " ".join([h["user"] for h in history] + [question])
                        hits = rag.retrieve(query, top_k=cfg.top_k, min_score=cfg.min_score)
                        row["search_only"] = [c.source for c in hits]
                    except Exception as exc:
                        row["search_error"] = type(exc).__name__
                        errors += 1
                row["usage"] = usage.model_dump()
                row["seconds"] = round(monotonic() - start, 2)
                print(json.dumps(row, ensure_ascii=False), file=file, flush=True)
                print(row["id"], row.get("outcome") or row.get("error") or row.get("skipped"),
                      flush=True)
    finally:
        if args.live:
            await model.close()
    print(f"Всего {len(selected)}, пропущено {skipped}, ошибок {errors}")
    return int(errors > 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / "data/downloaded/data/qa/qa.jsonl")
    parser.add_argument("--output", type=Path, required=True, help="Новый файл JSONL")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="Разрешить вызовы языковой модели")
    mode.add_argument("--retrieval", action="store_true",
                      help="Проверить поиск по репликам клиента для пропущенных вопросов")
    parser.add_argument("--id", action="append")
    parser.add_argument("--category", action="append")
    parser.add_argument("--limit", type=int)
    raise SystemExit(asyncio.run(run(parser.parse_args())))
