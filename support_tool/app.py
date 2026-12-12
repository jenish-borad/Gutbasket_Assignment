"""Flask web app for Daily Brew's "Where is my order?" internal support tool."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

import optimized
from support_tool.db import (
    DEFAULT_DB_PATH,
    DEFAULT_ORDERS_CSV,
    DEFAULT_TICKETS_CSV,
    get_connection,
    get_dashboard_stats,
    get_order_analytics,
    list_delayed_shipped_orders,
    list_tickets,
    save_ticket_reply,
    search_customer_orders,
    sync_from_csv,
)

load_dotenv()


def create_app(
    db_path: Optional[Path | str] = None,
    orders_csv: Optional[Path | str] = None,
    tickets_csv: Optional[Path | str] = None,
) -> Flask:
    app = Flask(
        __name__,
        template_folder=str(Path(__file__).resolve().parent / "templates"),
        static_folder=str(Path(__file__).resolve().parent / "static"),
    )

    resolved_db = Path(db_path) if db_path else DEFAULT_DB_PATH
    resolved_orders = Path(orders_csv) if orders_csv else DEFAULT_ORDERS_CSV
    resolved_tickets = Path(tickets_csv) if tickets_csv else DEFAULT_TICKETS_CSV

    conn = get_connection(resolved_db)
    sync_from_csv(conn, orders_csv=resolved_orders, tickets_csv=resolved_tickets, force=False)
    app.config["DB_CONN"] = conn
    app.config["BREW_RETRIEVER"] = optimized.KBRetriever(optimized.load_kb_entries())
    app.config["BREW_CACHE"] = optimized.ResponseCache()

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/stats")
    def api_stats():
        return jsonify(get_dashboard_stats(app.config["DB_CONN"]))

    @app.get("/api/analytics")
    def api_analytics():
        return jsonify(get_order_analytics(app.config["DB_CONN"]))

    @app.get("/api/search")
    def api_search():
        q = request.args.get("q", "")
        return jsonify(search_customer_orders(app.config["DB_CONN"], q))

    @app.get("/api/tickets")
    def api_tickets():
        filter_mode = request.args.get("filter", "open")
        tickets = list_tickets(app.config["DB_CONN"], filter_mode=filter_mode)
        return jsonify({"tickets": tickets, "count": len(tickets)})

    @app.get("/api/delayed-orders")
    def api_delayed_orders():
        orders = list_delayed_shipped_orders(app.config["DB_CONN"])
        return jsonify({"orders": orders, "count": len(orders)})

    @app.post("/api/tickets/<ticket_id>/reply")
    def api_reply_ticket(ticket_id: str):
        body = request.get_json(silent=True) or {}
        reply_text = body.get("reply", "")
        resolve = bool(body.get("resolve", True))
        if not reply_text.strip():
            return jsonify({"error": "Reply text cannot be empty."}), 400
        updated = save_ticket_reply(app.config["DB_CONN"], ticket_id, reply_text, resolve=resolve)
        if not updated:
            return jsonify({"error": f"Ticket {ticket_id} not found."}), 404
        return jsonify({"ticket": updated})

    @app.post("/api/sync-csv")
    def api_sync_csv():
        sync_from_csv(
            app.config["DB_CONN"],
            orders_csv=resolved_orders,
            tickets_csv=resolved_tickets,
            force=True,
        )
        return jsonify({"ok": True, "stats": get_dashboard_stats(app.config["DB_CONN"])})

    @app.post("/api/chat")
    def api_chat():
        body = request.get_json(silent=True) or {}
        question = (body.get("question") or "").strip()
        use_cache = bool(body.get("use_cache", True))
        if not question:
            return jsonify({"error": "Question cannot be empty."}), 400
        try:
            res = optimized.answer(
                question,
                retriever=app.config["BREW_RETRIEVER"],
                cache=app.config["BREW_CACHE"],
                use_cache=use_cache,
            )
            return jsonify(res)
        except Exception as exc:
            return jsonify({"error": str(exc)}), 500

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    host = "0.0.0.0" if "PORT" in os.environ else "127.0.0.1"
    print(f"Daily Brew Support Tool running at http://{host}:{port}")
    app.run(host=host, port=port, debug=False)
