#!/usr/bin/env bash
# ============================================================================
# stage_test.sh — run the STAGED webui.py on a spare port (8090) against the
# live database, smoke-test it, then KILL it. Never binds a public interface.
# Run on optiplex5060 as the dispatch service user:
#     set -a; . /opt/dispatch/.env; set +a
#     WEBUI_PORT=8090 WEBUI_HOST=127.0.0.1 bash /opt/dispatch/updates-20261231/stage_test.sh
# ============================================================================
set -uo pipefail

STAGE=/opt/dispatch/updates-20261231
PORT=8090
FAIL=0
log() { echo "[stage-test] $*"; }
fail(){ echo "[stage-test] !! $*" >&2; FAIL=1; }

# Refuse to run if the port is taken (don't disturb anything)
if ss -ltn 2>/dev/null | grep -q ":$PORT "; then
  echo "Port $PORT already in use — pick another or free it first."; exit 1
fi

# Launch staged webui, localhost only
WEBUI_PORT=$PORT WEBUI_HOST=127.0.0.1 \
  /opt/dispatch/venv/bin/python "$STAGE/webui.py" >/tmp/stage-test-webui.log 2>&1 &
PID=$!
cleanup() { kill "$PID" 2>/dev/null; wait "$PID" 2>/dev/null; }
trap cleanup EXIT

log "Started staged webui on 127.0.0.1:$PORT (pid $PID). Waiting for boot ..."
for i in $(seq 1 20); do
  code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || echo 000)
  [ "$code" = "200" ] && break
  sleep 1
done

code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/" || echo 000)
[ "$code" = "200" ] && log "PASS: / returns 200" || fail "/ returned $code"

body=$(curl -s "http://127.0.0.1:$PORT/" || true)
echo "$body" | grep -qi 'playpause-btn' && log "PASS: custom streamer markup present" || fail "custom streamer markup missing"
echo "$body" | grep -qi 'id="live-player" controls' && fail "native audio controls still present" || log "PASS: no native audio controls"
echo "$body" | grep -qi 'All Transmissions' && log "PASS: /transmissions nav link present" || fail "/transmissions nav link missing"
echo "$body" | grep -qiE '>\s*Alerts\s*<' && fail "Alerts nav link still present" || log "PASS: Alerts nav link removed"

code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PORT/transmissions" || echo 000)
[ "$code" = "200" ] && log "PASS: /transmissions returns 200" || fail "/transmissions returned $code"

health=$(curl -s "http://127.0.0.1:$PORT/health" || true)
echo "$health" | grep -qE 'overall|"checks"|db' && log "PASS: /health responds" || fail "/health did not respond as expected"

# /api/correction validation (expect 400 on bad input, never 500)
for payload in '{"transmission_id":1,"text":""}' \
               '{"transmission_id":1,"text":"fuck yeah"}' \
               '{"transmission_id":1,"text":"call 555-123-4567"}' \
               '{"transmission_id":"abc","text":"hello"}'; do
  rej=$(curl -s -o /dev/null -w '%{http_code}' -X POST "http://127.0.0.1:$PORT/api/correction" \
        -H 'Content-Type: application/json' -d "$payload" || echo 000)
  [ "$rej" = "400" ] && log "PASS: rejected bad payload ($rej)" || fail "bad payload not rejected (got $rej)"
done

vis=$(curl -s "http://127.0.0.1:$PORT/api/visitors" || true)
echo "$vis" | grep -q 'today' && log "PASS: /api/visitors responds" || fail "/api/visitors failed: $vis"

log "Staged webui log tail:"; tail -n 15 /tmp/stage-test-webui.log || true

if [ "$FAIL" -eq 0 ]; then
  log "=== STAGE TEST OK — killing test instance ==="
else
  log "=== STAGE TEST FAILURES — see above ==="
fi
# trap kills the instance on exit