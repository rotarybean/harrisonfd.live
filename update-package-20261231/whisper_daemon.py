#!/usr/bin/env python3
"""
whisper_daemon.py — HarrisonFD Whisper transcription daemon
Runs on the OptiPlex (all-in-one local mode, 2026-12-07 retrofit).

Watches DISPATCH_WATCH_ROOT recursively for new WAV files (inotify).
For each new WAV:
  1. Transcribes with Whisper
  2. UPDATEs the transmissions row (agent already INSERTed it)
  3. POSTs to LLM service for priority scoring and keyword scan

Local-mode change: the agent archives WAVs immediately, so the daemon
also scans for DB rows whose transcript is still NULL on startup and
every SCAN_INTERVAL seconds — no more missed-file race.

False-positive cleanup (2026-12-14, Aria): the line-in capture picks
up pops, squelch bursts, and noise that Whisper correctly transcribes
as nothing. Those rows used to pile up in the UI forever. The rescan
loop now also runs cleanup_false_positives(), which deletes analyzed
rows whose transcript is empty, punctuation-only (dots), the single
word "you" (radio open/close squelch blips), or a subtitle-credit
hallucination ("Subs by www.zeoranger.co.uk" and friends), along with
their WAV files. Rows get a 2-minute grace period so the LLM service
can score them first.

Dispatch lexicon biasing (2026-12-17, Aria): dispatch_lexicon.txt
(one phrase per line, # comments) is loaded on startup and passed to
Whisper as initial_prompt so the model favors unit names, procedural
phrases, and local street names over generic English.

Lexicon hot-reload (2026-12-31, Aria): a background thread polls the
lexicon file every LEXICON_POLL_SECONDS (default 30s); when it changes,
LEXICON_PROMPT is rebuilt so crowdsourced corrections submitted via
POST /api/correction on the WebUI apply WITHOUT a daemon restart.
All existing behavior preserved: garbage/subtitle-hallucination
filters, confidence gate, cleanup_false_positives.

Hallucination guards (2026-12-17, Aria):
  - condition_on_previous_text=False (stops "AAAA..." repetition loops)
  - is_garbage(): blanks repeated-character garbage and canned
    subtitle-credit hallucinations
  - Confidence gate: segments with avg_logprob below MIN_SEGMENT_LOGPROB
    are dropped; if every segment is low-confidence the transcript is
    treated as noise (blanked). (2026-12-22, Aria)

All configuration via environment variables — see .env.example
"""

import os
import re
import sys
import time
import wave
import logging
import threading
import requests
from pathlib import Path

import whisper
import psycopg2
import inotify.adapters
import inotify.constants

# ── Config ───────────────────────────────────────────────────────────────────
WATCH_ROOT    = Path(os.environ.get("DISPATCH_WATCH_ROOT",   "/data/dispatch"))
WHISPER_MODEL = os.environ.get("WHISPER_MODEL",              "base.en")
SCAN_INTERVAL = int(os.environ.get("DISPATCH_SCAN_INTERVAL", "30"))
MAX_EMPTY_ATTEMPTS = int(os.environ.get("DISPATCH_MAX_EMPTY_ATTEMPTS", "3"))
STALE_MINUTES = int(os.environ.get("DISPATCH_STALE_MINUTES", "30"))
LEXICON_PATH  = Path(os.environ.get("DISPATCH_LEXICON_PATH",
                    str(Path(__file__).resolve().parent / "dispatch_lexicon.txt")))
MIN_SEGMENT_LOGPROB = float(os.environ.get("WHISPER_MIN_LOGPROB", "-1.0"))
LEXICON_POLL_SECONDS = int(os.environ.get("DISPATCH_LEXICON_POLL_SECONDS", "30"))

DB_HOST = os.environ.get("PGHOST",     "localhost")
DB_PORT = int(os.environ.get("PGPORT", 5432))
DB_NAME = os.environ.get("PGDATABASE", "dispatch")
DB_USER = os.environ.get("PGUSER",     "")
DB_PASS = os.environ.get("PGPASSWORD", "")

