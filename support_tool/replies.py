"""Status-aware suggested reply generator for Daily Brew support agents."""

from __future__ import annotations

from typing import Optional


def suggest_reply(
    ticket: dict,
    latest_order: Optional[dict],
    is_delayed: bool = False,
) -> str:
    """Return an editable suggested reply based on the customer's latest order status."""
    if not latest_order:
        return (
            "Hi! Thanks for reaching out to Daily Brew. We couldn't locate an order under this "
            "phone number yet — could you please share your Order ID (e.g., DB10231) so we can "
            "check this for you right away?"
        )

    name = latest_order.get("customer_name") or "there"
    first_name = name.split()[0]
    order_id = latest_order["order_id"]
    items = latest_order["items"]
    status = (latest_order.get("status") or "").lower()
    courier = latest_order.get("courier") or "our courier partner"
    awb = latest_order.get("awb") or "pending"

    if status == "packed":
        return (
            f"Hi {first_name}, thanks for checking in! Your Daily Brew order {order_id} "
            f"({items}) is currently packed at our roastery and queued for pickup. "
            "Orders ship within 1-2 business days, and you'll receive your tracking link as soon "
            "as the courier scans it."
        )

    if status == "shipped":
        if is_delayed:
            return (
                f"Hi {first_name}, I'm really sorry for the delay on your order {order_id} ({items}). "
                f"It was shipped via {courier} (AWB: {awb}) more than 7 days ago and hasn't been "
                "delivered yet. I've escalated this with our logistics team for an urgent courier "
                "update — if it doesn't move within 24 hours, we'll immediately arrange a free "
                "replacement or full refund."
            )
        return (
            f"Hi {first_name}, good news — your order {order_id} ({items}) has already shipped via "
            f"{courier} (AWB: {awb}). Delivery typically takes 3-7 business days depending on your "
            "pin code. Let us know if you don't see movement in the next 48 hours!"
        )

    if status == "delivered":
        return (
            f"Hi {first_name}, our records show your order {order_id} ({items}) via {courier} "
            f"(AWB: {awb}) was marked delivered. Could you please check with your building security "
            "or reception? If it still hasn't reached you, reply here within 48 hours and we'll "
            "raise an urgent Proof-of-Delivery check with the courier."
        )

    if status == "returned":
        return (
            f"Hi {first_name}, I'm sorry about this — your order {order_id} ({items}) shipped via "
            f"{courier} (AWB: {awb}) was returned to origin before reaching you. Would you prefer "
            "a free priority reshipment to your address or a full refund (processed in 5-7 business days)?"
        )

    return (
        f"Hi {first_name}, we're reviewing your order {order_id} ({items}, status: {status}). "
        "Please give us a moment while we verify the latest update with our fulfillment team."
    )
