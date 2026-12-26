"""Терминальный чат без сторонних библиотек. Токен не выводится на экран."""

import argparse
import json
import os
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_config(path):
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            values[key.strip()] = value
    return values


class Chat:
    def __init__(self, url, token, output=print):
        self.url = url.rstrip("/")
        self.token = token
        self.output = output
        self.opener = build_opener(NoRedirects())
        self.reset()

    def reset(self):
        self.chat_id = str(uuid4())
        self.session_id = None
        self.cursor = 0
        self.pending = None
        self.run_id = None
        self.session_state = "active"

    def call(self, path, body=None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        req = Request(self.url + path, data=data, headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json; charset=utf-8",
        })
        with self.opener.open(req, timeout=20) as response:
            return json.load(response)

    def submit(self, text=None):
        if text is not None:
            if self.pending:
                raise ValueError("Предыдущий запрос ещё не завершён: /wait или /retry.")
            self.pending = {"session_id": self.session_id, "client_chat_id": self.chat_id,
                            "client_message_id": str(uuid4()), "text": text}
        if self.pending is None:
            raise ValueError("Нет запроса для повтора.")
        # При потере HTTP-ответа /retry повторяет именно прежний ключ, даже для первого POST.
        accepted = self.call("/api/v1/invoke", self.pending)
        self.session_id = accepted["session_id"]
        self.run_id = accepted["run_id"]
        if self.run_id is None:
            self.pending = None
            self.session_state = "human_pending"
            self.output("Сообщение сохранено для оператора. Автоматический ответ приостановлен.")
        else:
            self.output("Агент обрабатывает запрос…")

    def status(self):
        if not self.session_id:
            raise ValueError("Сессия ещё не создана. Отправьте сообщение или повторите /retry.")
        state = self.call("/api/v1/get?" + urlencode({
            "session_id": self.session_id, "after_event_id": self.cursor,
        }))
        self.session_state = state["session_state"]
        return state

    def wait(self, timeout=900):
        if not self.run_id:
            raise ValueError("Нет принятого запуска для ожидания. При потере POST используйте /retry.")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.status()
            finished = False
            failure = None
            for event in state["events"]:
                if event.get("run_id") != self.run_id:
                    continue
                if event["type"] == "assistant.message":
                    self.output("\nАгент: " + event["text"])
                    for citation in event.get("citations", []):
                        page = f", стр. {citation['page']}" if citation.get("page") else ""
                        self.output(f"  [{citation['evidence_id']}] {citation['title']} "
                                    f"({citation['source']}, редакция: {citation.get('revision')}){page}")
                    finished = True
                elif event["type"] == "run.failed":
                    failure = event["error_code"]
                    finished = True
                elif event["type"] == "run.retrying":
                    self.output("Временная ошибка, worker повторит запрос: " + event["error_code"])
            self.cursor = state["next_event_id"]
            if finished:
                self.pending = None
                self.run_id = None
                if state.get("handoff"):
                    self.output("Статус передачи: " + state["handoff"]["status"])
                if failure:
                    raise ValueError("Запуск завершился ошибкой: " + failure)
                return True
            if not state["has_more"]:
                time.sleep(1)
        self.output("Ожидание истекло; запрос может ещё выполняться. Продолжить: /wait.")
        return False


def main():
    parser = argparse.ArgumentParser(description="Общение с backend-агентом в терминале")
    parser.add_argument("--url", help="По умолчанию localhost и AGENT_PORT из .env")
    parser.add_argument("--principal", default="demo", help="Субъект из AGENT_API_TOKENS")
    parser.add_argument("--ask", help="Один вопрос вместо интерактивного диалога")
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()
    try:
        config = read_config(Path(__file__).resolve().parents[1] / ".env")
        token = os.environ.get("AGENT_TOKEN")
        if not token:
            tokens = json.loads(os.environ.get("AGENT_API_TOKENS")
                                or config.get("AGENT_API_TOKENS") or "{}")
            token = tokens.get(args.principal) if isinstance(tokens, dict) else None
        if not isinstance(token, str) or not token:
            parser.error("Нет токена: настройте .env или экспортируйте AGENT_TOKEN.")
        port = os.environ.get("AGENT_PORT") or config.get("AGENT_PORT", "8000")
        chat = Chat(args.url or f"http://127.0.0.1:{port}", token)
    except (ValueError, OSError):
        parser.error("Не удалось прочитать конфигурацию. Проверьте .env и формат AGENT_API_TOKENS.")

    def error_message(exc):
        if isinstance(exc, HTTPError):
            print(f"HTTP {exc.code}: проверьте токен, параметры и /status. "
                  "Для повтора отправки без дублирования: /retry; новый чат: /new.")
        elif isinstance(exc, (URLError, TimeoutError, OSError)):
            print("Соединение с API прервано. После восстановления: /retry или /wait.")
        else:
            print(str(exc))

    if args.ask:
        try:
            chat.submit(args.ask)
            if chat.run_id and not chat.wait(args.timeout):
                raise SystemExit(1)
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            error_message(exc)
            raise SystemExit(1) from None
        return

    print("Чат с агентом. /new — новый чат; /status — состояние; /exit — выход.")
    print("/wait — продолжить ожидание; /retry — повторить прежнюю отправку без дубликата.")
    while True:
        try:
            text = input("\nВы: ").strip()
            if not text:
                continue
            if text == "/exit":
                return
            if text == "/new":
                chat.reset()
                print("Начат новый чат. Задания предыдущего чата продолжаются на сервере.")
                continue
            if text == "/status":
                state = chat.status()
                print(f"Сессия: {chat.session_id}; состояние: {state['session_state']}; "
                      f"в очереди: {state['queued_count']}; передача: {state.get('handoff')}")
                continue
            if text == "/wait":
                chat.wait(args.timeout)
                continue
            chat.submit(None if text == "/retry" else text)
            if chat.run_id:
                chat.wait(args.timeout)
        except KeyboardInterrupt:
            print("\nОжидание прервано, сервер продолжает работу. /wait, /new или /exit.")
        except EOFError:
            return
        except (HTTPError, URLError, TimeoutError, ValueError, OSError) as exc:
            error_message(exc)


if __name__ == "__main__":
    main()
