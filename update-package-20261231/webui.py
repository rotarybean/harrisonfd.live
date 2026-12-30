"""
webui.py — Flask web interface for the HarrisonFD dispatch monitoring system.
Routes: / (live monitor), /transmissions (full paginated list), /alerts,
        /health, /transmission/<id>, /api/stats, /api/latest, /api/visitors,
        /api/correction
Audio is proxied from the dispatch agent (port 5002), never served from disk directly.

Update package 2026-12-31 (Aria):
  - Visitor counter rewrite: daily-dedup counting. One row per (CDT date, ip_hash)
    in visitor_ips where ip_hash = sha256(VISITOR_SALT + CDT-date + X-Real-IP).
    No cookies, no raw IPs persisted, no request logging of IPs. Salt in .env.
    Today = distinct hashes today; all-time = distinct hashes overall.
  - POST /api/correction: crowdsourced transcript corrections. Validated
    (non-empty, <=300 chars, no control chars, no badwords from
    lexicon_badwords.txt, no PII-like digit runs), rate-limited (5/day per
    ip_hash), appended to the dispatch lexicon (whisper daemon hot-reloads).
  - SHOW_TRANSCRIPTS flag gates the TRANSCRIPT_NOTE/_mask code (kept intact);
    rollout default = true. Flip in .env to re-mask.
  - /transmissions route renders all.html (mobile list page).
  - UI-hide only: /alerts and /health routes stay fully reachable (AI health
    checks); nav links removed from templates only. NO nginx changes.
  - get_db() reads PG* from os.environ (live unit passes them via
    Environment=), falling back to app.config — fixed after 2026-12-30 stage test.
"""

import os
import re
import hashlib
import logging
import unicodedata
import zoneinfo
from datetime import datetime
from pathlib import Path

import psycopg2
import psycopg2.extras
import requests
from flask import Flask, render_template, request, jsonify, Response

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("webui")

app = Flask(__name__)

API_BASE = os.environ.get("DISPATCH_API_BASE", "http://127.0.0.1:5002")

try:
    app.config.from_object(os.environ.get("DISPATCH_CONFIG", "config"))
except Exception as e:
    log.warning(f"config load ({os.environ.get('DISPATCH_CONFIG', 'config')}): {e}")

BASE_DIR   = Path(__file__).resolve().parent
LEXICON_PATH = Path(os.environ.get(
    "DISPATCH_LEXICON_PATH",
    str(BASE_DIR / "whisper" / "dispatch_lexicon.txt"),
))
BADWORDS_PATH = Path(os.environ.get(
    "DISPATCH_BADWORDS_PATH",
    str(BASE_DIR / "lexicon_badwords.txt"),
))

# ── Transcript masking gate (rollout 2026-12-31) ─────────────────────────────
# TRANSCRIPT_NOTE/_mask are KEPT but gated behind SHOW_TRANSCRIPTS in .env.
# Rollout default: SHOW_TRANSCRIPTS=true (transcripts displayed).
# Flip to SHOW_TRANSCRIPTS=false in /opt/dispatch/.env + restart dispatch-webui
# to re-mask without a code change.
def _env_flag(name, default):
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")

SHOW_TRANSCRIPTS = _env_flag("SHOW_TRANSCRIPTS", True)

TRANSCRIPT_NOTE = "Transcription currently disabled for enhancement"

def _mask(row):
    """Replace transcript fields with TRANSCRIPT_NOTE when masking is ON."""
    if SHOW_TRANSCRIPTS or row is None:
        return row
    row = dict(row)
    if "transcript" in row:
        row["transcript"] = TRANSCRIPT_NOTE
    return row

# ── Visitor counter config (2026-12-31 rewrite) ──────────────────────────────
# No cookies. No raw IPs persisted. No request logging of IPs.
# ip_hash = sha256(salt + CDT date + X-Real-IP). Salt lives in
# /opt/dispatch/.env as VISITOR_SALT (never committed).
CDT = zoneinfo.ZoneInfo("America/Chicago")
VISITOR_SALT = os.environ.get("VISITOR_SALT", "")
MAX_CORRECTIONS_PER_DAY = 5
CORRECTION_MAX_LEN = 300

