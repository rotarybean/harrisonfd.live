#!/usr/bin/env bash
# ============================================================================
# deploy.sh — harrisonfd.live Dec 31 2026 attended rollout
# Run ON optiplex5060 as the dispatch service user (NOT root):
#     bash /opt/dispatch/updates-20261231/deploy.sh
# The dispatch service user owns /opt/dispatch and may systemctl restart
# dispatch-webui / dispatch-whisper without sudo.
#
# Steps: backup live -> apply DB migration -> copy staged files ->
#        update .env (SHOW_TRANSCRIPTS, VISITOR_SALT) -> verify banner gone ->
#        restart dispatch-webui + dispatch-whisper -> smoke tests.
#
# NEVER touches nginx. ROLLBACK: see ROLLBACK.md in this directory.
# ============================================================================
set -euo pipefail

DISPATCH=/opt/dispatch
STAGE=/opt/dispatch/updates-20261231
TS=$(date +%Y%m%d-%H%M%S)
BACKUP=/opt/dispatch/backups/rollout-${TS}
FAIL=0

log()  { echo "[deploy $(date +%H:%M:%S)] $*"; }
fail() { echo "[deploy] !! $*" >&2; FAIL=1; }

# ── 0. Preflight ────────────────────────────────────────────────────────────
[ -d "$STAGE/templates" ] || { echo "Staging dir missing: $STAGE"; exit 1; }
for f in "$STAGE/webui.py" "$STAGE/whisper_daemon.py" "$STAGE/lexicon_badwords.txt" \
         "$STAGE/templates/base.html" "$STAGE/templates/index.html" \
         "$STAGE/templates/all.html" "$STAGE/sql/migrate_v4.sql"; do
  [ -f "$f" ] || { echo "Missing staged file: $f"; exit 1; }
done
log "Preflight OK (running as $(id -un))."

# ── 1. Timestamped backup of live files ─────────────────────────────────────
log "Backing up live files to $BACKUP ..."
mkdir -p "$BACKUP/templates"
cp -a "$DISPATCH/webui.py"                  "$BACKUP/webui.py"
cp -a "$DISPATCH/whisper/whisper_daemon.py" "$BACKUP/whisper_daemon.py"
cp -a "$DISPATCH"/templates/.              "$BACKUP/templates/"
cp -a "$DISPATCH/whisper/dispatch_lexicon.txt" "$BACKUP/dispatch_lexicon.txt" 2>/dev/null || true
cp -a "$DISPATCH/.env"                     "$BACKUP/.env"

# ── 2. DB migration (visitor_ips + correction_log) ──────────────────────────
log "Applying migrate_v4.sql ..."
# Uses PG* credentials from the service environment (.env is NOT auto-sourced;
# export them first if needed: set -a; . /opt/dispatch/.env; set +a)
if [ -n "${PGUSER:-}" ] && [ -n "${PGPASSWORD:-}" ]; then
  psql -h "${PGHOST:-localhost}" -U "$PGUSER" -d "${PGDATABASE:-dispatch}" \
       -f "$STAGE/sql/migrate_v4.sql" || fail "migration failed — aborting before copying files"
else
  fail "PGUSER/PGPASSWORD not set — run: set -a; . /opt/dispatch/.env; set +a; then re-run"
  exit 1
fi
[ "$FAIL" -eq 0 ] || exit 1

# ── 3. Copy staged files into place ─────────────────────────────────────────
log "Copying staged files ..."
install -m 644 "$STAGE/webui.py"              "$DISPATCH/webui.py"
install -m 644 "$STAGE/whisper_daemon.py"     "$DISPATCH/whisper/whisper_daemon.py"
install -m 644 "$STAGE/lexicon_badwords.txt"  "$DISPATCH/lexicon_badwords.txt"
install -m 644 "$STAGE/templates/base.html"   "$DISPATCH/templates/base.html"
install -m 644 "$STAGE/templates/index.html"  "$DISPATCH/templates/index.html"
install -m 644 "$STAGE/templates/all.html"    "$DISPATCH/templates/all.html"

# ── 4. .env: SHOW_TRANSCRIPTS=true + VISITOR_SALT ───────────────────────────
log "Updating $DISPATCH/.env ..."
if ! grep -q '^SHOW_TRANSCRIPTS=' "$DISPATCH/.env"; then
  echo 'SHOW_TRANSCRIPTS=true' >> "$DISPATCH/.env"
else
  sed -i 's/^SHOW_TRANSCRIPTS=.*/SHOW_TRANSCRIPTS=true/' "$DISPATCH/.env"
fi
if ! grep -q '^VISITOR_SALT=' "$DISPATCH/.env"; then
  echo "VISITOR_SALT=$(openssl rand -hex 32)" >> "$DISPATCH/.env"
  log "VISITOR_SALT generated (value not logged)."
fi

# ── 5. Banner removal check ─────────────────────────────────────────────────
# The staged index.html contains NO banner markup, so the copy in step 3
# removed it. Verify:
if grep -qi 'Many updates and optimizations' "$DISPATCH/templates/index.html"; then
  fail "banner text still present in index.html"
else
  log "PASS: banner removed from index.html (staged copy has no banner)."
fi

# ── 6. Restart services ─────────────────────────────────────────────────────
log "Restarting dispatch-webui ..."
systemctl restart dispatch-webui
log "Restarting dispatch-whisper (picks up new daemon + lexicon hot-reload) ..."
systemctl restart dispatch-whisper
sleep 4

# ── 7. Smoke tests ──────────────────────────────────────────────────────────
log "Smoke tests ..."
code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/ || echo 000)
[ "$code" = "200" ] && log "PASS: / returns 200" || fail "/ returned $code"

if curl -s http://127.0.0.1:8080/ | grep -qi 'Many updates and optimizations'; then
  fail "banner still visible on /"
else
  log "PASS: banner gone from /"
fi

health=$(curl -s http://127.0.0.1:8080/health || true)
if echo "$health" | grep -qE 'overall|"checks"|db'; then
  log "PASS: /health responds"
else
  fail "/health did not respond as expected"
fi

rej=$(curl -s -o /dev/null -w '%{http_code}' -X POST http://127.0.0.1:8080/api/correction \
      -H 'Content-Type: application/json' -d '{"transmission_id":1,"text":""}' || echo 000)
[ "$rej" = "400" ] && log "PASS: /api/correction rejects empty text (400)" \
                   || fail "/api/correction bad-input rejection returned $rej (want 400)"

code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/transmissions || echo 000)
[ "$code" = "200" ] && log "PASS: /transmissions returns 200" || fail "/transmissions returned $code"

# ── Result ──────────────────────────────────────────────────────────────────
if [ "$FAIL" -eq 0 ]; then
  log "=== DEPLOY OK — backup at $BACKUP ==="
  log "Reminder: verify https://harrisonfd.live manually (attended rollout)."
else
  log "=== DEPLOY FINISHED WITH FAILURES — review above; rollback: $STAGE/ROLLBACK.md ==="
  exit 1
fi