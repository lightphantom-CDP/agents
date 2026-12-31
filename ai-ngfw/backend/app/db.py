from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import settings


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS system_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    correlation_id TEXT NOT NULL,
    sensor TEXT NOT NULL,
    sensor_source_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity INTEGER NOT NULL,
    src_ip TEXT NOT NULL,
    src_port TEXT NOT NULL,
    dst_ip TEXT NOT NULL,
    dst_port INTEGER NOT NULL,
    protocol TEXT NOT NULL,
    signature TEXT NOT NULL,
    classification TEXT NOT NULL,
    advisory_action TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    provenance_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_occurred ON telemetry_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_sensor ON telemetry_events(sensor);
CREATE INDEX IF NOT EXISTS idx_events_src_ip ON telemetry_events(src_ip);

CREATE TABLE IF NOT EXISTS ml_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prediction_id TEXT UNIQUE NOT NULL,
    event_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    source_badge TEXT NOT NULL,
    src_ip TEXT NOT NULL,
    dst_port INTEGER NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    req_per_min REAL NOT NULL,
    fail_ratio REAL NOT NULL,
    model_name TEXT NOT NULL,
    anomaly_score REAL NOT NULL,
    classification TEXT NOT NULL,
    advisory_action TEXT NOT NULL,
    features_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_preds_occurred ON ml_predictions(occurred_at DESC);

CREATE TABLE IF NOT EXISTS security_incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_key TEXT UNIQUE NOT NULL,
    correlation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    severity TEXT NOT NULL,
    status TEXT NOT NULL,
    src_ip TEXT NOT NULL,
    sensor TEXT NOT NULL,
    event_count INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    ai_status TEXT NOT NULL DEFAULT 'Not analyzed',
    ai_analysis_json TEXT
);

CREATE INDEX IF NOT EXISTS idx_incidents_last_seen ON security_incidents(last_seen DESC);

CREATE TABLE IF NOT EXISTS gateways_sensors (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    mode TEXT NOT NULL,
    listen_addr TEXT NOT NULL,
    upstream TEXT NOT NULL,
    status TEXT NOT NULL,
    events_count INTEGER NOT NULL DEFAULT 0,
    last_heartbeat TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS network_segments (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    cidr TEXT NOT NULL,
    zone TEXT NOT NULL,
    risk_tier TEXT NOT NULL,
    protection_mode TEXT NOT NULL,
    inspected_ports TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS threat_intel (
    id TEXT PRIMARY KEY,
    indicator TEXT NOT NULL,
    indicator_type TEXT NOT NULL,
    category TEXT NOT NULL,
    confidence INTEGER NOT NULL,
    source TEXT NOT NULL,
    first_seen TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS model_registry (
    model_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    version TEXT NOT NULL,
    algorithm TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    hmac_signature TEXT NOT NULL,
    hmac_verified INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    trained_samples INTEGER NOT NULL DEFAULT 0,
    contamination REAL NOT NULL DEFAULT 0.08,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policies_approvals (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    target TEXT NOT NULL,
    proposed_action TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS blocked_ips (
    ip TEXT PRIMARY KEY,
    reason TEXT NOT NULL,
    blocked_until TEXT NOT NULL,
    strike_count INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_trail (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_id TEXT UNIQUE NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT NOT NULL,
    outcome TEXT NOT NULL,
    details_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);
"""


def get_db_path() -> Path:
    db_path = settings.db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


def init_db() -> None:
    path = get_db_path()
    with sqlite3.connect(path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    path = get_db_path()
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_system_value(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM system_state WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_system_value(conn: sqlite3.Connection, key: str, value: str, now_iso: str) -> None:
    conn.execute(
        """
        INSERT INTO system_state (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, now_iso),
    )


def json_dumps(obj: Any) -> str:
    return json.dumps(obj, separators=(",", ":"), sort_keys=False)
