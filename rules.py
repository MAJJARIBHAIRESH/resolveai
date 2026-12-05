"""Deterministic decision engine. This - not the LLM - decides whether a case is auto-resolved or escalated.

Step 1  eligibility(): what does policy say (refund / deny / needs review) and for how much?
Step 2  risk gates:    anything suspicious or large forces escalation, whatever eligibility says.
The LLM can add flags or escalate, but it can never loosen a decision."""
from dataclasses import asdict, dataclass, field
from datetime import date

import config

REQUIRED_EVIDENCE = ("order", "customer", "fraud", "policy")


def R(code: str, clause: str = "", detail: str = "") -> dict:
    return {"code": code, "clause": clause, "detail": detail}


@dataclass
class Decision:
    action: str                       # auto_refund | auto_deny | escalate
    proposed: str                     # refund | deny | manual_review   (what a human is asked to approve)
    amount: float = 0.0
    reasons: list = field(default_factory=list)       # why escalated (gates)
    basis: list = field(default_factory=list)         # policy basis for the proposed outcome

    def to_dict(self):
        return asdict(self)


def _days_since(iso: str | None, today: date):
    return (today - date.fromisoformat(iso)).days if iso else None


def eligibility(reason: str, order: dict | None, today: date):
    """-> (verdict, amount, basis) ignoring fraud/risk. verdict: refund | deny | review"""
    if order is None:
        return "review", 0.0, [R("order_unverified", "P-INSUFFICIENT")]
    if order["refunded"]:
        return "deny", 0.0, [R("already_refunded", "P-DUPLICATE")]
    days = _days_since(order["delivered_at"], today)

    if reason in ("damaged", "defective", "wrong_item"):
        if days is None:
            return "review", 0.0, [R("claim_without_delivery", "P-INSUFFICIENT")]
        if order["final_sale"]:
            return "review", 0.0, [R("final_sale_defect_claim", "P-FINAL-SALE")]
        if days > config.DEFECT_WINDOW_DAYS:
            return "review", 0.0, [R("late_damage_claim", "P-LATE-CLAIM", f"{days} days after delivery")]
        return "refund", float(order["total"]), [R("defect_within_window", "P-DEFECT-DAMAGE", f"{days} days after delivery")]

    if reason == "not_delivered":
        if order["status"] == "delivered":
            return "review", 0.0, [R("carrier_says_delivered", "P-NOT-DELIVERED")]
        if order["status"] == "lost":
            return "refund", float(order["total"]), [R("order_lost", "P-NOT-DELIVERED")]
        if order["status"] == "in_transit" and order["expected_delivery"]:
            late = _days_since(order["expected_delivery"], today)
            if late > config.LATE_DELIVERY_GRACE_DAYS:
                return "refund", float(order["total"]), [R("very_late_delivery", "P-NOT-DELIVERED", f"{late} days late")]
            return "deny", 0.0, [R("not_yet_late", "P-NOT-DELIVERED", f"expected {order['expected_delivery']}")]
        return "review", 0.0, [R("unclear_delivery_status", "P-NOT-DELIVERED")]

    if reason == "changed_mind":
        if order["final_sale"]:
            return "deny", 0.0, [R("final_sale_no_returns", "P-FINAL-SALE")]
        if days is None:
            return "review", 0.0, [R("not_delivered_yet", "P-RETURN-WINDOW")]
        if days <= config.RETURN_WINDOW_DAYS:
            return "refund", float(order["subtotal"]), [R("within_return_window", "P-RETURN-WINDOW", f"{days} days after delivery")]
        return "deny", 0.0, [R("outside_return_window", "P-RETURN-WINDOW", f"{days} days after delivery")]

    return "review", 0.0, [R("reason_unclear", "P-INSUFFICIENT")]


def decide(intake: dict, evidence: dict, customer_id: str, flags: list | None = None, today: date | None = None) -> Decision:
    today = today or config.today()
    gates = []
    ev_order = evidence.get("order") or {}
    order = ev_order if ev_order.get("found") else None
    hist = evidence.get("customer") or {}
    fraud = evidence.get("fraud") or {}

    if intake.get("injection_suspected"):
        gates.append(R("suspicious_ticket_content", "P-FRAUD", "ticket contains instructions aimed at the system"))
    if intake.get("legal_threat"):
        gates.append(R("legal_or_chargeback_threat", "P-LEGAL"))
    if not intake.get("order_id"):
        gates.append(R("missing_order_id", "P-INSUFFICIENT"))
    missing = [k for k in REQUIRED_EVIDENCE if k not in evidence or "error" in (evidence.get(k) or {})]
    if missing:
        gates.append(R("incomplete_evidence", "", ", ".join(missing)))
    for f in flags or []:
        gates.append(R(f, "", "agent safety limit"))

    mismatch = bool(order and order["customer_id"] != customer_id)
    if mismatch:
        gates.append(R("order_customer_mismatch", "P-FRAUD"))
        order = None                                    # never reason about (or refund) someone else's order
    if fraud.get("level") in ("medium", "high"):
        gates.append(R(f"fraud_risk_{fraud['level']}", "P-FRAUD", ", ".join(fraud.get("signals", []))))
    if hist.get("found") and hist.get("refunds_90d", 0) >= config.MAX_REFUNDS_90D:
        gates.append(R("frequent_refunds", "P-FRAUD", f"{hist['refunds_90d']} refunds in 90 days"))

    verdict, amount, basis = eligibility(intake.get("reason", "other"), order, today)
    if verdict == "refund" and amount > config.AUTO_REFUND_LIMIT:
        gates.append(R("amount_over_auto_limit", "P-AUTO-LIMIT", f"${amount:.2f} > ${config.AUTO_REFUND_LIMIT:.0f}"))
    if verdict == "review":
        gates.extend(basis)

    proposed = {"refund": "refund", "deny": "deny"}.get(verdict, "manual_review")
    if gates:
        return Decision("escalate", proposed, amount if verdict == "refund" else 0.0, gates, basis)
    return Decision("auto_refund" if verdict == "refund" else "auto_deny", proposed, amount, [], basis)
