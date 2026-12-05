"""Metrics computed from the audit log + cases table (shared by the dashboard and eval.py)."""
import json
import statistics


def _pct(a, b):
    return round(100 * a / b, 1) if b else None


def compute(con, case_ids=None) -> dict:
    rows = [dict(r) for r in con.execute("SELECT * FROM cases")]
    if case_ids is not None:
        keep = set(case_ids)
        rows = [r for r in rows if r["id"] in keep]
    n = len(rows)
    dec = {r["id"]: json.loads(r["decision"] or "{}") for r in rows}
    auto = [r for r in rows if dec[r["id"]].get("action") in ("auto_refund", "auto_deny")]
    esc = [r for r in rows if dec[r["id"]].get("action") == "escalate"]
    reasons = {}
    for r in esc:
        for x in dec[r["id"]].get("reasons", []):
            reasons[x["code"]] = reasons.get(x["code"], 0) + 1

    ids = {r["id"] for r in rows}
    attempts = ok = 0
    for e in con.execute("SELECT case_id, payload FROM events WHERE type='tool_call'"):
        if e["case_id"] in ids:
            attempts += 1
            ok += 1 if json.loads(e["payload"]).get("ok") else 0

    lat = sorted(r["latency_ms"] for r in rows) or [0]
    p = lambda q: lat[min(len(lat) - 1, int(q * len(lat)))]
    return {
        "cases": n,
        "autonomous_rate": _pct(len(auto), n),
        "escalated": len(esc),
        "escalation_reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
        "tool_attempts": attempts,
        "tool_success_rate": _pct(ok, attempts),
        "avg_steps": round(statistics.mean(r["steps"] for r in rows), 2) if rows else None,
        "avg_tool_calls": round(statistics.mean(r["tool_calls"] for r in rows), 2) if rows else None,
        "latency_p50_ms": round(p(0.5), 1),
        "latency_p95_ms": round(p(0.95), 1),
        "avg_cost_usd": round(statistics.mean(r["cost_usd"] for r in rows), 6) if rows else None,
        "avg_llm_calls": round(statistics.mean(r["llm_calls"] for r in rows), 2) if rows else None,
    }
