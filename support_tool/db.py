"""SQLite persistence, indexing, search, and flag calculations for the support tool."""

from __future__ import annotations

import csv
import os
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

from support_tool.replies import suggest_reply

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "support.db"
DEFAULT_ORDERS_CSV = ROOT / "data" / "orders.csv"
DEFAULT_TICKETS_CSV = ROOT / "data" / "tickets.csv"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_phone TEXT NOT NULL,
    customer_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL,
    courier TEXT NOT NULL DEFAULT '',
    awb TEXT NOT NULL DEFAULT '',
    pincode TEXT NOT NULL DEFAULT '',
    items TEXT NOT NULL,
    total INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS tickets (
    ticket_id TEXT PRIMARY KEY,
    customer_phone TEXT NOT NULL,
    created_at TEXT NOT NULL,
    channel TEXT NOT NULL,
    message TEXT NOT NULL,
    status TEXT NOT NULL,
    sent_reply TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_orders_phone_created ON orders(customer_phone, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_orders_awb ON orders(awb);
CREATE INDEX IF NOT EXISTS idx_tickets_status_created ON tickets(status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_tickets_phone_status ON tickets(customer_phone, status);
"""


def get_as_of_datetime(as_of: Optional[datetime | str] = None) -> datetime:
    if isinstance(as_of, datetime):
        return as_of
    env_val = as_of or os.getenv("SUPPORT_AS_OF_DATE", "").strip()
    if env_val:
        if len(env_val) == 10:
            return datetime.fromisoformat(f"{env_val}T23:59:59")
        return datetime.fromisoformat(env_val)
    return datetime.now()


def get_connection(db_path: Path | str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


def sync_from_csv(
    conn: sqlite3.Connection,
    orders_csv: Path | str = DEFAULT_ORDERS_CSV,
    tickets_csv: Path | str = DEFAULT_TICKETS_CSV,
    force: bool = False,
) -> None:
    """Load CSV data into SQLite if empty (or when force=True)."""
    order_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    ticket_count = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]

    if force or order_count == 0:
        with open(orders_csv, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if force:
            conn.execute("DELETE FROM orders")
        conn.executemany(
            """
            INSERT OR REPLACE INTO orders
            (order_id, customer_phone, customer_name, created_at, status, courier, awb, pincode, items, total)
            VALUES (:order_id, :customer_phone, :customer_name, :created_at, :status, :courier, :awb, :pincode, :items, :total)
            """,
            [
                {
                    **r,
                    "total": int(r["total"]),
                }
                for r in rows
            ],
        )

    if force or ticket_count == 0:
        with open(tickets_csv, encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        if force:
            conn.execute("DELETE FROM tickets")
        conn.executemany(
            """
            INSERT OR REPLACE INTO tickets
            (ticket_id, customer_phone, created_at, channel, message, status)
            VALUES (:ticket_id, :customer_phone, :created_at, :channel, :message, :status)
            """,
            rows,
        )

    conn.commit()


def is_order_delayed(order: dict, as_of_dt: datetime) -> tuple[bool, int]:
    """Return (is_shipped_more_than_7_days_ago, age_in_days)."""
    created_dt = datetime.fromisoformat(order["created_at"])
    delta = as_of_dt - created_dt
    days_old = max(0, delta.days)
    delayed = (order.get("status", "").lower() == "shipped") and (delta > timedelta(days=7))
    return delayed, days_old


def _annotate_order(row: sqlite3.Row, as_of_dt: datetime, open_ticket_count: int = 0) -> dict:
    item = dict(row)
    delayed, days_old = is_order_delayed(item, as_of_dt)
    item["is_delayed"] = delayed
    item["days_old"] = days_old
    item["open_ticket_count"] = open_ticket_count
    return item


def _open_ticket_counts_by_phone(conn: sqlite3.Connection) -> dict[str, int]:
    rows = conn.execute(
        "SELECT customer_phone, COUNT(*) AS cnt FROM tickets WHERE status = 'open' GROUP BY customer_phone"
    ).fetchall()
    return {r["customer_phone"]: int(r["cnt"]) for r in rows}


def search_customer_orders(
    conn: sqlite3.Connection,
    query: str,
    as_of_dt: Optional[datetime] = None,
) -> dict:
    """Look up by phone, order ID, or AWB and return all orders for matching customer(s), newest first."""
    t0 = time.perf_counter()
    ref_dt = get_as_of_datetime(as_of_dt)
    q = query.strip()
    if not q:
        return {"query": q, "matched_phones": [], "orders": [], "query_ms": 0.0}

    q_upper = q.upper()
    matched_phones: list[str] = []

    # 1. Exact indexed lookups via separate B-tree seeks (avoids OR + UPPER() full-table scan)
    exact_rows = conn.execute(
        """
        SELECT customer_phone FROM orders WHERE order_id = ?
        UNION
        SELECT customer_phone FROM orders WHERE awb = ?
        UNION
        SELECT customer_phone FROM orders WHERE customer_phone = ?
        """,
        (q_upper, q_upper, q),
    ).fetchall()
    matched_phones = [r["customer_phone"] for r in exact_rows]

    # 2. Prefix/partial fallback if no exact match
    if not matched_phones:
        like_q = f"%{q_upper}%"
        partial_rows = conn.execute(
            """
            SELECT DISTINCT customer_phone FROM orders
            WHERE UPPER(order_id) LIKE ? OR UPPER(awb) LIKE ? OR customer_phone LIKE ?
            LIMIT 10
            """,
            (like_q, like_q, f"%{q}%"),
        ).fetchall()
        matched_phones = [r["customer_phone"] for r in partial_rows]

    if not matched_phones:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return {"query": q, "matched_phones": [], "orders": [], "query_ms": elapsed_ms}

    placeholders = ",".join("?" for _ in matched_phones)
    order_rows = conn.execute(
        f"""
        SELECT * FROM orders
        WHERE customer_phone IN ({placeholders})
        ORDER BY created_at DESC
        """,
        matched_phones,
    ).fetchall()

    open_counts = _open_ticket_counts_by_phone(conn)
    orders = [
        _annotate_order(r, ref_dt, open_counts.get(r["customer_phone"], 0))
        for r in order_rows
    ]
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    return {
        "query": q,
        "matched_phones": matched_phones,
        "orders": orders,
        "query_ms": elapsed_ms,
    }


def list_tickets(
    conn: sqlite3.Connection,
    filter_mode: str = "open",
    as_of_dt: Optional[datetime] = None,
) -> list[dict]:
    """Return tickets enriched with customer's latest order, flags, and editable suggested reply."""
    ref_dt = get_as_of_datetime(as_of_dt)
    open_counts = _open_ticket_counts_by_phone(conn)

    if filter_mode == "resolved":
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status != 'open' ORDER BY created_at DESC"
        ).fetchall()
    elif filter_mode == "all":
        rows = conn.execute("SELECT * FROM tickets ORDER BY created_at DESC").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM tickets WHERE status = 'open' ORDER BY created_at DESC"
        ).fetchall()

    enriched: list[dict] = []
    for row in rows:
        t = dict(row)
        phone = t["customer_phone"]
        open_cnt = open_counts.get(phone, 0)

        latest_row = conn.execute(
            """
            SELECT * FROM orders
            WHERE customer_phone = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (phone,),
        ).fetchone()
        total_orders = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE customer_phone = ?",
            (phone,),
        ).fetchone()[0]

        latest_order = _annotate_order(latest_row, ref_dt, open_cnt) if latest_row else None
        is_delayed = bool(latest_order and latest_order["is_delayed"])
        multi_open = open_cnt > 1

        if filter_mode == "delayed" and not is_delayed:
            continue
        if filter_mode == "repeat" and not multi_open:
            continue

        t["open_ticket_count"] = open_cnt
        t["has_multiple_open_tickets"] = multi_open
        t["total_orders"] = int(total_orders)
        t["latest_order"] = latest_order
        t["is_delayed"] = is_delayed
        t["suggested_reply"] = t["sent_reply"] or suggest_reply(t, latest_order, is_delayed=is_delayed)
        enriched.append(t)

    return enriched


def list_delayed_shipped_orders(
    conn: sqlite3.Connection,
    as_of_dt: Optional[datetime] = None,
) -> list[dict]:
    """Return all orders shipped >7 days ago and still not delivered."""
    ref_dt = get_as_of_datetime(as_of_dt)
    cutoff_iso = (ref_dt - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")
    rows = conn.execute(
        """
        SELECT * FROM orders
        WHERE status = 'shipped' AND created_at < ?
        ORDER BY created_at ASC
        """,
        (cutoff_iso,),
    ).fetchall()
    open_counts = _open_ticket_counts_by_phone(conn)
    return [_annotate_order(r, ref_dt, open_counts.get(r["customer_phone"], 0)) for r in rows]


def save_ticket_reply(
    conn: sqlite3.Connection,
    ticket_id: str,
    reply_text: str,
    resolve: bool = True,
) -> Optional[dict]:
    """Persist edited reply and optionally mark ticket resolved."""
    existing = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    if not existing:
        return None
    new_status = "resolved" if resolve else "open"
    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute(
        """
        UPDATE tickets
        SET sent_reply = ?, status = ?, updated_at = ?
        WHERE ticket_id = ?
        """,
        (reply_text.strip(), new_status, now_iso, ticket_id),
    )
    conn.commit()
    updated = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()
    return dict(updated)


def get_dashboard_stats(
    conn: sqlite3.Connection,
    as_of_dt: Optional[datetime] = None,
) -> dict:
    ref_dt = get_as_of_datetime(as_of_dt)
    cutoff_iso = (ref_dt - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S")

    total_orders = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    total_revenue = conn.execute("SELECT COALESCE(SUM(total), 0) FROM orders").fetchone()[0]
    open_tickets = conn.execute("SELECT COUNT(*) FROM tickets WHERE status = 'open'").fetchone()[0]
    delayed_orders = conn.execute(
        "SELECT COUNT(*) FROM orders WHERE status = 'shipped' AND created_at < ?",
        (cutoff_iso,),
    ).fetchone()[0]
    repeat_customers = conn.execute(
        """
        SELECT COUNT(*) FROM (
            SELECT customer_phone FROM tickets
            WHERE status = 'open'
            GROUP BY customer_phone
            HAVING COUNT(*) > 1
        )
        """
    ).fetchone()[0]

    return {
        "total_orders": int(total_orders),
        "total_revenue": int(total_revenue),
        "avg_order_value": round(total_revenue / total_orders, 2) if total_orders else 0.0,
        "open_tickets": int(open_tickets),
        "delayed_shipped_orders": int(delayed_orders),
        "repeat_ticket_customers": int(repeat_customers),
        "as_of_date": ref_dt.strftime("%Y-%m-%d %H:%M"),
    }


def get_order_analytics(conn: sqlite3.Connection) -> dict:
    """Compute real SQLite breakdowns for the dashboard charts (trend, status, products)."""
    trend_rows = conn.execute(
        """
        SELECT substr(created_at, 1, 10) AS day,
               COUNT(*) AS order_count,
               COALESCE(SUM(total), 0) AS revenue
        FROM orders
        GROUP BY day
        ORDER BY day DESC
        LIMIT 14
        """
    ).fetchall()
    daily_trend = [
        {"day": r["day"], "orders": int(r["order_count"]), "revenue": int(r["revenue"])}
        for r in reversed(trend_rows)
    ]

    status_rows = conn.execute(
        """
        SELECT status, COUNT(*) AS cnt
        FROM orders
        GROUP BY status
        ORDER BY cnt DESC
        """
    ).fetchall()
    total_orders = sum(int(r["cnt"]) for r in status_rows) or 1
    by_status = [
        {
            "status": r["status"],
            "count": int(r["cnt"]),
            "pct": round((int(r["cnt"]) / total_orders) * 100, 1),
        }
        for r in status_rows
    ]

    all_items = conn.execute("SELECT items, total FROM orders").fetchall()
    product_stats: dict[str, dict] = {}
    for row in all_items:
        raw_item = row["items"]
        product_name = raw_item.rsplit(" x", 1)[0].strip() if " x" in raw_item else raw_item
        entry = product_stats.setdefault(product_name, {"product": product_name, "orders": 0, "revenue": 0})
        entry["orders"] += 1
        entry["revenue"] += int(row["total"])

    by_product = sorted(product_stats.values(), key=lambda x: x["revenue"], reverse=True)

    return {
        "daily_trend": daily_trend,
        "by_status": by_status,
        "by_product": by_product,
    }
