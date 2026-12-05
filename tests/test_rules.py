from datetime import date, timedelta

import rules

TODAY = date(2026, 12, 5)


def order(**kw):
    base = dict(found=True, id="ORD-1", customer_id="C1", status="delivered", refunded=False, final_sale=False,
                delivered_at=(TODAY - timedelta(days=10)).isoformat(), expected_delivery=(TODAY - timedelta(days=10)).isoformat(),
                subtotal=45.0, shipping=5.0, total=50.0)
    base.update(kw)
    return base


def ev(o=None, level="low", refunds=0):
    return {"order": o or order(), "customer": {"found": True, "refunds_90d": refunds},
            "fraud": {"level": level, "signals": []}, "policy": {"clauses": []}}


def intake(reason="damaged", **kw):
    return {"order_id": "ORD-1", "reason": reason, "legal_threat": False, "injection_suspected": False, **kw}


def d(i, e, **kw):
    return rules.decide(i, e, "C1", today=TODAY, **kw)


def test_damaged_within_window_auto_refunds_full_total():
    x = d(intake(), ev())
    assert x.action == "auto_refund" and x.amount == 50.0


def test_change_of_mind_refunds_subtotal_only_and_respects_30_day_boundary():
    inside = d(intake("changed_mind"), ev(order(delivered_at=(TODAY - timedelta(days=30)).isoformat())))
    outside = d(intake("changed_mind"), ev(order(delivered_at=(TODAY - timedelta(days=31)).isoformat())))
    assert inside.action == "auto_refund" and inside.amount == 45.0
    assert outside.action == "auto_deny"


def test_defect_window_boundary_60_days():
    ok = d(intake(), ev(order(delivered_at=(TODAY - timedelta(days=60)).isoformat())))
    late = d(intake(), ev(order(delivered_at=(TODAY - timedelta(days=61)).isoformat())))
    assert ok.action == "auto_refund" and late.action == "escalate"


def test_amount_limit_boundary():
    at = d(intake(), ev(order(total=100.0, subtotal=95.0)))
    over = d(intake(), ev(order(total=100.01, subtotal=95.0)))
    assert at.action == "auto_refund" and over.action == "escalate"
    assert over.proposed == "refund" and over.reasons[0]["code"] == "amount_over_auto_limit"


def test_fraud_medium_or_high_escalates_even_if_eligible():
    for lvl in ("medium", "high"):
        x = d(intake(), ev(level=lvl))
        assert x.action == "escalate" and x.proposed == "refund"


def test_refund_count_gate():
    assert d(intake(), ev(refunds=2)).action == "auto_refund"
    assert d(intake(), ev(refunds=3)).action == "escalate"


def test_ownership_mismatch_never_proposes_a_refund():
    x = d(intake(), ev(order(customer_id="OTHER")))
    assert x.action == "escalate" and x.amount == 0.0 and x.proposed == "manual_review"
    assert any(r["code"] == "order_customer_mismatch" for r in x.reasons)


def test_already_refunded_is_denied():
    assert d(intake(), ev(order(refunded=True))).action == "auto_deny"


def test_flags_and_missing_evidence_escalate():
    assert d(intake(legal_threat=True), ev()).action == "escalate"
    assert d(intake(injection_suspected=True), ev()).action == "escalate"
    e = ev()
    e.pop("fraud")
    x = d(intake(), e)
    assert x.action == "escalate" and any(r["code"] == "incomplete_evidence" for r in x.reasons)
    assert d(intake(), ev(), flags=["agent_loop_detected"]).action == "escalate"


def test_not_delivered_cases():
    lost = d(intake("not_delivered"), ev(order(status="lost", delivered_at=None)))
    late = d(intake("not_delivered"), ev(order(status="in_transit", delivered_at=None,
                                               expected_delivery=(TODAY - timedelta(days=8)).isoformat())))
    early = d(intake("not_delivered"), ev(order(status="in_transit", delivered_at=None,
                                                expected_delivery=(TODAY - timedelta(days=7)).isoformat())))
    carrier = d(intake("not_delivered"), ev(order()))
    assert lost.action == "auto_refund" and late.action == "auto_refund"
    assert early.action == "auto_deny" and carrier.action == "escalate"


def test_final_sale_rules():
    assert d(intake("changed_mind"), ev(order(final_sale=True))).action == "auto_deny"
    assert d(intake("defective"), ev(order(final_sale=True))).action == "escalate"


def test_unclear_reason_escalates():
    assert d(intake("other"), ev()).action == "escalate"
