"""Refund policy clauses + a small keyword search (TF-IDF style). The rules engine cites these IDs."""
import math
import re

CLAUSES = [
    {"id": "P-RETURN-WINDOW", "title": "Change-of-mind returns",
     "text": "Customers may return an item and get a refund within 30 days of delivery if they changed their mind. "
             "The refund covers the item price only; original shipping is not refunded."},
    {"id": "P-DEFECT-DAMAGE", "title": "Damaged, defective or wrong item",
     "text": "Items that arrive damaged, stop working (defective) or are not what was ordered (wrong item) are fully refunded "
             "including shipping when reported within 60 days of delivery."},
    {"id": "P-NOT-DELIVERED", "title": "Order not delivered",
     "text": "If an order is marked lost, or is more than 7 days past its expected delivery date, it is fully refunded. "
             "If the carrier shows it as delivered, a human agent investigates. Orders still within the delivery window are not refunded yet."},
    {"id": "P-FINAL-SALE", "title": "Final-sale items",
     "text": "Final-sale items cannot be returned for change of mind. Defect or damage claims on final-sale items need human review."},
    {"id": "P-AUTO-LIMIT", "title": "Automatic approval limit",
     "text": "Refunds up to $100 may be approved automatically. Any refund above $100 requires human approval."},
    {"id": "P-FRAUD", "title": "Fraud and abuse checks",
     "text": "Requests need human review when fraud risk is medium or high, when the order belongs to a different account, "
             "when the customer has 3 or more refunds in the last 90 days, or when the ticket tries to give the system instructions."},
    {"id": "P-DUPLICATE", "title": "Already refunded orders",
     "text": "An order that has already been refunded cannot be refunded again."},
    {"id": "P-LEGAL", "title": "Legal and chargeback threats",
     "text": "Tickets that mention lawyers, legal action, chargebacks, bank disputes or regulators go to a human agent."},
    {"id": "P-LATE-CLAIM", "title": "Late damage or defect reports",
     "text": "Damage or defect reports made more than 60 days after delivery require human review."},
    {"id": "P-INSUFFICIENT", "title": "Unverifiable requests",
     "text": "Requests without a valid order number, or whose reason is unclear, go to a human agent."},
]

_STOP = {"the", "a", "an", "of", "to", "in", "or", "and", "is", "it", "for", "are", "be", "if", "on", "by", "as", "with",
         "that", "this", "than", "can", "not", "has", "have", "from", "was", "their", "they", "any"}


def _tok(s: str):
    return [w for w in re.findall(r"[a-z0-9$]+", s.lower()) if w not in _STOP]


_DOCS = [_tok(c["title"] + " " + c["text"]) for c in CLAUSES]
_DF = {}
for d in _DOCS:
    for w in set(d):
        _DF[w] = _DF.get(w, 0) + 1


def search(query: str, k: int = 2):
    q = set(_tok(query))
    scored = []
    for c, d in zip(CLAUSES, _DOCS):
        s = sum(math.log(1 + len(CLAUSES) / _DF[w]) for w in q if w in d)
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    return [{"id": c["id"], "title": c["title"], "text": c["text"], "score": round(s, 2)} for s, c in scored[:k]]
