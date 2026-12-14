"""
webui.py — Flask web interface for the HarrisonFD dispatch monitoring system.
Routes: / (recent), /alerts, /health, /api/stats
Audio is proxied from the dispatch agent (port 5002), never served from disk directly.
"""

import os
import logging
from datetime import datetime

import psycopg2
import psycopg2.extras
import requests
from flask import Flask, render_template, request, jsonify, Response

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("webui")

app = Flask(__name__)

API_BASE = os.environ.get("DISPATCH_API_BASE", "http://127.0.0.1:5002")

app.config.from_object(os.environ.get("DISPATCH_CONFIG", "config"))


def get_db():
    conn = psycopg2.connect(
        host=app.config.get("PGHOST", "localhost"),
        port=int(app.config.get("PGPORT", 5432)),
        dbname=app.config["PGDATABASE"],
        user=app.config["PGUSER"],
        password=app.config["PGPASSWORD"],
    )
    conn.cursor_factory = psycopg2.extras.RealDictCursor
    return conn


def query(sql, params=()):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


# ── Context processor: stats for base.html ───────────────────────────────────

@app.context_processor
def inject_globals():
    try:
        stats = {
            "transmissions_today": query(
                "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE")[0]["count"],
            "elevated_today": query(
                "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'elevated'")[0]["count"],
            "high_today": query(
                "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'high'")[0]["count"],
            "unacked_alerts": query(
                "SELECT COUNT(*) FROM alerts WHERE acknowledged = FALSE")[0]["count"],
            "total_all_time": query("SELECT COUNT(*) FROM transmissions")[0]["count"],
        }
    except Exception as e:
        log.warning(f"inject_globals stats: {e}")
        stats = {}
    return dict(stats=stats)


# ── Pages ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    page = int(request.args.get("page", 1))
    per_page = 25
    offset = (page - 1) * per_page
    rows = query(
        "SELECT * FROM transmissions ORDER BY recorded_at DESC LIMIT %s OFFSET %s",
        (per_page, offset),
    )
    total = query("SELECT COUNT(*) FROM transmissions")[0]["count"]
    pages = (total + per_page - 1) // per_page
    return render_template("index.html", rows=rows, page=page, pages=pages, total=total)


@app.route("/alerts")
def alerts():
    rows = query(
        """SELECT a.*, t.transcript, t.recorded_at, t.id as tx_id
           FROM alerts a
           LEFT JOIN transmissions t ON t.id = a.transmission_id
           ORDER BY a.acknowledged ASC, a.created_at DESC"""
    )
    return render_template("alerts.html", rows=rows)


@app.route("/alerts/<int:alert_id>/ack", methods=["POST"])
def ack_alert(alert_id):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE alerts SET acknowledged = TRUE WHERE id = %s", (alert_id,))
        conn.commit()
    return jsonify({"ok": True})


@app.route("/health")
def health():
    checks = {}
    try:
        query("SELECT 1")
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "error"
    try:
        r = requests.get(f"{API_BASE}/health", timeout=2)
        checks["agent"] = "ok" if r.ok else "error"
    except Exception:
        checks["agent"] = "error"
    overall = "ok" if all(v == "ok" for v in checks.values()) else "error"
    return render_template("health.html", checks=checks, overall=overall,
                           now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


# ── Audio proxy (streams from agent; no direct disk access) ─────────────────

@app.route("/audio/<int:tx_id>")
def audio_proxy(tx_id):
    try:
        r = requests.get(
            f"{API_BASE}/transmissions/{tx_id}/audio",
            stream=True, timeout=10,
        )
        r.raise_for_status()
        return Response(
            r.iter_content(chunk_size=8192),
            content_type="audio/wav",
            headers={"Accept-Ranges": "bytes"},
        )
    except Exception as e:
        log.error(f"Audio proxy error tx#{tx_id}: {e}")
        return "Audio unavailable", 502


# ── API ──────────────────────────────────────────────────────────────────────

@app.route("/api/stats")
def api_stats():
    return jsonify({
        "transmissions_today": query(
            "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE")[0]["count"],
        "elevated_today": query(
            "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'elevated'")[0]["count"],
        "high_today": query(
            "SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'high'")[0]["count"],
        "unacked_alerts": query(
            "SELECT COUNT(*) FROM alerts WHERE acknowledged = FALSE")[0]["count"],
        "total_all_time": query("SELECT COUNT(*) FROM transmissions")[0]["count"],
    })


# ── Entry point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Bind to localhost only — nginx is the public-facing reverse proxy.
    app.run(host="127.0.0.1", port=8080, debug=False)