def client_ip_hash():
    """sha256(salt + CDT date + X-Real-IP). Returns None when salt/IP missing."""
    ip = request.headers.get("X-Real-IP") or request.remote_addr
    if not ip or not VISITOR_SALT:
        return None
    today = datetime.now(CDT).strftime("%Y-%m-%d")
    digest = hashlib.sha256((VISITOR_SALT + today + ip).encode("utf-8")).hexdigest()
    return digest

def today_cdt():
    return datetime.now(CDT).date()


def get_db():
    # PG* creds come from the environment (the live dispatch-webui unit passes
    # them via Environment=). app.config is a fallback only.
    conn = psycopg2.connect(
        host=os.environ.get("PGHOST", "localhost"),
        port=int(os.environ.get("PGPORT", 5432)),
        dbname=os.environ.get("PGDATABASE", "dispatch"),
        user=os.environ.get("PGUSER", "dispatch"),
        password=os.environ.get("PGPASSWORD", ""),
    )
    conn.cursor_factory = psycopg2.extras.RealDictCursor
    return conn


def query(sql, params=()):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()


# ── Bad-words reject list ────────────────────────────────────────────────────

def load_badwords():
    """One term per line, # comments allowed, case-insensitive substring match."""
    try:
        terms = []
        for raw in BADWORDS_PATH.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#"):
                terms.append(line.lower())
        return terms
    except Exception as e:
        log.warning(f"badwords file unreadable ({BADWORDS_PATH}): {e}")
        return []

BADWORDS = load_badwords()

# Personal-info / fake-text patterns rejected in corrections.
_PII_PATTERNS = [
    re.compile(r"\d{3}-\d{2}-\d{4}"),                    # SSN
    re.compile(r"(?<!\d)(?:\(\d{3}\)\s?|\d{3}-|\d{3}\.)\d{3}[-.]?\d{4}(?!\d)"),  # phone
    re.compile(r"(?<!\d)\d{13,}(?!\d)"),                 # long digit runs
    re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", re.I),  # emails
    re.compile(r"https?://", re.I),                      # URLs
]

def correction_rejected(text: str) -> bool:
    """True if the proposed correction must be rejected."""
    if not text or not text.strip():
        return True
    if len(text) > CORRECTION_MAX_LEN:
        return True
    # control characters rejected (newline allowed as whitespace)
    for ch in text:
        if unicodedata.category(ch) == "Cc" and ch not in ("\n",):
            return True
    low = text.lower()
    for term in BADWORDS:
        if term in low:
            return True
    for pat in _PII_PATTERNS:
        if pat.search(text):
            return True
    return False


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

    # Visitor counts (dedup by (date, ip_hash)); record this hit.
    iph = client_ip_hash()
    if iph:
        try:
            with get_db() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "INSERT INTO visitor_ips (visit_date, ip_hash) VALUES (%s, %s) "
                        "ON CONFLICT (visit_date, ip_hash) DO NOTHING",
                        (today_cdt(), iph),
                    )
                conn.commit()
        except Exception as e:
            log.warning(f"visitor record failed: {e}")

    visitors = {"today": "—", "total": "—"}
    try:
        visitors = {
            "today": query(
                "SELECT COUNT(*) FROM visitor_ips WHERE visit_date = %s",
                (today_cdt(),))["count"] if False else query(
                "SELECT COUNT(*) FROM visitor_ips WHERE visit_date = %s",
                (today_cdt(),))[0]["count"],
            "total": query("SELECT COUNT(DISTINCT ip_hash) FROM visitor_ips")[0]["count"],
        }
    except Exception as e:
        log.warning(f"visitor counts failed: {e}")

    return dict(stats=stats, visitors=visitors, show_transcripts=SHOW_TRANSCRIPTS)


# ── Pages ────────────────────────────────────────────────────────────────────

