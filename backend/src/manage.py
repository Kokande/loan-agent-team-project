"""Служебные команды администратора; не являются публичным API."""

import argparse
import json
from uuid import UUID

import psycopg

from src.persistence.repository import Repository, StoreError
from src.settings import Settings


def main():
    parser = argparse.ArgumentParser(description="Управление backend-агентом")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db", help="Применить миграции app; RAG инициализируется отдельно")
    commands.add_parser("init-all", help="Инициализировать app и существующую схему rag")
    commands.add_parser("handoffs", help="Показать последние 50 запросов оператору без текстов")
    conversation = commands.add_parser("conversation", help="Прочитать чат для ручной обработки")
    conversation.add_argument("session_id", type=UUID)
    close = commands.add_parser("close-session", help="Закрыть сессию после ручной обработки")
    close.add_argument("session_id", type=UUID)
    args = parser.parse_args()
    try:
        repo = Repository(Settings.from_env())
        if args.command in {"init-db", "init-all"}:
            repo.initialize()
            if args.command == "init-all":
                from src.rag import create_rag

                create_rag().store.initialize()
            result = {"initialized": True, "schema": "app", "version": 1}
        elif args.command == "handoffs":
            with repo.connect() as conn:
                result = conn.execute("""
                    SELECT id,session_id,reason,status,ticket_id,attempt,created_at
                    FROM app.handoffs ORDER BY created_at DESC LIMIT 50
                """).fetchall()
        elif args.command == "conversation":
            with repo.connect() as conn:
                result = conn.execute("""
                    SELECT m.input_seq,m.text,r.status,r.result->>'text' AS answer
                    FROM app.messages m LEFT JOIN app.runs r ON r.message_id=m.id
                    WHERE m.session_id=%s ORDER BY m.input_seq
                """, (args.session_id,)).fetchall()
        else:
            repo.close_session(args.session_id)
            result = {"session_id": str(args.session_id), "state": "closed"}
        print(json.dumps(result, ensure_ascii=False, default=str, indent=2))
    except (ValueError, StoreError, psycopg.Error):
        parser.exit(1, "Ошибка: проверьте параметры, конфигурацию и доступ к БД.\n")


if __name__ == "__main__":
    main()
