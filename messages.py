"""Customer messages are templated on purpose: nothing a model writes reaches a customer."""


def _first(name: str | None) -> str:
    return (name or "there").split()[0]


def customer_message(status: str, name: str | None, case_id: str, order_id: str, decision: dict, refund: dict | None = None) -> str:
    hi = f"Hi {_first(name)},"
    if status in ("auto_refunded", "approved_refunded") and refund:
        return (f"{hi} your refund of ${refund['amount']:.2f} for order {order_id} has been issued (ref {refund['refund_id']}). "
                f"It should reach your original payment method within 5-7 business days.")
    if status in ("auto_denied", "rejected_denied"):
        basis = (decision.get("basis") or [{}])[0]
        code, detail = basis.get("code", ""), basis.get("detail", "")
        if status == "rejected_denied":
            return f"{hi} we reviewed your request for order {order_id} and are unable to approve a refund. Reference: {case_id}."
        text = {
            "already_refunded": f"order {order_id} has already been refunded, so we can't issue a second refund.",
            "not_yet_late": f"order {order_id} is still within its delivery window ({detail}). If it hasn't arrived a week after that date, "
                            f"reply to this ticket and we'll refund it.",
            "final_sale_no_returns": f"order {order_id} contains a final-sale item, which can't be returned for a change of mind.",
            "outside_return_window": f"order {order_id} is outside our 30-day return window ({detail}).",
        }.get(code, f"we're unable to refund order {order_id} under our policy.")
        return f"{hi} thanks for getting in touch. Unfortunately {text} Reference: {case_id}."
    return (f"{hi} thanks for contacting us. A support specialist is reviewing your request (reference {case_id}) "
            f"and will reply within 1 business day.")
