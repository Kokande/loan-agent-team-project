"""Создаёт новый локальный .env с токеном; существующий файл не изменяет."""

import json
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
template = (root / ".env.example").read_text(encoding="utf-8")
token = secrets.token_urlsafe(32)
tokens = json.dumps({"demo": token}, separators=(",", ":"))
template = template.replace("AGENT_API_TOKENS=\n", f"AGENT_API_TOKENS='{tokens}'\n", 1)
template = template.replace("AGENT_WEB_TOKEN=\n", f"AGENT_WEB_TOKEN={token}\n", 1)
try:
    with (root / ".env").open("x", encoding="utf-8", newline="\n") as destination:
        destination.write(template)
except FileExistsError:
    raise SystemExit(".env уже существует: дополните его по .env.example, сохранив свои значения.")
print("Создан .env с токеном demo. Секреты не выводятся. Инструкция: docs/BACKEND.md")
