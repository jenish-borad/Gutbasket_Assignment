"""scripts/generate_data.py: Generate ~1,000 orders and ~50 support tickets starting from seed rows."""

from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

SEED_ORDERS = [
    ["DB10231", "9876500011", "Asha R", "2026-11-20T10:12:00", "shipped", "Delhivery", "DL883201", "560034", "Cold Brew 6-pack x1", "540"],
    ["DB10232", "9876500022", "Rohit K", "2026-11-21T14:40:00", "delivered", "BlueDart", "BD772110", "400050", "Beans 250g x2", "798"],
    ["DB10233", "9876500011", "Asha R", "2026-11-25T09:05:00", "packed", "", "", "560034", "Instant Coffee x3", "747"],
    ["DB10234", "9876500033", "Meera S", "2026-11-18T18:22:00", "returned", "Delhivery", "DL883355", "110017", "Cold Brew 6-pack x1", "540"],
]

SEED_TICKETS = [
    ["T501", "9876500011", "2026-11-26T11:00:00", "whatsapp", "where is my order??", "open"],
    ["T502", "9876500033", "2026-11-26T12:30:00", "email", "I never got my coffee, refund please", "open"],
]

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Vihaan", "Arjun", "Sai", "Reyansh", "Ayaan",
    "Ananya", "Diya", "Isha", "Kavya", "Meera", "Neha", "Priya", "Riya",
    "Rohan", "Siddharth", "Tanvi", "Varun", "Karan", "Sneha", "Pooja", "Nikhil",
    "Dev", "Shreya", "Aditi", "Vikram", "Manish", "Ritika", "Sanya", "Rahul",
]
LAST_INITIALS = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ")

PINCODES = [
    "560034", "560001", "400050", "400001", "110017", "110001",
    "500081", "600004", "411001", "700019", "380015", "302001",
]

COURIERS = [
    ("Delhivery", "DL"),
    ("BlueDart", "BD"),
    ("Xpressbees", "XB"),
    ("Shadowfax", "SF"),
    ("Ecom Express", "EE"),
]

PRODUCTS = [
    ("Cold Brew 6-pack", 540),
    ("Hazelnut Cold Brew 6-pack", 599),
    ("Beans 250g", 399),
    ("Instant Coffee", 249),
]

TICKET_MESSAGES = {
    "packed": [
        "Hi, I ordered 2 days ago and it still says packed. When will it ship?",
        "where is my order?? still not dispatched",
        "Need my coffee before the weekend, any update on dispatch?",
    ],
    "shipped_recent": [
        "Can you share the tracking link for my shipment?",
        "Order shipped a couple days back, expected delivery date?",
        "Courier hasn't updated tracking since yesterday, please check",
    ],
    "shipped_delayed": [
        "It's been over a week and my order still hasn't arrived!",
        "My shipment is stuck in transit for 9 days!! Please escalate",
        "Where is my coffee? Ordered ages ago and AWB isn't moving",
    ],
    "delivered": [
        "App says delivered yesterday but I didn't receive the parcel",
        "Package marked delivered at security gate, please confirm who signed",
        "Received my box but checking on my earlier order status",
    ],
    "returned": [
        "Why was my order returned to origin? Nobody called me!",
        "Tracking shows returned, please reship or issue refund",
        "I never got my coffee, status says returned. Refund please",
    ],
}


