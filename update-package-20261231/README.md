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
| `templates/index.html` | Custom streamer (play/pause + volume slider, no native progress bar), mobile card view <=768px, banner REMOVED (deploy removes it from live) |
| `templates/all.html` | Full paginated transmission list at /transmissions (mobile list page) |
| `sql/migrate_v4.sql` | Additive-only: `visitor_ips` + `correction_log` tables and indexes. Legacy tables untouched |
| `lexicon_badwords.txt` | Seed reject list for /api/correction (profanity/slur roots, spam patterns). PII digit-runs (SSN/phone/email/URL) are enforced in webui.py code. Spenser extends |
| `deploy.sh` | Attended-rollout deploy: preflight → timestamped backup → DB migration → copy staged files → .env updates (SHOW_TRANSCRIPTS + VISITOR_SALT) → banner-removed check → restart dispatch-webui + dispatch-whisper (sudo) → smoke tests |
| `ROLLBACK.md` | Restore steps from `rollout-<TS>/` or `/opt/dispatch/backups/pre-20261231-update/` |
| `stage_test.sh` | Runs staged webui on 127.0.0.1:8090 against live DB, full smoke suite, kills instance on exit |
| `STATUS.md` | Build/session status |

## IMPORTANT — live drift

The live tree at /opt/dispatch/ (webui.py, templates/) has DRIFTED from this repo
(live has TRANSCRIPT_NOTE masking, record_visit counter, banner markup, small.en,
detail.html/alerts.html changes not in repo). **Treat live files as source of truth.**
The staged files here were built from the live copies pulled off the server; if the
live tree changed after the last sync, re-diff before deploying.

## Rollout (ATTENDED, Dec 31 23:59 CT)

Spenser + Aria run `deploy.sh` together. It never touches nginx. Rollback =
`ROLLBACK.md` (restore backup dir, restart dispatch-webui + dispatch-whisper).