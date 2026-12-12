"""Tests for Part C: Dataset, SQLite indexed search, flags, suggested replies, and Flask API."""

from __future__ import annotations

import csv
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from support_tool.app import create_app
from support_tool.db import (
    get_connection,
    list_delayed_shipped_orders,
    list_tickets,
    search_customer_orders,
    sync_from_csv,
)
from support_tool.replies import suggest_reply


def test_dataset_size_and_seed_rows():
    with (ROOT / "data" / "orders.csv").open(encoding="utf-8", newline="") as f:
        orders = list(csv.DictReader(f))
    with (ROOT / "data" / "tickets.csv").open(encoding="utf-8", newline="") as f:
        tickets = list(csv.DictReader(f))

    assert len(orders) == 1000
    assert [o["order_id"] for o in orders[:4]] == ["DB10231", "DB10232", "DB10233", "DB10234"]
    assert [t["ticket_id"] for t in tickets[:2]] == ["T501", "T502"]


def test_search_by_phone_order_id_awb_and_newest_first(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    sync_from_csv(conn, force=True)
    as_of = datetime(2026, 12, 11, 22, 0, 0)

    # Search by order ID DB10231 -> returns all Asha R (9876500011) orders, newest first
    res_order = search_customer_orders(conn, "DB10231", as_of_dt=as_of)
    assert "9876500011" in res_order["matched_phones"]
    timestamps = [o["created_at"] for o in res_order["orders"]]
    assert timestamps == sorted(timestamps, reverse=True)
    assert res_order["orders"][0]["order_id"] == "DB10233"

    # Search by AWB DL883355 -> returns Meera S (DB10234)
    res_awb = search_customer_orders(conn, "DL883355", as_of_dt=as_of)
    assert any(o["order_id"] == "DB10234" for o in res_awb["orders"])

    # Search by phone 9876500022 -> Rohit K (DB10232)
    res_phone = search_customer_orders(conn, "9876500022", as_of_dt=as_of)
    assert any(o["order_id"] == "DB10232" for o in res_phone["orders"])


def test_flags_delayed_and_multiple_open_tickets(tmp_path):
    conn = get_connection(tmp_path / "test.db")
    sync_from_csv(conn, force=True)
    as_of = datetime(2026, 12, 11, 22, 0, 0)

    delayed = list_delayed_shipped_orders(conn, as_of_dt=as_of)
    delayed_ids = {o["order_id"] for o in delayed}
    # DB10231 was shipped 2026-11-20 (>7 days before 2026-12-11)
    assert "DB10231" in delayed_ids
    # DB10232 is delivered, DB10233 is packed, DB10234 is returned -> none should be in delayed shipped
    assert "DB10232" not in delayed_ids
    assert "DB10233" not in delayed_ids
    assert "DB10234" not in delayed_ids

    repeat_tickets = list_tickets(conn, filter_mode="repeat", as_of_dt=as_of)
    assert len(repeat_tickets) > 0
    assert all(t["open_ticket_count"] > 1 for t in repeat_tickets)


def test_suggested_replies_cover_all_statuses():
    base_order = {
        "order_id": "DB10231",
        "customer_name": "Asha R",
        "items": "Cold Brew 6-pack x1",
        "courier": "Delhivery",
        "awb": "DL883201",
    }
    for status in ("packed", "shipped", "delivered", "returned"):
        order = {**base_order, "status": status}
        reply = suggest_reply({}, order, is_delayed=(status == "shipped"))
        assert "DB10231" in reply
        assert "Asha" in reply
    assert "Order ID" in suggest_reply({}, None)


def test_flask_endpoints_and_reply_persistence(tmp_path):
    app = create_app(db_path=tmp_path / "web.db")
    client = app.test_client()

    assert client.get("/").status_code == 200

    stats = client.get("/api/stats").get_json()
    assert stats["total_orders"] == 1000
    assert stats["total_revenue"] > 0
    assert stats["delayed_shipped_orders"] > 0
    assert stats["repeat_ticket_customers"] > 0

    analytics = client.get("/api/analytics").get_json()
    assert len(analytics["daily_trend"]) > 0
    assert len(analytics["by_status"]) == 4
    assert len(analytics["by_product"]) >= 4

    search = client.get("/api/search?q=DB10231").get_json()
    assert len(search["orders"]) >= 2

    # Edit and resolve ticket T501
    resp = client.post(
        "/api/tickets/T501/reply",
        json={"reply": "Hi Asha, your order DB10233 is packed and DB10231 is escalated.", "resolve": True},
    )
    assert resp.status_code == 200
    updated = resp.get_json()["ticket"]
    assert updated["status"] == "resolved"
    assert "escalated" in updated["sent_reply"]

    # Brew Buddy chat endpoint (zero-LLM order-status route works offline)
    chat_resp = client.post("/api/chat", json={"question": "My order hasn't arrived.", "use_cache": False})
    assert chat_resp.status_code == 200
    chat_data = chat_resp.get_json()
    assert chat_data["route"] == "rule-order-status"
    assert "Order ID" in chat_data["answer"]