def generate(total_orders: int = 1000, total_tickets: int = 50, seed: int = 42) -> None:
    rng = random.Random(seed)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Build ~420 customers (including the 3 seed customers) so customers have multiple orders
    customers: list[tuple[str, str, str]] = [
        ("9876500011", "Asha R", "560034"),
        ("9876500022", "Rohit K", "400050"),
        ("9876500033", "Meera S", "110017"),
    ]
    used_phones = {c[0] for c in customers}
    while len(customers) < 420:
        phone = f"98{rng.randint(10000000, 99999999)}"
        if phone in used_phones:
            continue
        used_phones.add(phone)
        name = f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_INITIALS)}"
        pincode = rng.choice(PINCODES)
        customers.append((phone, name, pincode))

    # Anchor dates around 2026-11-10 .. 2026-12-11
    end_dt = datetime(2026, 12, 11, 21, 0, 0)
    orders_rows = list(SEED_ORDERS)
    used_awbs = {"DL883201", "BD772110", "DL883355"}

    # Track per-customer orders to generate realistic tickets afterwards
    customer_orders: dict[str, list[list[str]]] = {}
    for row in SEED_ORDERS:
        customer_orders.setdefault(row[1], []).append(row)

    for idx in range(len(SEED_ORDERS), total_orders):
        order_id = f"DB{10231 + idx}"
        # Keep the 3 seed customers deterministic so T501/T502 map cleanly to DB10231-DB10234
        phone, name, pincode = rng.choice(customers[3:])

        # Weighted statuses: ~62% delivered, ~20% shipped, ~12% packed, ~6% returned
        roll = rng.random()
        if roll < 0.62:
            status = "delivered"
        elif roll < 0.82:
            status = "shipped"
        elif roll < 0.94:
            status = "packed"
        else:
            status = "returned"

        if status == "shipped":
            # Ensure ~35% of shipped orders are >7 days old (delayed) and ~65% are recent (0-6 days)
            if rng.random() < 0.35:
                days_ago = rng.randint(8, 22)
            else:
                days_ago = rng.randint(1, 6)
        elif status == "packed":
            days_ago = rng.randint(0, 3)
        else:
            days_ago = rng.randint(3, 30)

        created_dt = end_dt - timedelta(
            days=days_ago,
            hours=rng.randint(0, 22),
            minutes=rng.randint(0, 59),
            seconds=rng.randint(0, 59),
        )
        created_at = created_dt.strftime("%Y-%m-%dT%H:%M:%S")

        if status == "packed":
            courier, awb = "", ""
        else:
            courier_name, prefix = rng.choice(COURIERS)
            courier = courier_name
            while True:
                candidate = f"{prefix}{rng.randint(100000, 999999)}"
                if candidate not in used_awbs:
                    used_awbs.add(candidate)
                    awb = candidate
                    break

        prod_name, unit_price = rng.choice(PRODUCTS)
        qty = rng.choices([1, 2, 3], weights=[0.65, 0.25, 0.10])[0]
        items = f"{prod_name} x{qty}"
        total = str(unit_price * qty)

        row = [order_id, phone, name, created_at, status, courier, awb, pincode, items, total]
        orders_rows.append(row)
        customer_orders.setdefault(phone, []).append(row)

    orders_path = DATA_DIR / "orders.csv"
    with orders_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["order_id", "customer_phone", "customer_name", "created_at", "status", "courier", "awb", "pincode", "items", "total"])
        writer.writerows(orders_rows)

    # Generate tickets: 2 seed + 48 generated = 50 total
    tickets_rows = list(SEED_TICKETS)
    # Pick customers who have orders, prioritizing some with delayed shipments & multiple open tickets
    delayed_phones = [
        phone
        for phone, ords in customer_orders.items()
        if any(
            o[4] == "shipped"
            and (end_dt - datetime.fromisoformat(o[3])).total_seconds() > 7 * 86400
            for o in ords
        )
    ]
    all_phones_with_orders = list(customer_orders.keys())

    # Guarantee several repeat-ticket customers (including Asha R 9876500011)
    repeat_ticket_phones = ["9876500011"] + rng.sample(
        [p for p in all_phones_with_orders if p not in ("9876500011", "9876500033")],
        k=min(6, len(all_phones_with_orders) - 2),
    )

    for t_idx in range(len(SEED_TICKETS), total_tickets):
        ticket_id = f"T{501 + t_idx}"
        if t_idx < len(SEED_TICKETS) + len(repeat_ticket_phones) * 2:
            phone = repeat_ticket_phones[(t_idx - len(SEED_TICKETS)) % len(repeat_ticket_phones)]
            status = "open"
        elif delayed_phones and rng.random() < 0.45:
            phone = rng.choice(delayed_phones)
            status = "open"
        else:
            phone = rng.choice(all_phones_with_orders)
            status = "open" if rng.random() < 0.78 else "resolved"

        latest_order = max(customer_orders[phone], key=lambda r: r[3])
        ord_status = latest_order[4]
        ord_dt = datetime.fromisoformat(latest_order[3])
        is_delayed = ord_status == "shipped" and (end_dt - ord_dt).total_seconds() > 7 * 86400

        if ord_status == "shipped":
            msg_pool = TICKET_MESSAGES["shipped_delayed" if is_delayed else "shipped_recent"]
        else:
            msg_pool = TICKET_MESSAGES.get(ord_status, TICKET_MESSAGES["packed"])

        # Ticket created after the customer's latest order (clamped to end_dt)
        delta_hours = rng.randint(4, 72)
        t_dt = min(end_dt, ord_dt + timedelta(hours=delta_hours))
        channel = rng.choices(["whatsapp", "email", "instagram"], weights=[0.55, 0.35, 0.10])[0]
        tickets_rows.append([
            ticket_id,
            phone,
            t_dt.strftime("%Y-%m-%dT%H:%M:%S"),
            channel,
            rng.choice(msg_pool),
            status,
        ])

    tickets_path = DATA_DIR / "tickets.csv"
    with tickets_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["ticket_id", "customer_phone", "created_at", "channel", "message", "status"])
        writer.writerows(tickets_rows)

    print(f"Generated {len(orders_rows)} orders -> {orders_path}")
    print(f"Generated {len(tickets_rows)} tickets -> {tickets_path}")

    # Keep SQLite database in sync whenever dataset is regenerated
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from support_tool.db import DEFAULT_DB_PATH, get_connection, sync_from_csv

    conn = get_connection(DEFAULT_DB_PATH)
    sync_from_csv(conn, orders_csv=orders_path, tickets_csv=tickets_path, force=True)
    conn.close()
    print(f"Synced SQLite database -> {DEFAULT_DB_PATH}")


if __name__ == "__main__":
    generate()
