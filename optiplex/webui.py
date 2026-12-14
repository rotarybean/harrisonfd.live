"""
webui.py — Flask web interface for the dispatch monitoring system.
Routes: / (recent), /transmissions (searchable), /alerts, /health, /api/*
"""

import os
import logging
from datetime import datetime, date, timedelta

import psycopg2
import psycopg2.extras
import requests
from flask import Flask, render_template, request, jsonify, send_file, redirect, url_for, abort

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("webui")

app = Flask(__name__)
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


def audio_path(rel_path: str):
    """Resolve stored audio path, blocking traversal outside /data/dispatch."""
    p = os.path.realpath(os.path.join(app.config.get("AUDIO_ROOT", "/data/dispatch"), rel_path))
    root = os.path.realpath(app.config.get("AUDIO_ROOT", "/data/dispatch"))
    if not p.startswith(root + os.sep):
        abort(403)
    return p


# ── Context processor: stats + visitors for base.html ──────────────────────

@app.context_processor
def inject_globals():
    try:
        stats = {
            "transmissions_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE")[0]["count"],
            "elevated_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'elevated'")[0]["count"],
            "high_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'high'")[0]["count"],
            "unacked_alerts": query("SELECT COUNT(*) FROM alerts WHERE acknowledged = FALSE")[0]["count"],
            "total_all_time": query("SELECT COUNT(*) FROM transmissions")[0]["count"],
        }
    except Exception as e:
        log.warning(f"inject_globals stats: {e}")
        stats = {}

    try:
        visitors = {
            "today": query("SELECT COUNT(*) FROM visitors WHERE visit_date = CURRENT_DATE")[0]["count"],
            "total": query("SELECT COUNT(*) FROM visitors")[0]["count"],
        }
    except Exception as e:
        log.warning(f"inject_globals visitors: {e}")
        visitors = {"today": 0, "total": 0}

    return dict(stats=stats, visitors=visitors)


# ── Visitor tracking ────────────────────────────────────────────────────────

@app.before_request
def track_visitor():
    if request.path.startswith(("/static/", "/audio/", "/api/", "/favicon")):
        return
    ip = request.headers.get("X-Forwarded-For", request.remote_addr)
    ip = ip.split(",")[0].strip()
    ua = request.headers.get("User-Agent", "")[:500]
    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO visitors (ip, user_agent, visit_date) VALUES (%s, %s, CURRENT_DATE)",
                    (ip, ua),
                )
            conn.commit()
    except Exception as e:
        log.warning(f"visitor tracking: {e}")


# ── Pages ───────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    page = int(request.args.get("page", 1))
    per_page = 25
    offset = (page - 1) * per_page

    rows = query(
        """SELECT * FROM transmissions
           ORDER BY recorded_at DESC LIMIT %s OFFSET %s""",
        (per_page, offset),
    )
    total = query("SELECT COUNT(*) FROM transmissions")[0]["count"]
    pages = (total + per_page - 1) // per_page
    return render_template("index.html", rows=rows, page=page, pages=pages, total=total)


@app.route("/transmissions")
def transmissions():
    q = request.args.get("q", "").strip()
    priority = request.args.get("priority", "")
    date_from = request.args.get("from", "")
    date_to = request.args.get("to", "")
    page = int(request.args.get("page", 1))
    per_page = 50
    offset = (page - 1) * per_page

    conditions, params = [], []
    if q:
        conditions.append("transcript ILIKE %s")
        params.append(f"%{q}%")
    if priority:
        conditions.append("priority = %s")
        params.append(priority)
    if date_from:
        conditions.append("recorded_at::date >= %s")
        params.append(date_from)
    if date_to:
        conditions.append("recorded_at::date <= %s")
        params.append(date_to)

    where = ("WHERE " + " AND ".join(conditions)) if conditions else ""
    rows = query(f"SELECT * FROM transmissions {where} ORDER BY recorded_at DESC LIMIT %s OFFSET %s", (*params, per_page, offset))
    total = query(f"SELECT COUNT(*) FROM transmissions {where}", params)[0]["count"]
    pages = (total + per_page - 1) // per_page
    return render_template(
        "transmissions.html", rows=rows, page=page, pages=pages,
        total=total, q=q, priority=priority, date_from=date_from, date_to=date_to,
    )


@app.route("/transmissions/<int:tx_id>")
def transmission_detail(tx_id):
    row = query("SELECT * FROM transmissions WHERE id = %s", (tx_id,))
    if not row:
        abort(404)
    alerts = query("SELECT * FROM alerts WHERE transmission_id = %s", (tx_id,))
    return render_template("detail.html", tx=row[0], alerts=alerts)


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
    # DB
    try:
        query("SELECT 1")
        checks["db"] = "ok"
    except Exception:
        checks["db"] = "error"
    # Whisper daemon
    try:
        r = requests.get(f"http://localhost:{app.config.get('AGENT_PORT', 5002)}/health", timeout=2)
        checks["whisper"] = "ok" if r.ok else "error"
    except Exception:
        checks["whisper"] = "error"
    # Audio dir
    checks["audio_dir"] = "ok" if os.path.isdir(app.config.get("AUDIO_ROOT", "/data/dispatch")) else "error"
    overall = "ok" if all(v == "ok" for v in checks.values()) else "error"
    return render_template("health.html", checks=checks, overall=overall,
                           now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


# ── Audio streaming ─────────────────────────────────────────────────────────

@app.route("/audio/<path:rel_path>")
def serve_audio(rel_path):
    p = audio_path(rel_path)
    if not os.path.isfile(p):
        abort(404)
    return send_file(p, mimetype="audio/wav")


# ── API ─────────────────────────────────────────────────────────────────────

@app.route("/api/stats")
def api_stats():
    return jsonify({
        "transmissions_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE")[0]["count"],
        "elevated_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'elevated'")[0]["count"],
        "high_today": query("SELECT COUNT(*) FROM transmissions WHERE recorded_at::date = CURRENT_DATE AND priority = 'high'")[0]["count"],
        "unacked_alerts": query("SELECT COUNT(*) FROM alerts WHERE acknowledged = FALSE")[0]["count"],
        "total_all_time": query("SELECT COUNT(*) FROM transmissions")[0]["count"],
    })


@app.route("/api/visitors")
def api_visitors():
    return jsonify({
        "today": query("SELECT COUNT(*) FROM visitors WHERE visit_date = CURRENT_DATE")[0]["count"],
        "total": query("SELECT COUNT(*) FROM visitors")[0]["count"],
    })


@app.route("/api/transmissions")
def api_transmissions():
    page = int(request.args.get("page", 1))
    per_page = min(int(request.args.get("per_page", 50)), 200)
    offset = (page - 1) * per_page
    rows = query(
        "SELECT * FROM transmissions ORDER BY recorded_at DESC LIMIT %s OFFSET %s",
        (per_page, offset),
    )
    total = query("SELECT COUNT(*) FROM transmissions")[0]["count"]
    return jsonify({"total": total, "page": page, "per_page": per_page, "rows": rows})


# ── Entry point ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080, debug=False)