LLM_SERVICE_URL = os.environ.get("LLM_SERVICE_URL", "http://localhost:5002/internal/analyze")
LOG_LEVEL       = os.environ.get("LOG_LEVEL", "INFO")
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL),
    format="%(asctime)s [whisper] %(levelname)s %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)

# Populated in main() before any thread starts using it
MODEL = None
LEXICON_PROMPT = None

# Repeated-character garbage: >= 15 of the same letter in a row
_GARBAGE_RE = re.compile(r"(.)\1{14,}")

# Canned subtitle-credit hallucinations Whisper produces on noise
_SUBTITLE_RE = re.compile(
    r"(subs?\s*(by|created by)|subtitles?\s+(by|downloaded from)|"
    r"www\.\S+\.(co\.uk|com|org|net)|amara\.org|opensubtitle|"
    r"translated by|translated by)",
    re.IGNORECASE,
)


def load_lexicon() -> str:
    """Build the Whisper initial_prompt string from the lexicon file."""
    if not LEXICON_PATH.exists():
        log.warning(f"Lexicon file not found: {LEXICON_PATH} — biasing disabled")
        return None
    lines = []
    for raw in LEXICON_PATH.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        lines.append(line)
    prompt = " ".join(lines)
    log.info(f"Loaded dispatch lexicon: {len(lines)} phrases from {LEXICON_PATH}")
    return prompt


def lexicon_watcher():
    """Hot-reload the lexicon when the file changes (Aria 2026-12-31).

    Polls LEXICON_PATH every LEXICON_POLL_SECONDS; rebuilds LEXICON_PROMPT
    on mtime/size change so WebUI corrections apply without a restart.
    Simple polling instead of inotify: the file is small, this runs in a
    background thread, and polling survives file replacement/rotation.
    """
    global LEXICON_PROMPT
    last_stat = None
    try:
        st = LEXICON_PATH.stat()
        last_stat = (st.st_mtime_ns, st.st_size)
    except FileNotFoundError:
        pass
    while True:
        time.sleep(LEXICON_POLL_SECONDS)
        try:
            st = LEXICON_PATH.stat()
        except FileNotFoundError:
            continue
        cur = (st.st_mtime_ns, st.st_size)
        if cur == last_stat:
            continue
        last_stat = cur
        try:
            new_prompt = load_lexicon()
            if new_prompt is not None:
                LEXICON_PROMPT = new_prompt
                log.info("Lexicon hot-reloaded — new corrections will apply to future transcriptions")
        except Exception as e:
            log.warning(f"Lexicon hot-reload failed: {e}")


def get_db():
    return psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASS, connect_timeout=8,
    )


def get_wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as wf:
            return round(wf.getnframes() / float(wf.getframerate()), 2)
    except Exception as e:
        log.warning(f"Duration read failed {path.name}: {e}")
        return 0.0


def update_transcript(conn, wav_path: str, transcript: str, model: str):
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE transmissions SET transcript = %s, whisper_model = %s WHERE wav_path = %s RETURNING id",
                (transcript, model, wav_path),
            )
            row = cur.fetchone()
        conn.commit()
        return row[0] if row else None
    except Exception as e:
        log.error(f"DB update failed for {wav_path}: {e}")
        conn.rollback()
        return None


def is_garbage(text: str) -> bool:
    """True if the transcript is garbage: repeated-character loops,
    or a canned subtitle-credit hallucination (Aria 2026-12-22)."""
    if not text:
        return False
    if _SUBTITLE_RE.search(text):
        return True
    letters = re.sub(r"[^A-Za-z]", "", text)
    if len(letters) < 20:
        return False
    return bool(_GARBAGE_RE.search(text))


