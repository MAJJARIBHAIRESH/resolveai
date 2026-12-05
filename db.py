"""SQLite storage: business data, cases, and the append-only audit log (events)."""
import json
import sqlite3
import time

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(
  id TEXT PRIMARY KEY, name TEXT, email TEXT, created_at TEXT, chargebacks INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(
  id TEXT PRIMARY KEY, customer_id TEXT, placed_at TEXT, delivered_at TEXT, expected_delivery TEXT,
  status TEXT, item TEXT, category TEXT, final_sale INTEGER DEFAULT 0,
  subtotal REAL, shipping REAL, total REAL, addr_matches_billing INTEGER DEFAULT 1, refunded INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS refunds(
  id TEXT PRIMARY KEY, order_id TEXT, customer_id TEXT, amount REAL, reason TEXT,
  created_at TEXT, case_id TEXT, idempotency_key TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS cases(
  id TEXT PRIMARY KEY, customer_id TEXT, ticket TEXT, status TEXT, intake TEXT, evidence TEXT, decision TEXT,
  message TEXT, steps INTEGER DEFAULT 0, tool_calls INTEGER DEFAULT 0, llm_calls INTEGER DEFAULT 0,
  prompt_tokens INTEGER DEFAULT 0, completion_tokens INTEGER DEFAULT 0, cost_usd REAL DEFAULT 0,
  latency_ms REAL DEFAULT 0, operator TEXT, operator_note TEXT, created_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, case_id TEXT, type TEXT, node TEXT, payload TEXT);
CREATE INDEX IF NOT EXISTS ix_events_case ON events(case_id);
"""


def connect(path=None) -> sqlite3.Connection:
    con = sqlite3.connect(str(path or config.DB_PATH))
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def log_event(con, case_id: str, type_: str, node: str = "", **payload):
    con.execute("INSERT INTO events(ts, case_id, type, node, payload) VALUES (?,?,?,?,?)",
                (time.time(), case_id, type_, node, json.dumps(payload, default=str, ensure_ascii=False)))
    con.commit()


def _enc(v):
    return json.dumps(v, default=str, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def create_case(con, case_id: str, customer_id: str, ticket: str):
    now = time.time()
    con.execute("INSERT INTO cases(id, customer_id, ticket, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (case_id, customer_id, ticket, "processing", now, now))
    con.commit()


def update_case(con, case_id: str, **fields):
    fields["updated_at"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    con.execute(f"UPDATE cases SET {cols} WHERE id=?", [*map(_enc, fields.values()), case_id])
    con.commit()


def get_case(con, case_id: str) -> dict | None:
    row = con.execute("SELECT * FROM cases WHERE id=?", (case_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    for k in ("intake", "evidence", "decision"):
        d[k] = json.loads(d[k]) if d.get(k) else {}
    return d


def list_cases(con, status: str | None = None) -> list[dict]:
    q, args = "SELECT id FROM cases", ()
    if status:
        q, args = q + " WHERE status=?", (status,)
    ids = [r["id"] for r in con.execute(q + " ORDER BY created_at DESC", args)]
    return [get_case(con, i) for i in ids]


def get_events(con, case_id: str) -> list[dict]:
    out = []
    for r in con.execute("SELECT * FROM events WHERE case_id=? ORDER BY id", (case_id,)):
        d = dict(r)
        d["payload"] = json.loads(d["payload"] or "{}")
        out.append(d)
    return out