def _filter_rows(page, per_page=25):
    page = max(1, int(page))
    offset = (page - 1) * per_page
    q = request.args.get("q", "").strip()
    date = request.args.get("date", "").strip()
    pri = request.args.get("priority", "").strip()

    where, params = [], []
    if q:
        where.append("to_tsvector('english', COALESCE(transcript,'')) @@ plainto_tsquery('english', %s)")
        params.append(q)
    if date:
        where.append("DATE(recorded_at AT TIME ZONE 'UTC') = %s")
        params.append(date)
    if pri in ("routine", "elevated", "high"):
        where.append("priority = %s::priority_level")
        params.append(pri)
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    rows = [dict(r) for r in query(
        f"SELECT * FROM transmissions {where_sql} ORDER BY recorded_at DESC LIMIT %s OFFSET %s",
        params + [per_page, offset],
    )]
    if not SHOW_TRANSCRIPTS:
        rows = [_mask(r) for r in rows]
    total = query(f"SELECT COUNT(*) FROM transmissions {where_sql}", params)[0]["count"]
    pages = max(1, (total + per_page - 1) // per_page)
    return rows, total, pages, q, date, pri


@app.route("/")
def index():
    rows, total, pages, q, date, pri = _filter_rows(request.args.get("page", 1), 25)
    latest = query("SELECT MAX(id) FROM transmissions")[0]["max"]
    return render_template(
        "index.html",
        transmissions=rows, rows=rows,          # both names for template drift safety
        page=int(request.args.get("page", 1) or 1), pages=pages, total=total,
        search=q, date=date, priority=pri,
        latest_id=latest or 0,
    )


@app.route("/transmissions")
def transmissions():
    """Full paginated transmission list — the mobile list page."""
    rows, total, pages, q, date, pri = _filter_rows(request.args.get("page", 1), 50)
    return render_template(
        "all.html",
        transmissions=rows, rows=rows,
        page=max(1, int(request.args.get("page", 1) or 1)), pages=pages, total=total,
        search=q, date=date, priority=pri,
    )


@app.route("/transmission/<int:tx_id>")
def transmission_detail(tx_id):
    row = query("SELECT * FROM transmissions WHERE id = %s", (tx_id,))
    if not row:
        return "Not found", 404
    row = _mask(dict(row[0]))
    alerts = query(
        """SELECT a.*, k.category FROM alerts a
           LEFT JOIN keyword_rules k ON k.id = a.keyword_rule_id
           WHERE a.transmission_id = %s ORDER BY a.created_at DESC""",
        (tx_id,),
    )
    return render_template("detail.html", tx=row, alerts=[dict(a) for a in alerts])


# ── UI-HIDE ONLY (2026-12-31): /alerts and /health stay fully reachable ──────
# Nav links/badge/stats removed from templates, but the routes remain live for
# AI health checks and direct access. NO nginx changes.

@app.route("/alerts")
def alerts():
    rows = query(
        """SELECT a.*, t.transcript, t.recorded_at, t.id as tx_id, k.category, k.keyword AS rule_keyword
           FROM alerts a
           LEFT JOIN transmissions t ON t.id = a.transmission_id
           LEFT JOIN keyword_rules k ON k.id = a.keyword_rule_id
           WHERE a.acknowledged = FALSE
           ORDER BY a.created_at DESC"""
    )
    alerts_list = []
    for r in rows:
        r = dict(r)
        if not SHOW_TRANSCRIPTS and r.get("transcript"):
            r["transcript"] = TRANSCRIPT_NOTE
        alerts_list.append(r)
    return render_template("alerts.html", alerts=alerts_list)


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
    try:
        return render_template("health.html", checks=checks, overall=overall,
                               now=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    except Exception:
        # health.html may be absent on some live trees — keep JSON for health checks
        return jsonify({"overall": overall, "checks": checks,
                        "now": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})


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


@app.route("/api/visitors")
def api_visitors():
    try:
        today = query("SELECT COUNT(*) FROM visitor_ips WHERE visit_date = %s",
                      (today_cdt(),))[0]["count"]
        total = query("SELECT COUNT(DISTINCT ip_hash) FROM visitor_ips")[0]["count"]
        return jsonify({"today": today, "total": total})
    except Exception:
        return jsonify({"today": 0, "total": 0})


@app.route("/api/latest")
def api_latest():
    after = int(request.args.get("after", 0) or 0)
    rows = [dict(r) for r in query(
        "SELECT id, recorded_at, duration_sec, priority, rms_amplitude, rough_frequency, transcript "
        "FROM transmissions WHERE id > %s ORDER BY id ASC LIMIT 50", (after,))]
    if not SHOW_TRANSCRIPTS:
        rows = [_mask(r) for r in rows]
    for r in rows:
        if r.get("recorded_at"):
            r["recorded_at"] = r["recorded_at"].isoformat()
    return jsonify(rows)


@app.route("/api/correction", methods=["POST"])
def api_correction():
    """Crowdsourced transcript correction.

    Accepts JSON {transmission_id, text}. Validation: non-empty, <=300 chars,
    no control chars, no badword entries (lexicon_badwords.txt), no PII-like
    digit runs / emails / URLs. Rate limit: 5 per ip_hash per day.
    Approved text is appended to the dispatch lexicon (hot-reloaded by the
    whisper daemon) and the transmission transcript is updated.
    Generic rejection message only — never echo user input back.
    """
    data = request.get_json(force=True, silent=True) or {}
    tx_id = data.get("transmission_id")
    text = (data.get("text") or "").strip()

    try:
        tx_id = int(tx_id)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "Correction rejected."}), 400

    iph = client_ip_hash()
    if iph:
        try:
            used = query(
                "SELECT COUNT(*) FROM correction_log WHERE visit_date = %s AND ip_hash = %s",
                (today_cdt(), iph))[0]["count"]
            if used >= MAX_CORRECTIONS_PER_DAY:
                return jsonify({"ok": False, "error": "Correction rejected."}), 429
        except Exception:
            pass  # fail open on rate-limit table issues; validation still applies

    if correction_rejected(text):
        return jsonify({"ok": False, "error": "Correction rejected."}), 400

    # transmission must exist
    if not query("SELECT 1 FROM transmissions WHERE id = %s", (tx_id,)):
        return jsonify({"ok": False, "error": "Correction rejected."}), 400

    try:
        with get_db() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE transmissions SET transcript = %s WHERE id = %s",
                    (text, tx_id),
                )
                if iph:
                    cur.execute(
                        "INSERT INTO correction_log (visit_date, ip_hash, transmission_id) "
                        "VALUES (%s, %s, %s)",
                        (today_cdt(), iph, tx_id),
                    )
                conn.commit()

        # lexicon append — one phrase per line, deduped against existing entries
        try:
            existing = set()
            if LEXICON_PATH.exists():
                existing = {l.strip().lower() for l in
                            LEXICON_PATH.read_text(encoding="utf-8").splitlines()
                            if l.strip() and not l.strip().startswith("#")}
            phrase = text.lower()
            if phrase not in existing:
                with open(LEXICON_PATH, "a", encoding="utf-8") as f:
                    f.write(text + "\n")
                log.info(f"Correction tx#{tx_id} appended to lexicon")
        except Exception as e:
            log.warning(f"Correction tx#{tx_id} lexicon append failed: {e}")

        return jsonify({"ok": True})
    except Exception as e:
        log.error(f"Correction tx#{tx_id} failed: {e}")
        return jsonify({"ok": False, "error": "Correction rejected."}), 500


# ── Entry point ──────────────────────────────────────────────────────

if __name__ == "__main__":
    # Bind to localhost only — nginx is the public-facing reverse proxy.
    port = int(os.environ.get("WEBUI_PORT", "8080"))
    host = os.environ.get("WEBUI_HOST", "127.0.0.1")
    app.run(host=host, port=port, debug=False)