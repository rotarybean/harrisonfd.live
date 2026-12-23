# ROLLBACK — harrisonfd.live Dec 31 2026 rollout

If the deploy goes wrong, restore from the timestamped backup taken by
deploy.sh (`/opt/dispatch/backups/rollout-<TS>/`) or, for a full pre-rollout
restore, `/opt/dispatch/backups/pre-20261231-update/`.

## Quick rollback (attended, run as root on optiplex5060)

```bash
# 1. Pick your backup dir
BK=/opt/dispatch/backups/rollout-<TS>     # or pre-20261231-update for full pre-rollout

# 2. Restore live files
sudo cp -a "$BK/webui.py"           /opt/dispatch/webui.py
sudo cp -a "$BK/whisper_daemon.py"  /opt/dispatch/whisper/whisper_daemon.py
sudo cp -a "$BK"/templates/.        /opt/dispatch/templates/
[ -f "$BK/dispatch_lexicon.txt" ] && sudo cp -a "$BK/dispatch_lexicon.txt" /opt/dispatch/whisper/dispatch_lexicon.txt
[ -f "$BK/.env" ] && sudo cp -a "$BK/.env" /opt/dispatch/.env

# 3. Restart (NOT dispatch-capture / dispatch-agent)
sudo systemctl restart dispatch-webui
sudo systemctl restart dispatch-whisper

# 4. Verify
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8080/   # want 200
curl -s http://127.0.0.1:8080/health | head -c 200
```

## Notes

- The DB migration (migrate_v4.sql) only ADDS tables (visitor_ips,
  correction_log). Old code ignores them — no rollback needed for the schema.
- If .env was restored from backup, the VISITOR_SALT line disappears; the
  visitor counter then records nothing (client_ip_hash returns None) until a
  salt is re-added. That is a safe failure mode.
- dispatch-whisper restart is safe: it re-loads the lexicon and resumes the
  rescan loop; no in-flight transcription is lost except the current WAV
  (it will be re-picked-up by the NULL-transcript rescan).
- Never restart dispatch-capture or dispatch-agent during rollback.
- nginx is never touched by this package.