"""Проверка API без frontend. Только стандартная библиотека Python."""

import argparse
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4


def main():
    parser = argparse.ArgumentParser(description="Отправить вопрос и дождаться результата backend")
    parser.add_argument("question", nargs="?", default="Позовите оператора")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    token = os.environ.get("AGENT_TOKEN", "")
    if not token:
        parser.error("Экспортируйте AGENT_TOKEN (токен одного субъекта, не весь JSON)")

    def call(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(args.url.rstrip("/") + path, data=data, headers={
            "Authorization": "Bearer " + token, "Content-Type": "application/json",
        })
        with urlopen(req, timeout=15) as response:
            return json.load(response)

    try:
        accepted = call("/api/v1/invoke", {"session_id": None,
            "client_chat_id": str(uuid4()), "client_message_id": str(uuid4()), "text": args.question})
        print(json.dumps(accepted, ensure_ascii=False))
        cursor, end = 0, time.monotonic() + args.timeout
        while time.monotonic() < end:
            state = call("/api/v1/get?" + urlencode({
                "session_id": accepted["session_id"], "after_event_id": cursor,
            }))
            for event in state["events"]:
                print(json.dumps(event, ensure_ascii=False))
                if event["type"] == "run.failed":
                    raise SystemExit(1)
                if event["type"] == "assistant.message":
                    if state.get("handoff"):
                        print(json.dumps({"handoff": state["handoff"]}, ensure_ascii=False))
                    return
            cursor = state["next_event_id"]
            if not state["has_more"]:
                time.sleep(1)
        raise SystemExit("Истёк таймаут ожидания. Проверьте backend-worker и статусы GET.")
    except HTTPError as exc:
        raise SystemExit(f"HTTP {exc.code}: проверьте токен, параметры и готовность API") from None
    except URLError:
        raise SystemExit("API недоступен: проверьте URL и запуск контейнера") from None


if __name__ == "__main__":
    main()
