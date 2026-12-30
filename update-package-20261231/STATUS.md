# STATUS — harrisonfd.live frontend update package (nightly build sessions)

**Sessions:** 2026-12-23 (build), 2026-12-24 (verify + fix), 2026-12-25 (re-audit),
2026-12-26 (verify + approval retry), 2026-12-27 (re-audit + approval retry),
2026-12-29 (verify + approval retry), **2026-12-30 (SSH approved — package
deployed to staging dir, stage test RUN, all PASS)** ·
**Target rollout:** Dec 31, 23:59 CT — ATTENDED (Spenser + Aria together)

## PACKAGE COMPLETE — staged on optiplex5060, stage-tested, READY FOR ROLLOUT

All 10 files now live in `/opt/dispatch/updates-20261231/` (owned by rotarybean)
AND mirrored in this GitHub directory. Package contents:

1. **webui.py** ✅ — daily-dedup visitor counter (`sha256(VISITOR_SALT + CDT date + X-Real-IP)`
   → `visitor_ips`, PK (date, ip_hash); no cookies, no raw IPs, no IP logging.
   POST `/api/correction` with full validation (empty/≤300/control-chars/badwords/
   PII digit-runs), 5/day per-ip-hash rate limit, lexicon append, generic reject msg.
   `/alerts` + `/health` fully reachable (UI-hide only). `SHOW_TRANSCRIPTS` flag
   gates the kept TRANSCRIPT_NOTE/_mask code; rollout default true. `/transmissions` route.
   **2026-12-30 fix:** `get_db()` reads PG* from `os.environ` (the dispatch-webui unit
   passes them via `Environment=`; there is no config.py) with app.config fallback —
   first stage test failed with `KeyError: PGDATABASE` without this; fixed and re-tested.
2. **whisper_daemon.py** ✅ — lexicon hot-reload thread (30s mtime/size poll).
   Garbage filter, subtitle-hallucination filter, confidence gate,
   cleanup_false_positives all preserved.
3. **templates/base.html** ✅ — nav/stats trimmed (Today + All Time kept),
   collapsible hamburger ≤768px, table-wrap overflow. Banner untouched.
4. **templates/index.html** ✅ — custom streamer (play/pause + volume slider, no
   native controls), WAITING/PLAYING pill, auto-advance, mobile card layout.
   No banner markup (deploy copy removes the live banner).
5. **templates/all.html** ✅ — `/transmissions` full paginated list (50/page).
6. **lexicon_badwords.txt** ✅ — modest seed; PII enforced in code. Spenser extends.
7. **sql/migrate_v4.sql** ✅ — `visitor_ips` + `correction_log`, additive only.
8. **deploy.sh** ✅ — backup → migration → copy → `.env` (SHOW_TRANSCRIPTS=true +
   VISITOR_SALT) → banner check → attended sudo restarts → smoke tests.
9. **ROLLBACK.md** ✅ — restore from `rollout-<TS>/` or `pre-20261231-update/`.
10. **stage_test.sh** ✅ — loopback-only test instance, trap-killed.

## 2026-12-30 session — BLOCKER CLEARED

- Spenser present, SSH write approval worked. Cloned repo → copied package into
  `/opt/dispatch/updates-20261231/`, chowned rotarybean. Stale Dec-22/23 partial
  copies overwritten.
- Diff vs live confirmed: webui.py/daemon/templates differ as intended (new
  versions); route sets identical; daemon adds only `lexicon_watcher`; the only
  index.html delta is the banner (live has it, staged doesn't — by design).
- **Stage test found and fixed a real bug:** staged `get_db()` required
  `app.config["PGDATABASE"]` but there's no config.py on the server — creds come
  from the unit's `Environment=`. Fixed to read `os.environ` first. Synced fix to
  GitHub (commits fc64bc0, c9c41ed) and re-copied so GitHub ↔ staging are
  byte-identical (md5 verified).
- **stage_test.sh: 12/12 PASS** (twice — pre- and post-fix-copy). `/` 200, custom
  streamer markup, no native audio controls, nav link present/Alerts removed,
  `/transmissions` 200, `/health` responds, 4× bad-payload corrections rejected 400,
  `/api/visitors` responds. Test instance killed by trap; port 8090 free; live
  :8080 and both services untouched throughout.
- Expected note: `visitor_ips does not exist` warnings during stage test are
  normal — migrate_v4.sql applies at rollout via deploy.sh; code degrades
  gracefully until then.

## REMAINING — attended rollout only (Dec 31, 23:59 CT)

- [ ] Run `bash /opt/dispatch/updates-20261231/deploy.sh` (Spenser + Aria together;
      it prompts for sudo twice: restart dispatch-webui, restart dispatch-whisper)
- [ ] Verify https://harrisonfd.live manually: banner gone, new nav, transcripts
      visible, mobile layout, /transmissions, corrections endpoint live
- [ ] Optional post-rollout: extend lexicon_badwords.txt; feed Spenser's corrections

## Sudo needed at rollout

- `sudo systemctl restart dispatch-webui` and `sudo systemctl restart dispatch-whisper`
  (deploy.sh calls these; Spenser enters password when prompted)
- Nothing else needs sudo. No nginx changes anywhere.

## Rollout readiness

**READY.** Package staged, spec-verified across 7 sessions, stage-tested on the
server against the live DB with all checks passing, GitHub mirror byte-identical.
Live site untouched; dispatch-whisper never restarted by Aria. Deploy at the
attended Dec 31 23:59 CT session per deploy.sh + ROLLBACK.md.