def transcribe(model, path: Path) -> str:
    log.info(f"Transcribing {path.name} …")
    result = model.transcribe(
        str(path),
        language="en",
        fp16=False,
        initial_prompt=LEXICON_PROMPT,
        condition_on_previous_text=False,
    )
    segments = result.get("segments", [])

    # Confidence gate (Aria 2026-12-22): drop low-confidence segments
    # (squelch blips "transcribed" as random English score very low on
    # avg_logprob). If everything is low-confidence, treat as noise.
    good = [s for s in segments if s.get("avg_logprob", -99) >= MIN_SEGMENT_LOGPROB]
    dropped = len(segments) - len(good)
    if dropped:
        log.info(f"  confidence gate: dropped {dropped} low-confidence segment(s)")
    if segments and not good:
        log.warning("  confidence gate: all segments low-confidence — treating as noise")
        return ""

    text = (result.get("text", "").strip() if good else "")
    if is_garbage(text):
        log.warning(f"  → garbage transcript suppressed: {text[:60]}…")
        text = ""
    log.info(f"  → {text[:80]}{'…' if len(text) > 80 else ''}")
    return text


def trigger_llm(tx_id: int, transcript: str, wav_path: str):
    try:
        r = requests.post(
            LLM_SERVICE_URL,
            json={"transmission_id": tx_id, "transcript": transcript, "wav_path": wav_path},
            timeout=5,
        )
        if r.status_code == 200:
            log.info(f"LLM service accepted tx#{tx_id}")
        else:
            log.warning(f"LLM service returned {r.status_code} for tx#{tx_id}")
    except Exception as e:
        log.warning(f"LLM service unreachable for tx#{tx_id}: {e}")


def process_wav(conn, wav_path: Path):
    model = MODEL
    duration = get_wav_duration(wav_path)
    if duration < 0.5:
        log.info(f"Skipping very short file ({duration}s): {wav_path.name}")
        return

    try:
        transcript = transcribe(model, wav_path)
    except Exception as e:
        log.error(f"Whisper failed on {wav_path.name}: {e}")
        transcript = ""

    tx_id = update_transcript(conn, str(wav_path), transcript, WHISPER_MODEL)

    if tx_id is None:
        log.warning(f"No DB row found for {wav_path.name}, retrying in 3s")
        time.sleep(3)
        tx_id = update_transcript(conn, str(wav_path), transcript, WHISPER_MODEL)

    if tx_id:
        trigger_llm(tx_id, transcript, str(wav_path))
    else:
        log.warning(
            f"No DB row for {wav_path.name} — transcript not saved for this pass; "
            "periodic rescan will retry if a row appears"
        )


