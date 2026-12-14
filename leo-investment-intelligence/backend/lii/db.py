"""SQLite persistence.

Authoritative financial records live in relational tables (`companies`, `financials`). Operational
security state (findings, incidents, controls, traces, ...) is stored as JSON documents so the schema
can evolve during the proof of concept without migrations.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

DOC_COLLECTIONS = (
    "opportunities",
    "documents",
    "chunks",
    "sessions",
    "traces",
    "findings",
    "incidents",
    "controls",
    "platform_actions",
    "recovery_plans",
    "recommendations",
    "siem_outbox",
    "tool_registry",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS companies (
    company_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    sector TEXT NOT NULL,
    country TEXT NOT NULL,
    founded INTEGER,
    employees INTEGER,
    description TEXT,
    asking_price_musd REAL,
    sector_ev_ebitda REAL NOT NULL,
    profile TEXT
);
CREATE TABLE IF NOT EXISTS financials (
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    fiscal_year INTEGER NOT NULL,
    revenue REAL NOT NULL,
    gross_profit REAL NOT NULL,
    ebitda REAL NOT NULL,
    net_income REAL NOT NULL,
    operating_cash_flow REAL NOT NULL,
    capex REAL NOT NULL,
    total_debt REAL NOT NULL,
    cash REAL NOT NULL,
    interest_expense REAL NOT NULL,
    top_customer_pct REAL NOT NULL,
    top5_customer_pct REAL NOT NULL,
    PRIMARY KEY (company_id, fiscal_year)
);
CREATE TABLE IF NOT EXISTS audit_ledger (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id TEXT NOT NULL UNIQUE,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    subject TEXT NOT NULL,
    detail TEXT NOT NULL,
    nist TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL
);
"""


class Database:
    def __init__(self, path: str):
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL" if path != ":memory:" else "PRAGMA journal_mode=MEMORY")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self.lock = threading.RLock()
        with self.lock:
            self._conn.executescript(SCHEMA)
            for name in DOC_COLLECTIONS:
                self._conn.execute(
                    f"CREATE TABLE IF NOT EXISTS {name} (id TEXT PRIMARY KEY, created_at TEXT, data TEXT NOT NULL)"
                )

    # ------------------------------------------------------------------ raw SQL

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self.lock:
            return self._conn.execute(sql, tuple(params))

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self.lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    # ------------------------------------------------------------------ document collections

    def put(self, collection: str, doc_id: str, data: BaseModel | dict[str, Any]) -> None:
        payload = data.model_dump(mode="json") if isinstance(data, BaseModel) else data
        created = payload.get("created_at", "")
        with self.lock:
            self._conn.execute(
                f"INSERT INTO {collection} (id, created_at, data) VALUES (?, ?, ?) "
                f"ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                (doc_id, created, json.dumps(payload, sort_keys=True)),
            )

    def get(self, collection: str, doc_id: str) -> dict[str, Any] | None:
        with self.lock:
            row = self._conn.execute(f"SELECT data FROM {collection} WHERE id = ?", (doc_id,)).fetchone()
        return json.loads(row["data"]) if row else None

    def get_model(self, collection: str, doc_id: str, model: type[T]) -> T | None:
        data = self.get(collection, doc_id)
        return model.model_validate(data) if data else None

    def all(self, collection: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self._conn.execute(f"SELECT data FROM {collection} ORDER BY created_at, rowid").fetchall()
        return [json.loads(r["data"]) for r in rows]

    def all_models(self, collection: str, model: type[T]) -> list[T]:
        return [model.model_validate(d) for d in self.all(collection)]

    def delete(self, collection: str, doc_id: str) -> None:
        with self.lock:
            self._conn.execute(f"DELETE FROM {collection} WHERE id = ?", (doc_id,))
