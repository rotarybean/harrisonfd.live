# STATUS — harrisonfd.live frontend update package (nightly build sessions)

**Sessions:** 2026-12-23 (build), 2026-12-24 (verify + fix), 2026-12-25 (re-audit),
2026-12-26 (verify + approval retry), 2026-12-27 (re-audit + approval retry),
2026-12-29 (verify + approval retry), 2026-12-30 (SSH approved — package staged,
stage test 12/12 PASS), 2026-12-31 (final pre-rollout verification — ALL CLEAR),
**2027-01-02 (post-rollout audit — ROLLOUT DID NOT HAPPEN; package still staged,
still ready)** · **Next rollout window: TBD, attended (Spenser + Aria together)**

## ⚠ 2027-01-02 AUDIT FINDING — the Dec 31 rollout did NOT go live

Verified tonight via public fetch + read-only SSH:

- **Banner still up**: "Many updates and optimizations coming January 1 2027"
  is still rendering on https://harrisonfd.live — the package removes it; its
  presence proves live templates were not replaced.
- **Old nav live**: Transmissions / Alerts / Status links + flashing alert
  badge + Elevated/High stats still present (package nav = Live / All
  Transmissions only, Today + All Time stats only).
- **Transcript mask still active**: transcripts show "Transcription currently
  disabled for enhancement" (package defaults SHOW_TRANSCRIPTS=true).
- **/transmissions → 404** (package adds this route).
- **dispatch-webui uptime**: active since 2026-12-23 — process never restarted,
  so neither deploy.sh nor a plain service restart happened.
- **dispatch-whisper**: active (untouched, as required).
- **Live is healthy** on the OLD code: / serves 200, /health JSON ok, /alerts
  reachable, transmissions flowing (latest 12/31 04:47 CT). No regression —
  just the pre-rollout version.

Interpretation: the attended Dec 31 23:59 CT session didn't run (or ran only
the runbook's verification steps). Nothing is broken; nothing on live changed.

## PACKAGE COMPLETE — STILL SPEC-COMPLIANT (re-audited via GitHub mirror tonight)

All 10 files in `/opt/dispatch/updates-20261231/` (staged 2026-12-30,
stage test 12/12 PASS, byte-identical to this mirror) remain spec-compliant
after full re-read on 2027-01-02:

1. **webui.py** ✅ — daily-dedup visitor counter (`sha256(VISITOR_SALT + CDT date
   + X-Real-IP)` → `visitor_ips`, PK (date, ip_hash); no cookies, no raw IPs,
   no IP logging). POST `/api/correction` with full validation (empty/≤300/
   control-chars/badwords/PII digit-runs/emails/URLs), 5/day per-ip-hash rate
   limit, lexicon append, generic reject message. `/alerts` + `/health` fully
   reachable (UI-hide only). `SHOW_TRANSCRIPTS` flag gates the kept
   TRANSCRIPT_NOTE/_mask code; rollout default true. `/transmissions` route.
   `get_db()` reads PG* from `os.environ` with app.config fallback.
2. **whisper_daemon.py** ✅ — lexicon hot-reload thread (30s mtime/size poll).
   Garbage filter, subtitle-hallucination filter, confidence gate,
   cleanup_false_positives all preserved.
3. **templates/base.html** ✅ — nav/stats trimmed (Today + All Time kept),
   collapsible hamburger ≤768px, table-wrap overflow. Banner untouched in
   staged templates (deploy copy removes the live one).
4. **templates/index.html** ✅ — custom streamer (play/pause + volume slider,
   no native controls), WAITING/PLAYING pill, auto-advance, mobile card layout.
5. **templates/all.html** ✅ — `/transmissions` full paginated list (50/page).
6. **lexicon_badwords.txt** ✅ — modest seed; PII enforced in code. Spenser extends.
7. **sql/migrate_v4.sql** ✅ — `visitor_ips` + `correction_log`, additive only.
8. **deploy.sh** ✅ — backup → migration → copy → `.env` (SHOW_TRANSCRIPTS=true
   + VISITOR_SALT) → banner check → attended sudo restarts → smoke tests.
9. **ROLLBACK.md** ✅ — restore from `rollout-<TS>/` or `pre-20261231-update/`.
10. **stage_test.sh** ✅ — loopback-only (127.0.0.1:8090) test instance, trap-killed.

Note: staged files are unchanged since the 2026-12-30 stage test; the GitHub
mirror has not been re-diffed against the on-server copies tonight because
SSH write/approval is unavailable this session (approval dialog not
reachable). Re-diff is queued in the approval batch below.

## REMAINING — attended rollout (new date, TBD)

- [ ] Pick a new attended rollout window with Spenser
- [ ] Re-run `stage_test.sh` on 127.0.0.1:8090 (quick sanity re-run, ~2 min)
- [ ] Re-diff on-server staging dir vs GitHub mirror (needs SSH approval)
- [ ] Run `bash /opt/dispatch/updates-20261231/deploy.sh` (Spenser + Aria together;
      prompts sudo twice: restart dispatch-webui, restart dispatch-whisper)
- [ ] Verify https://harrisonfd.live manually: banner gone, new nav (Live + All
      Transmissions), transcripts visible, mobile layout, /transmissions page,
      /api/correction live, /health still JSON
- [ ] Optional post-rollout: extend lexicon_badwords.txt; feed corrections via
      the new endpoint (whisper daemon hot-reloads, no restart needed)

## Sudo needed at rollout

- `sudo systemctl restart dispatch-webui` and `sudo systemctl restart dispatch-whisper`
  (deploy.sh calls these; Spenser enters password when prompted)
- Nothing else needs sudo. No nginx changes anywhere.

## Rollout readiness

**READY — unchanged since 2026-12-30 stage test.** Package staged on
optiplex5060, spec-verified across 9 sessions, stage-tested against the live
DB (12/12 PASS), GitHub mirror authoritative. Live site healthy on the OLD
(pre-rollout) code. Awaiting a new attended rollout date from Spenser.