def scan_untranscribed(conn):
    """Transcribe any DB rows with transcript IS NULL whose file exists."""
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, wav_path FROM transmissions
                   WHERE transcript IS NULL AND analyzed = FALSE
                   ORDER BY id LIMIT 50"""
            )
            rows = cur.fetchall()
    except Exception as e:
        log.warning(f"Rescan query failed: {e}")
        return

    for tx_id, wav_path in rows:
        path = Path(wav_path)
        if not path.exists():
            log.warning(f"Rescan: missing file for tx#{tx_id}: {wav_path}")
            continue
        log.info(f"Rescan: transcribing tx#{tx_id} {path.name}")
        process_wav(conn, path)


def cleanup_false_positives(conn):
    """Delete rows that contain no real speech (Aria 2026-12-14, 2026-12-22).

    The line-in capture picks up pops, squelch bursts, and noise that
    Whisper transcribes as nothing useful: empty strings, punctuation-only
    (". . . . ."), the single word "you" (squelch blips), or canned
    subtitle-credit hallucinations ("Subs by www.zeoranger.co.uk").
    Those rows pile up in the UI as unresolved "Transcribing..." entries.
    This pass deletes:

      - analyzed rows whose transcript is empty, punctuation-only,
        exactly "you" (case-insensitive), or matches the subtitle-credit
        hallucination pattern, older than 2 minutes (grace period so the
        LLM service can score the row first)

    The WAV file is deleted along with the DB row.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT id, wav_path FROM transmissions
                   WHERE analyzed = TRUE
                     AND (transcript IS NULL
                          OR btrim(transcript) = ''
                          OR btrim(transcript, '. ') = ''
                          OR lower(btrim(transcript)) = 'you'
                          OR transcript ~* '(subs?( by| created by)|subtitles? (by|downloaded from)|www\\.[a-z0-9.-]+\\.(co\\.uk|com|org|net)|amara\\.org|opensubtitle|trans?lated by)')
                     AND recorded_at < NOW() - INTERVAL '2 minutes'
                   LIMIT 100"""
            )
            for tx_id, wav_path in cur.fetchall():
                try:
                    if wav_path and Path(wav_path).exists():
                        Path(wav_path).unlink()
                        log.info(f"Cleanup: deleted WAV for empty tx#{tx_id}")
                except Exception as e:
                    log.warning(f"Cleanup: file delete failed tx#{tx_id}: {e}")
                cur.execute("DELETE FROM transmissions WHERE id = %s", (tx_id,))
                log.info(f"Cleanup: deleted empty-transcript tx#{tx_id}")
        conn.commit()
    except Exception as e:
        log.warning(f"Cleanup pass failed: {e}")
        conn.rollback()


def main():
    global MODEL, LEXICON_PROMPT

    if not all([DB_USER, DB_PASS]):
        log.error("Missing PGUSER or PGPASSWORD environment variables.")
        sys.exit(1)

    LEXICON_PROMPT = load_lexicon()

    log.info(f"Loading Whisper model: {WHISPER_MODEL}")
    MODEL = whisper.load_model(WHISPER_MODEL)
    log.info("Whisper ready.")

    log.info("Connecting to Postgres …")
    conn = get_db()
    log.info("Connected.")

    WATCH_ROOT.mkdir(parents=True, exist_ok=True)
    notifier = inotify.adapters.InotifyTree(
        str(WATCH_ROOT),
        mask=inotify.constants.IN_CLOSE_WRITE | inotify.constants.IN_CREATE,
    )
    log.info(f"Watching {WATCH_ROOT} recursively …")

    def rescan_loop():
        last_scan = 0.0
        while True:
            time.sleep(SCAN_INTERVAL)
            try:
                scan_untranscribed(conn)
                cleanup_false_positives(conn)
                last_scan = time.monotonic()
            except psycopg2.OperationalError:
                log.warning("DB connection lost during scan, reconnecting …")
                try:
                    nonlocal_conn = get_db()
                    scan_untranscribed(nonlocal_conn)
                    cleanup_false_positives(nonlocal_conn)
                    last_scan = time.monotonic()
                except Exception as e2:
                    log.error(f"DB reconnect failed during scan: {e2}")

    threading.Thread(target=rescan_loop, daemon=True, name="whisper-rescan").start()
    log.info(f"Rescan thread started (every {SCAN_INTERVAL}s).")

    # Lexicon hot-reload (2026-12-31): corrections from the WebUI apply
    # without restarting the daemon.
    threading.Thread(target=lexicon_watcher, daemon=True, name="lexicon-reload").start()
    log.info(f"Lexicon hot-reload thread started (poll every {LEXICON_POLL_SECONDS}s).")

    scan_untranscribed(conn)
    cleanup_false_positives(conn)

    try:
        for event in notifier.event_gen(yield_nones=False):
            (_, type_names, watch_path, filename) = event
            if "IN_CLOSE_WRITE" not in type_names: continue
            if not filename.endswith(".wav"): continue

            wav_path = Path(watch_path) / filename
            log.info(f"New WAV: {wav_path}")
            time.sleep(0.3)

            try:
                process_wav(conn, wav_path)
            except psycopg2.OperationalError:
                log.warning("DB connection lost, reconnecting …")
                try:
                    conn = get_db()
                    process_wav(conn, wav_path)
                except Exception as e2:
                    log.error(f"DB reconnect failed: {e2}")

    except KeyboardInterrupt:
        log.info("Shutting down.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()