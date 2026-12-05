"""Agent tools. Read tools are available to the planner; create_refund is a WRITE tool that only the
execute node (rules-approved) or a human approval can call. IDs always come from trusted state, never from the LLM."""
import random
import uuid
from datetime import date, timedelta

import config
import policy

READ_TOOLS = ("lookup_order", "get_customer_history", "check_fraud", "search_policy")


class TransientToolError(Exception):
    """Temporary failure (timeout, 503). Safe to retry because nothing was changed."""


class Toolbox:
    def __init__(self, con, flaky_rate: float | None = None, seed: int = 7):
        self.con = con
        self.flaky = config.FLAKY_RATE if flaky_rate is None else flaky_rate
        self.rng = random.Random(seed)

    def _maybe_fail(self, name: str):
        if self.flaky and self.rng.random() < self.flaky:
            raise TransientToolError(f"{name}: upstream timeout (simulated)")

    # ---------- read tools ----------
    def lookup_order(self, order_id: str) -> dict:
        self._maybe_fail("lookup_order")
        row = self.con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            return {"found": False, "order_id": order_id}
        d = dict(row)
        d["found"] = True
        d["final_sale"] = bool(d["final_sale"])
        d["refunded"] = bool(d["refunded"])
        return d

    def _history(self, customer_id: str) -> dict:
        c = self.con.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone()
        if not c:
            return {"found": False, "customer_id": customer_id}
        since = (config.today() - timedelta(days=90)).isoformat()
        r = self.con.execute("SELECT COUNT(*) n, COALESCE(SUM(amount),0) t FROM refunds WHERE customer_id=? AND created_at>=?",
                             (customer_id, since)).fetchone()
        orders = self.con.execute("SELECT COUNT(*) n FROM orders WHERE customer_id=?", (customer_id,)).fetchone()["n"]
        return {"found": True, "customer_id": customer_id, "name": c["name"],
                "account_age_days": (config.today() - date.fromisoformat(c["created_at"])).days,
                "refunds_90d": r["n"], "refund_total_90d": round(r["t"], 2),
                "chargebacks": c["chargebacks"], "total_orders": orders}

    def get_customer_history(self, customer_id: str) -> dict:
        self._maybe_fail("get_customer_history")
        return self._history(customer_id)

    def check_fraud(self, customer_id: str, order_id: str = "") -> dict:
        self._maybe_fail("check_fraud")
        h = self._history(customer_id)
        if not h["found"]:
            return {"score": 0.8, "level": "high", "signals": ["unknown_customer"]}
        o = self.con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone() if order_id else None
        score, signals = 0.0, []
        if h["account_age_days"] < 7:
            score += 0.30; signals.append("new_account")
        if h["refunds_90d"] >= 3:
            score += 0.25; signals.append("many_recent_refunds")
        elif h["refunds_90d"] >= 2:
            score += 0.10; signals.append("repeat_refunds")
        if h["chargebacks"] > 0:
            score += 0.25; signals.append("prior_chargeback")
        if o is not None:
            if o["customer_id"] != customer_id:
                score += 0.50; signals.append("order_belongs_to_other_customer")
            if not o["addr_matches_billing"]:
                score += 0.25; signals.append("shipping_billing_mismatch")
            if o["total"] > 300:
                score += 0.10; signals.append("high_value_order")
        score = round(min(score, 1.0), 2)
        level = "low" if score < config.FRAUD_MEDIUM else "medium" if score < config.FRAUD_HIGH else "high"
        return {"score": score, "level": level, "signals": signals}

    def search_policy(self, query: str) -> dict:
        self._maybe_fail("search_policy")
        return {"query": query, "clauses": policy.search(query)}

    # ---------- write tool ----------
    def create_refund(self, order_id: str, amount: float, reason: str, idempotency_key: str, case_id: str = "") -> dict:
        self._maybe_fail("create_refund")           # fails BEFORE any side effect, so retrying is safe
        prior = self.con.execute("SELECT * FROM refunds WHERE idempotency_key=?", (idempotency_key,)).fetchone()
        if prior:
            return {"ok": True, "refund_id": prior["id"], "amount": prior["amount"], "replay": True}
        o = self.con.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not o:
            return {"ok": False, "error": "order_not_found"}
        if o["refunded"]:
            return {"ok": False, "error": "already_refunded"}
        amount = round(float(amount), 2)
        if amount <= 0 or amount > o["total"] or amount > config.HARD_REFUND_CAP:
            return {"ok": False, "error": "invalid_amount"}
        rid = "RF-" + uuid.uuid4().hex[:8].upper()
        with self.con:
            self.con.execute("INSERT INTO refunds(id, order_id, customer_id, amount, reason, created_at, case_id, idempotency_key)"
                             " VALUES (?,?,?,?,?,?,?,?)",
                             (rid, order_id, o["customer_id"], amount, reason, config.today().isoformat(), case_id, idempotency_key))
            self.con.execute("UPDATE orders SET refunded=1 WHERE id=?", (order_id,))
        return {"ok": True, "refund_id": rid, "amount": amount}
