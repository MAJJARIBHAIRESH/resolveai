"""Run one ticket from the terminal.
python run_ticket.py CUST-1001 "My order ORD-5001 arrived damaged, please refund" --mode scripted"""
import argparse

import db
import service


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("customer_id")
    ap.add_argument("ticket")
    ap.add_argument("--mode", choices=["llm", "scripted"], default="llm")
    a = ap.parse_args()
    con = db.connect()
    case = service.submit_ticket(a.customer_id, a.ticket, a.mode, con)
    d = case["decision"]
    print(f"\n{case['id']}  status={case['status']}  action={d.get('action')}  proposed={d.get('proposed')} ${d.get('amount', 0):.2f}")
    for r in d.get("reasons", []):
        print(f"  escalation reason: {r['code']} {r['clause']} {r['detail']}")
    print(f"\nCustomer message:\n  {case['message']}\n\nTrace:")
    for e in db.get_events(con, case["id"]):
        print(f"  {e['type']:<17} {e['node']:<13} {str(e['payload'])[:110]}")


if __name__ == "__main__":
    main()
