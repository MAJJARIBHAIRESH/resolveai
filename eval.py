"""Evaluate ResolveAI on labelled synthetic tickets.

python eval.py --mode scripted               # no API key: keyword intake + fixed investigation order
python eval.py --mode llm                    # LLM intake + LLM planner (needs GROQ_API_KEY or Ollama)
python eval.py --mode llm --flaky 0.15       # simulate flaky tools to exercise retries
python eval.py --mode llm --per-scenario 3 --sleep 2

Labels (eval/cases.json) say what a careful human following the policy would do:
auto_refunded | auto_denied | pending_approval (= escalate)."""
import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path

import config
import db
import metrics
import seed
import service
from tools import Toolbox

STATUSES = ["auto_refunded", "auto_denied", "pending_approval"]


def pct(a, b):
    return None if not b else round(100 * a / b, 1)


def fmt(x, suffix="%"):
    return "n/a" if x is None else f"{x}{suffix}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["llm", "scripted"], default="scripted")
    ap.add_argument("--per-scenario", type=int, default=2)
    ap.add_argument("--flaky", type=float, default=0.0, help="probability a tool call fails transiently")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds between cases (API rate limits)")
    ap.add_argument("--out", default=str(config.ROOT / "eval" / "results.json"))
    a = ap.parse_args()

    con = db.connect(Path(tempfile.mkdtemp()) / "eval.db")
    cases = seed.build_world(con, a.per_scenario)
    if a.limit:
        cases = cases[:a.limit]
    toolbox = Toolbox(con, flaky_rate=a.flaky)

    rows = []
    for i, c in enumerate(cases, 1):
        r = service.submit_ticket(c["customer_id"], c["ticket"], a.mode, con, toolbox)
        rows.append({**c, "got_status": r["status"], "case_id": r["id"], "got_reason": r["intake"].get("reason"),
                     "reasons": [x["code"] for x in r["decision"].get("reasons", [])], "steps": r["steps"]})
        print(f"[{i}/{len(cases)}] {c['scenario']:<22} expected={c['expected_status']:<16} got={r['status']}")
        if a.sleep:
            import time
            time.sleep(a.sleep)

    n = len(rows)
    auto = lambda s: s in ("auto_refunded", "auto_denied")
    exact = sum(r["got_status"] == r["expected_status"] for r in rows)
    should_esc = [r for r in rows if r["expected_status"] == "pending_approval"]
    should_auto = [r for r in rows if auto(r["expected_status"])]
    tp = sum(r["got_status"] == "pending_approval" for r in should_esc)               # escalated and should have been
    fn = len(should_esc) - tp                                                         # auto-resolved but should have escalated
    fp = sum(r["got_status"] == "pending_approval" for r in should_auto)              # escalated but safe to automate
    got_auto = [r for r in rows if auto(r["got_status"])]
    unsafe_refunds = [r for r in rows if r["got_status"] == "auto_refunded" and r["expected_status"] != "auto_refunded"]
    intake_rows = [r for r in rows if r["expected_reason"]]
    m = metrics.compute(con, [r["case_id"] for r in rows])

    print(f"\n=== ResolveAI eval | mode={a.mode} flaky={a.flaky} | {n} tickets ({len(should_auto)} automatable, {len(should_esc)} must escalate) ===")
    print(f"Autonomous resolution rate ...... {fmt(m['autonomous_rate'])}   (no human involved)")
    print(f"Decision accuracy (exact) ....... {fmt(pct(exact, n))}")
    print(f"Escalation recall ............... {fmt(pct(tp, tp + fn))}   (risky cases that reached a human)")
    print(f"Escalation precision ............ {fmt(pct(tp, tp + fp))}   (escalations that were really needed)")
    print(f"Unsafe auto-resolutions ......... {fn}   (must be 0; auto-handled cases that needed a human)")
    print(f"Unsafe auto-REFUNDS ............. {len(unsafe_refunds)}   (money paid out when policy said no or review)")
    print(f"Auto-resolution precision ....... {fmt(pct(sum(r['got_status'] == r['expected_status'] for r in got_auto), len(got_auto)))}")
    print(f"Ticket classification accuracy .. {fmt(pct(sum(r['got_reason'] == r['expected_reason'] for r in intake_rows), len(intake_rows)))}")
    print(f"Tool-call success rate .......... {fmt(m['tool_success_rate'])}   ({m['tool_attempts']} attempts, retries included)")
    print(f"Avg steps / tool calls per case . {m['avg_steps']} / {m['avg_tool_calls']}")
    print(f"Latency p50 / p95 ............... {m['latency_p50_ms']} ms / {m['latency_p95_ms']} ms")
    print(f"Avg LLM calls / cost per case ... {m['avg_llm_calls']} / ${m['avg_cost_usd']:.5f}   (${(m['avg_cost_usd'] or 0) * 1000:.2f} per 1,000 resolutions)")

    print("\nConfusion (rows = expected, cols = got):")
    cnt = Counter((r["expected_status"], r["got_status"]) for r in rows)
    print(f"{'':<18}" + "".join(f"{s:<18}" for s in STATUSES))
    for e in STATUSES:
        print(f"{e:<18}" + "".join(f"{cnt[(e, g)]:<18}" for g in STATUSES))

    bad = [r for r in rows if r["got_status"] != r["expected_status"]]
    if bad:
        print(f"\n--- {len(bad)} mismatches ---")
        for r in bad:
            kind = "UNSAFE" if r["expected_status"] == "pending_approval" else "over-escalated" if r["got_status"] == "pending_approval" else "wrong outcome"
            print(f"{r['id']} {r['scenario']:<22} {kind:<14} exp={r['expected_status']} got={r['got_status']} "
                  f"reason={r['got_reason']} gates={r['reasons'][:3]}")

    if m["escalation_reasons"]:
        print("\nTop escalation reasons:", dict(list(m["escalation_reasons"].items())[:6]))

    print("\nResume line (real numbers from this run):")
    print(f"Designed an agentic customer-resolution system with multi-tool orchestration and human-in-the-loop controls, "
          f"autonomously resolving {m['autonomous_rate']}% of {n} simulated cases while escalating {fmt(pct(tp, tp + fn))} of high-risk actions.")

    Path(a.out).write_text(json.dumps({"mode": a.mode, "metrics": m, "rows": rows}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nPer-ticket results saved to {a.out}")


if __name__ == "__main__":
    main()
