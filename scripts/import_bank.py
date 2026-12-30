"""Перенос учебной клиентской базы SQLite в схему bank PostgreSQL."""

import argparse
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import psycopg
from chat import read_config
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "clients": "client_id",
    "credit_products": "contract_id",
    "applications": "application_id",
    "generation_metadata": "key",
}
FLAGS = {
    "has_account_in_bank",
    "has_payroll_project",
    "has_overdue_history",
    "has_active_overdue",
    "has_overdue",
    "is_restructured",
}


def convert(name, value):
    if name not in FLAGS:
        return value
    if value not in (0, 1):
        raise ValueError(f"Недопустимый флаг {name}, ожидается 0 или 1")
    return bool(value)


def transfer(source, target, table, key):
    rows = source.execute(f'SELECT * FROM "{table}"')
    columns = [field[0] for field in rows.description]
    name = sql.Identifier("bank", table)
    target.execute(sql.SQL("SELECT * FROM {} LIMIT 0").format(name))
    if set(columns) != {field.name for field in target.description}:
        raise ValueError(f"Набор колонок {table} в SQLite и PostgreSQL различается")

    comma = sql.SQL(", ")
    statement = sql.SQL("""
        INSERT INTO {} ({}) VALUES ({})
        ON CONFLICT ({}) DO UPDATE SET {}
    """).format(
        name,
        comma.join(map(sql.Identifier, columns)),
        comma.join(sql.Placeholder() for _ in columns),
        sql.Identifier(key),
        comma.join(
            sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(col))
            for col in columns
            if col != key
        ),
    )
    target.executemany(
        statement, (tuple(convert(col, value) for col, value in zip(columns, row)) for row in rows)
    )
    return target.rowcount


def import_bank(path, dsn):
    uri = path.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as source:
        source.execute("BEGIN")
        if source.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise ValueError("Нарушена целостность SQLite")
        if source.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Нарушены внешние ключи SQLite")
        with psycopg.connect(dsn, connect_timeout=10) as conn, conn.cursor() as target:
            target.execute(Path(__file__).with_name("bank.sql").read_text(encoding="utf-8"))
            return {table: transfer(source, target, table, key) for table, key in TABLES.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--sqlite", type=Path, default=ROOT / "data/downloaded/data/clients/clients.sqlite"
    )
    args = parser.parse_args()
    dsn = os.getenv("AGENT_DATABASE_URL") or read_config(ROOT / ".env").get("AGENT_DATABASE_URL")
    if not dsn:
        parser.error("Задайте AGENT_DATABASE_URL в окружении или .env")
    try:
        counts = import_bank(args.sqlite, dsn)
    except (OSError, sqlite3.Error, ValueError) as exc:
        parser.exit(1, f"Ошибка импорта: {exc}\n")
    except psycopg.Error as exc:
        code = exc.sqlstate or type(exc).__name__
        parser.exit(1, f"Ошибка PostgreSQL ({code}). Проверьте подключение и схему bank.\n")
    for table, count in counts.items():
        print(f"bank.{table}: обработано {count}")


if __name__ == "__main__":
    main()
