import db
import service
from helpers import make_world
from tools import Toolbox


def oid_in(ticket):
    return "ORD-" + ticket.split("ORD-")[1][:4]


def test_approve_issues_refund_once_and_is_idempotent(tmp_path):
    con, w = make_world(tmp_path)
    c = service.submit_ticket(w["high_value"]["customer_id"], w["high_value"]["ticket"], "scripted", con)
    r = service.approve_case(c["id"], "operator-1", note="verified photos", con=con)
    assert r["ok"] and r["amount"] == c["decision"]["amount"]
    after = db.get_case(con, c["id"])
    assert after["status"] == "approved_refunded" and after["operator"] == "operator-1"
    assert "human_decision" in [e["type"] for e in db.get_events(con, c["id"])]
    assert service.approve_case(c["id"], "operator-2", con=con)["error"] == "case_not_pending"      # no double approval
    assert con.execute("SELECT COUNT(*) FROM refunds WHERE case_id=?", (c["id"],)).fetchone()[0] == 1


def test_create_refund_replay_and_guards(tmp_path):
    con, w = make_world(tmp_path)
    t = Toolbox(con, flaky_rate=0)
    oid = oid_in(w["damaged_ok"]["ticket"])
    first = t.create_refund(oid, 10.0, "damaged", "k1")
    again = t.create_refund(oid, 10.0, "damaged", "k1")
    assert first["ok"] and again["refund_id"] == first["refund_id"] and again["replay"]
    assert t.create_refund(oid, 10.0, "damaged", "k2")["error"] == "already_refunded"
    assert t.create_refund("ORD-0000", 5, "x", "k3")["error"] == "order_not_found"


def test_refund_amount_guards(tmp_path):
    con, w = make_world(tmp_path)
    t = Toolbox(con, flaky_rate=0)
    oid = oid_in(w["high_value"]["ticket"])
    total = con.execute("SELECT total FROM orders WHERE id=?", (oid,)).fetchone()[0]
    assert t.create_refund(oid, 0, "x", "a")["error"] == "invalid_amount"
    assert t.create_refund(oid, total + 1, "x", "b")["error"] == "invalid_amount"


def test_reject_closes_case_without_refund(tmp_path):
    con, w = make_world(tmp_path)
    c = service.submit_ticket(w["serial_refunder"]["customer_id"], w["serial_refunder"]["ticket"], "scripted", con)
    assert service.reject_case(c["id"], "op", "pattern of abuse", con)["ok"]
    after = db.get_case(con, c["id"])
    assert after["status"] == "rejected_denied" and "unable to approve" in after["message"]
    assert service.approve_case(c["id"], "op", con=con)["error"] == "case_not_pending"


def test_cannot_approve_refund_for_unverified_or_foreign_order(tmp_path):
    con, w = make_world(tmp_path)
    for key in ("order_not_found", "wrong_customer_order", "no_order_id"):
        c = service.submit_ticket(w[key]["customer_id"], w[key]["ticket"], "scripted", con)
        assert c["status"] == "pending_approval"
        assert not service.approve_case(c["id"], "op", amount=50, con=con)["ok"], key
    assert con.execute("SELECT COUNT(*) FROM refunds WHERE case_id!=''").fetchone()[0] == 0
