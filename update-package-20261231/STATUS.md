# STATUS — harrisonfd.live frontend update package (nightly build sessions)

**Sessions:** 2026-12-23 (build), 2026-12-24 (verify + fix), 2026-12-25 (re-audit),
2026-12-26 (verify + approval retry), 2026-12-27 (re-audit + approval retry),
2026-12-29 (verify + approval retry), 2026-12-30 (SSH approved — package staged,
stage test 12/12 PASS), **2026-12-31 (final pre-rollout verification — ALL CLEAR)** ·
**Target rollout:** Dec 31, 23:59 CT — ATTENDED (Spenser + Aria together)

## PACKAGE COMPLETE — FINAL VERIFICATION PASSED, ROLLOUT-READY

All 10 files in `/opt/dispatch/updates-20261231/` (owned by rotarybean) AND mirrored
in this GitHub directory, byte-identical. Package contents:

1. **webui.py** ✅ — daily-dedup visitor counter (`sha256(VISITOR_SALT + CDT date +
   X-Real-IP)` → `visitor_ips`, PK (date, ip_hash); no cookies, no raw IPs, no IP
   logging). POST `/api/correction` with full validation (empty/≤300/control-chars/
   badwords/PII digit-runs/emails/URLs), 5/day per-ip-hash rate limit, lexicon append,
   generic reject message. `/alerts` + `/health` fully reachable (UI-hide only).
   `SHOW_TRANSCRIPTS` flag gates the kept TRANSCRIPT_NOTE/_mask code; rollout default
   true. `/transmissions` route. `get_db()` reads PG* from `os.environ` with
   app.config fallback (fixed after 2026-12-30 stage test).
2. **whisper_daemon.py** ✅ — lexicon hot-reload thread (30s mtime/size poll).
   Garbage filter, subtitle-hallucination filter, confidence gate,
   cleanup_false_positives all preserved.
3. **templates/base.html** ✅ — nav/stats trimmed (Today + All Time kept), collapsible
   hamburger ≤768px, table-wrap overflow. Banner untouched (staged templates carry no
   banner; deploy copy removes the live one).
4. **templates/index.html** ✅ — custom streamer (play/pause + volume slider, no
   native controls), WAITING/PLAYING pill, auto-advance, mobile card layout.
5. **templates/all.html** ✅ — `/transmissions` full paginated list (50/page).
6. **lexicon_badwords.txt** ✅ — modest seed; PII enforced in code. Spenser extends.
7. **sql/migrate_v4.sql** ✅ — `visitor_ips` + `correction_log`, additive only.
8. **deploy.sh** ✅ — backup → migration → copy → `.env` (SHOW_TRANSCRIPTS=true +
   VISITOR_SALT) → banner check → attended sudo restarts → smoke tests.
9. **ROLLBACK.md** ✅ — restore from `rollout-<TS>/` or `pre-20261231-update/`.
10. **stage_test.sh** ✅ — loopback-only (127.0.0.1:8090) test instance, trap-killed.

## 2026-12-31 session — final pre-rollout verification (rollout day)

- Full re-read of all 10 package files against the build spec: **no changes needed**,
  all spec-compliant.
- Live site verified pre-rollout state via public fetch: banner up, old nav
  (Transmissions/Alerts/Status), old stats bar, transcript mask active, transmissions
  flowing (latest 12/31 03:52 CT). Live untouched by this session.
- optiplex5060 health checked: dispatch-webui + dispatch-whisper both active since
  2026-12-23; load ~0.00; box up 16 days.
- No sudo commands needed tonight — the only sudo calls are the two service restarts
  inside deploy.sh at the attended rollout (Spenser enters the password when prompted).
- Status email sent to Spenser with the rollout runbook.

## REMAINING — attended rollout only (Dec 31, 23:59 CT)

- [ ] Run `bash /opt/dispatch/updates-20261231/deploy.sh` (Spenser + Aria together;
      prompts sudo twice: restart dispatch-webui, restart dispatch-whisper)
- [ ] Verify https://harrisonfd.live manually: banner gone, new nav (Live + All
      Transmissions), transcripts visible, mobile layout, /transmissions page,
      /api/correction live, /health still JSON
- [ ] Optional post-rollout: extend lexicon_badwords.txt; feed Spenser's corrections
      via the new correction endpoint (whisper daemon hot-reloads the lexicon, no
      restart needed)

## Sudo needed at rollout

- `sudo systemctl restart dispatch-webui` and `sudo systemctl restart dispatch-whisper`
  (deploy.sh calls these; Spenser enters password when prompted)
- Nothing else needs sudo. No nginx changes anywhere.

## Rollout readiness

**READY — FINAL.** Package staged on optiplex5060, spec-verified across 8 sessions,
stage-tested on the server against the live DB (12/12 PASS, run twice), GitHub mirror
byte-identical, live site healthy and untouched. Deploy at the attended Dec 31
23:59 CT session per deploy.sh + ROLLBACK.md. Rollback paths verified documented:
timestamped `rollout-<TS>/` backup created by deploy.sh, plus the pre-rollout
`pre-20261231-update/` backup.