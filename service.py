"""Application layer used by the dashboard, CLI, tests and eval: submit tickets, approve/reject escalations."""
import time
import uuid

import config
import db
import llm
import rules
from agent import Agent
from messages import customer_message
from tools import Toolbox, TransientToolError


def new_case_id() -> str:
    return "CASE-" + uuid.uuid4().hex[:8].upper()


def submit_ticket(customer_id: str, text: str, mode: str = "llm", con=None, toolbox: Toolbox | None = None,
                  agent: Agent | None = None) -> dict:
    con = con or db.connect()
    case_id = new_case_id()
    text = text.strip()[:2000]
    db.create_case(con, case_id, customer_id, text)
    db.log_event(con, case_id, "case_created", "service", customer_id=customer_id, mode=mode)
    agent = agent or Agent(con, mode, toolbox)
    t0 = time.perf_counter()
    try:
        agent.graph.invoke({"case_id": case_id, "customer_id": customer_id, "ticket": text}, config={"recursion_limit": 60})
    except Exception as e:                       # fail safe: a crash must never silently resolve or drop a case
        db.log_event(con, case_id, "agent_error", "service", error=f"{type(e).__name__}: {e}")
        dec = rules.Decision("escalate", "manual_review", 0.0, [rules.R("agent_error", "", str(e)[:200])], []).to_dict()
        msg = customer_message("pending_approval", None, case_id, "", dec)
        db.update_case(con, case_id, status="pending_approval", decision=dec, message=msg)
    u = llm.USAGE.pop(case_id, None) or {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    db.update_case(con, case_id, latency_ms=round((time.perf_counter() - t0) * 1000, 1), llm_calls=u["calls"],
                   prompt_tokens=u["prompt_tokens"], completion_tokens=u["completion_tokens"],
                   cost_usd=(u["prompt_tokens"] * config.PRICE_IN_PER_M + u["completion_tokens"] * config.PRICE_OUT_PER_M) / 1e6)
    return db.get_case(con, case_id)


def _refund_with_retries(con, tools: Toolbox, **kw):
    for _ in range(config.MAX_TOOL_RETRIES + 1):
        try:
            return tools.create_refund(**kw)
        except TransientToolError:
            continue
    return {"ok": False, "error": "tool_unavailable"}


def approve_case(case_id: str, operator: str, amount: float | None = None, note: str = "", con=None,
                 toolbox: Toolbox | None = None) -> dict:
    """Human approves an escalated case and issues the refund. Returns {"ok": bool, ...}."""
    con = con or db.connect()
    case = db.get_case(con, case_id)
    if not case or case["status"] != "pending_approval":
        return {"ok": False, "error": "case_not_pending"}
    tools = toolbox or Toolbox(con)
    order = tools.lookup_order(case["intake"].get("order_id", "")) if case["intake"].get("order_id") else {"found": False}
    if not order.get("found"):
        return {"ok": False, "error": "order_unverified: reject the case or resolve it manually"}
    if order["customer_id"] != case["customer_id"]:
        return {"ok": False, "error": "order_belongs_to_other_customer: reject the case"}
    amount = float(amount if amount is not None else case["decision"].get("amount", 0.0))
    res = _refund_with_retries(con, tools, order_id=order["id"], amount=amount, reason=case["intake"].get("reason", ""),
                               idempotency_key=case_id, case_id=case_id)
    db.log_event(con, case_id, "human_decision", "service", operator=operator, decision="approve", amount=amount, note=note, result=res)
    if not res.get("ok"):
        return res
    msg = customer_message("approved_refunded", (case["evidence"].get("customer") or {}).get("name"), case_id,
                           order["id"], case["decision"], res)
    db.update_case(con, case_id, status="approved_refunded", message=msg, operator=operator, operator_note=note)
    return res


def reject_case(case_id: str, operator: str, note: str = "", con=None) -> dict:
    con = con or db.connect()
    case = db.get_case(con, case_id)
    if not case or case["status"] != "pending_approval":
        return {"ok": False, "error": "case_not_pending"}
    msg = customer_message("rejected_denied", (case["evidence"].get("customer") or {}).get("name"), case_id,
                           case["intake"].get("order_id", ""), case["decision"])
    db.log_event(con, case_id, "human_decision", "service", operator=operator, decision="reject", note=note)
    db.update_case(con, case_id, status="rejected_denied", message=msg, operator=operator, operator_note=note)
    return {"ok": True}
