# ResolveAI - autonomous customer refund-resolution agent

An agent that investigates refund tickets with tools, resolves the safe ones on its own, and escalates
risky ones to a human operator who approves or rejects them. Everything the agent does is logged.

```
ticket -> parse_ticket -> investigate (loop) -> decide -> execute ---------> finalize
          (classify,      read-only tools:      (rules)   (create_refund)       ^
           flags)         order, customer,         |                            |
                          fraud, policy            +--> escalate (pending_approval) --> operator dashboard
                          retries + loop guard              approve -> refund | reject -> denial
```
Built with LangGraph (state machine), SQLite (data + audit log), Streamlit (operator console), Groq or Ollama (LLM).

## Safety design (the interesting part)
- **Rules decide money, the LLM does not.** `rules.py` is deterministic: eligibility (policy) then risk gates
  (fraud, amount, history, ownership, legal threats, injection, missing evidence). The LLM can add flags or
  escalate; it can never loosen a decision. `LLM_SANITY_CHECK=1` adds an optional LLM reviewer with the same
  tighten-only power.
- **Read/write separation.** The planner only sees read tools. `create_refund` is called only by the `execute`
  node after the rules approved, or by a human approval. A planner that asks for `create_refund`, an unknown
  tool, or says "done" too early is overridden and logged.
- **IDs come from trusted state**, never from model output: customer id from the session, order id by regex.
  Orders belonging to another customer are never refunded or even reasoned about.
- **Prompt injection**: ticket text is passed as quoted data, a regex + LLM flag catches instructions aimed at the
  system, and those tickets always escalate. Operators see the ticket as an inert code block.
- **Limits**: max steps, bounded retries per tool call, loop detection (repeated identical calls). Hitting any
  limit, a tool outage, or a crash escalates to a human instead of guessing.
- **Idempotent, capped refunds**: one refund per case (idempotency key), amount <= order total and <= hard cap,
  no double refunds, no double approvals.
- **Templated customer messages**: nothing a model writes is sent to a customer.

## Policy as implemented (`policy.py`, `rules.py`)
| Situation | Outcome |
|---|---|
| Damaged / defective / wrong item, <= 60 days | refund total (auto if <= $100) |
| Change of mind, <= 30 days | refund item price only (auto if <= $100) |
| Change of mind, > 30 days or final-sale item | auto-deny |
| Lost order, or > 7 days past expected date | refund total |
| Order still within delivery window | auto-deny with explanation |
| Already refunded | auto-deny |
| Amount > $100, fraud medium/high, 3+ refunds in 90 days, other customer's order, legal/chargeback threat, injection attempt, unclear reason, no order id, late defect claim, defect on final-sale item, tool failure, loop/step limit | **escalate to human** |

## Run it
```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # only needed for --mode llm
python seed.py                                         # demo customers/orders + eval/cases.json
python run_ticket.py CUST-1001 "My order ORD-5001 arrived damaged, please refund" --mode scripted
streamlit run dashboard.py                             # operator console (try tickets, approve/reject)
pytest                                                 # 32 tests, no API key needed
```
`--mode scripted` = keyword intake + fixed investigation order (no LLM). `--mode llm` = LLM intake + LLM planner
(Groq free key, or `LLM_PROVIDER=ollama`). Look up real ids with `python seed.py` then `eval/cases.json`.

## Evaluate
```bash
python eval.py --mode scripted                 # baseline, instant
python eval.py --mode llm --sleep 2            # LLM agent (42 tickets, ~6 LLM calls each)
python eval.py --mode llm --flaky 0.15         # inject tool failures to exercise retries
python eval.py --mode llm --per-scenario 3
```
Reports: autonomous resolution rate, decision accuracy, escalation recall/precision, **unsafe auto-resolutions
(must be 0)**, tool-call success rate (retries included), avg steps, latency p50/p95, cost per case, a confusion
matrix, every mismatch, and a resume line with your real numbers. Run scripted vs llm and report the difference:
the scripted baseline safely over-escalates messy phrasing ("it's in pieces", "it just died on me") and the LLM
intake recovers those.

Cost uses `PRICE_IN_PER_M` / `PRICE_OUT_PER_M` from `.env`: update them to your provider's current prices.

## Honest limitations
- Data and tickets are synthetic and labelled by construction, so the numbers show the system works as designed,
  not how it performs on real customers. Add real (anonymised) tickets to `eval/cases.json` for a stronger claim.
- The LLM's jobs are ticket classification and choosing the next read-only tool; decision authority is
  deliberately in rules. Say so in interviews: that is the design, not a gap.
- The operator console has no authentication. Add SSO and per-operator permissions before any real use.
- To use real systems, replace the SQLite-backed methods in `tools.py` with API calls; the graph is unchanged.

## Files
`agent.py` LangGraph nodes | `rules.py` decision engine | `tools.py` tools | `policy.py` clauses + search |
`service.py` submit/approve/reject | `db.py` storage + audit log | `dashboard.py` operator console |
`eval.py` metrics | `seed.py` synthetic world | `messages.py` templates | `run_ticket.py` CLI
