"""Operator console.  Run: streamlit run dashboard.py   (seed demo data first: python seed.py)"""
import json

import pandas as pd
import streamlit as st

import config
import db
import metrics
import service

st.set_page_config(page_title="ResolveAI Operator Console", layout="wide")
con = db.connect()

if con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
    import seed
    seed.build_world(con, per_scenario=2)


with st.sidebar:
    st.header("ResolveAI")
    operator = st.text_input("Operator name", value="operator-1")
    mode = st.radio("Agent mode (Try tab)", ["scripted", "llm"], help="scripted = no API key needed")
    st.caption(f"Auto-refund limit ${config.AUTO_REFUND_LIMIT:.0f} | return window {config.RETURN_WINDOW_DAYS}d | "
               f"defect window {config.DEFECT_WINDOW_DAYS}d")

tab_queue, tab_cases, tab_audit, tab_metrics, tab_try = st.tabs(
    ["Approval queue", "All cases", "Audit trail", "Metrics", "Try a ticket"])


def reasons_text(d):
    return ", ".join(r["code"] for r in d.get("reasons", [])) or "-"


# ------------------------------------------------------------------ approval queue
with tab_queue:
    pending = db.list_cases(con, "pending_approval")
    st.metric("Waiting for a human", len(pending))
    for c in pending:
        d, ev = c["decision"], c["evidence"]
        order, fraud, hist = ev.get("order") or {}, ev.get("fraud") or {}, ev.get("customer") or {}
        can_refund = bool(order.get("found")) and order.get("customer_id") == c["customer_id"]
        title = f"{c['id']}  |  {c['customer_id']}  |  proposed: {d.get('proposed')} ${d.get('amount', 0):.2f}  |  {reasons_text(d)}"
        with st.expander(title):
            a, b, k = st.columns(3)
            a.markdown("**Ticket** (untrusted customer text)")
            a.code(c["ticket"], language=None)
            b.markdown("**Order**")
            b.json({x: order.get(x) for x in ("id", "item", "status", "total", "delivered_at", "final_sale", "refunded")}
                   if order.get("found") else {"found": False})
            k.markdown("**Customer / risk**")
            k.json({"account_age_days": hist.get("account_age_days"), "refunds_90d": hist.get("refunds_90d"),
                    "chargebacks": hist.get("chargebacks"), "fraud_level": fraud.get("level"), "signals": fraud.get("signals")})
            st.markdown("**Why this needs a human**")
            for r in d.get("reasons", []):
                st.markdown(f"- `{r['code']}` {r.get('clause', '')} {r.get('detail', '')}")
            if not can_refund:
                st.warning("Order is missing or belongs to another account: a refund cannot be issued from here. Reject or handle manually.")
                amount = 0.0
            else:
                amount = st.number_input("Refund amount ($)", min_value=0.0, max_value=float(order["total"]),
                                         value=min(float(d.get("amount", 0.0)), float(order["total"])), step=1.0, key=f"amt_{c['id']}")
            note = st.text_input("Note (stored in the audit log)", key=f"note_{c['id']}")
            ok_col, no_col = st.columns(2)
            if ok_col.button("Approve & refund", key=f"ok_{c['id']}", disabled=not can_refund, type="primary"):
                res = service.approve_case(c["id"], operator, amount, note, con)
                if res.get("ok"):
                    st.rerun()
                st.error(res.get("error", "failed"))
            if no_col.button("Reject (deny request)", key=f"no_{c['id']}"):
                service.reject_case(c["id"], operator, note, con)
                st.rerun()

# ------------------------------------------------------------------ all cases
with tab_cases:
    rows = [{"case": c["id"], "customer": c["customer_id"], "status": c["status"], "action": c["decision"].get("action"),
             "proposed": c["decision"].get("proposed"), "amount": c["decision"].get("amount"), "reasons": reasons_text(c["decision"]),
             "steps": c["steps"], "tool_calls": c["tool_calls"], "latency_ms": c["latency_ms"], "cost_usd": c["cost_usd"],
             "operator": c["operator"]} for c in db.list_cases(con)]
    st.dataframe(pd.DataFrame(rows), hide_index=True)

# ------------------------------------------------------------------ audit trail
with tab_audit:
    ids = [r["id"] for r in con.execute("SELECT id FROM cases ORDER BY created_at DESC")]
    if ids:
        cid = st.selectbox("Case", ids)
        case = db.get_case(con, cid)
        st.write(f"**Status:** {case['status']}  |  **Customer message:** {case['message']}")
        ev = [{"type": e["type"], "node": e["node"], "details": json.dumps(e["payload"], ensure_ascii=False)[:300]}
              for e in db.get_events(con, cid)]
        st.dataframe(pd.DataFrame(ev), hide_index=True)
    else:
        st.info("No cases yet. Submit one in the Try tab.")

# ------------------------------------------------------------------ metrics
with tab_metrics:
    m = metrics.compute(con)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Cases", m["cases"])
    c2.metric("Autonomous rate", f"{m['autonomous_rate']}%" if m["cases"] else "-")
    c3.metric("Tool-call success", f"{m['tool_success_rate']}%" if m["tool_attempts"] else "-")
    c4.metric("Avg steps", m["avg_steps"] if m["cases"] else "-")
    if m["cases"]:
        counts = pd.Series({r["status"]: r["n"] for r in con.execute("SELECT status, COUNT(*) n FROM cases GROUP BY status")})
        st.bar_chart(counts)
        if m["escalation_reasons"]:
            st.markdown("**Escalation reasons**")
            st.bar_chart(pd.Series(m["escalation_reasons"]))

# ------------------------------------------------------------------ try a ticket
with tab_try:
    samples = []
    p = config.ROOT / "eval" / "cases.json"
    if p.exists():
        samples = json.loads(p.read_text(encoding="utf-8"))
    labels = ["(write your own)"] + [f"{s['id']} {s['scenario']}" for s in samples]
    pick = st.selectbox("Sample ticket", labels)
    s = next((x for x in samples if f"{x['id']} {x['scenario']}" == pick), None)
    cust = st.text_input("Customer ID (from the signed-in session)", value=s["customer_id"] if s else "CUST-1001", key=f"cust_{pick}")
    text = st.text_area("Ticket text", value=s["ticket"] if s else "", key=f"text_{pick}")
    if s:
        st.caption(f"Expected outcome for this sample: {s['expected_status']}")
    if st.button("Submit ticket", disabled=not text.strip()):
        try:
            case = service.submit_ticket(cust, text, mode, con)
        except Exception as e:
            st.error(f"{type(e).__name__}: {e}")
        else:
            st.success(f"{case['id']} -> {case['status']}")
            st.write(case["message"])
            st.caption("Decision: " + json.dumps(case["decision"], ensure_ascii=False)[:600])
