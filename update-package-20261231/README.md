# harrisonfd.live frontend update package — Dec 31 2026 attended rollout

This folder is the BUILD STAGING copy of the update package prepared by Aria for the
attended Dec 31 23:59 CT rollout on optiplex5060. The authoritative working copy lives
in the staging directory on the server: **/opt/dispatch/updates-20261231/**.

## Contents

| File | Purpose |
|---|---|
| `webui.py` | Updated Flask WebUI: daily-dedup visitor counter (sha256 salt+date+X-Real-IP, `visitor_ips` table), POST /api/correction (validated, rate-limited, appends to dispatch lexicon), SHOW_TRANSCRIPTS config flag, /transmissions route |
| `whisper_daemon.py` | Whisper daemon + lexicon hot-reload (corrections apply without restart). All existing filters preserved |
| `templates/base.html` | Nav cleanup (no Alerts/Status/flashing badge), Today + All Time stats only, collapsible mobile nav, responsive CSS |
| `templates/index.html` | Custom streamer (play/pause + volume slider, no native progress bar), mobile card view <=768px, banner REMOVED (deploy removes it from live), correction form |
| `templates/all.html` | Full paginated transmission list at /transmissions (mobile list page) |
| `sql/migrate_v4.sql` | visitor_ips table + index; drops legacy visitor_counts |
| `lexicon_badwords.txt` | Seed reject list for /api/correction (profanity/slur roots, PII digit-run patterns, fake text). Spenser extends |
| `deploy.sh` | Attended-rollout deploy: backup → copy staged → .env updates → migration → banner removal → restart dispatch-webui + dispatch-whisper → smoke tests |
| `ROLLBACK.md` | Restore steps from /opt/dispatch/backups/pre-20261231-update/ |
| `STATUS.md` | Build/session status |

## IMPORTANT — live drift

The live tree at /opt/dispatch/ (webui.py, templates/) has DRIFTED from this repo
(live has TRANSCRIPT_NOTE masking, record_visit counter, banner markup, small.en,
detail.html/alerts.html changes not in repo). **Treat live files as source of truth.**
The staged files here were built from the live copies pulled off the server; if the
live tree changed after the last sync, re-diff before deploying.

## Rollout (ATTENDED, Dec 31 23:59 CT)

Spenser + Aria run `deploy.sh` together. It never touches nginx. Rollback =
`ROLLBACK.md` (restore backup dir, restart dispatch-webui).