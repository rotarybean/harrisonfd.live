# STATUS — harrisonfd.live frontend update package (nightly build sessions)

**Sessions:** 2026-12-23 (build), 2026-12-24 (verify + fix), 2026-12-25 (re-audit),
2026-12-26 (verify + approval retry), 2026-12-27 (re-audit + approval retry),
2026-12-29 (verify + approval retry), 2026-12-30 (verify + approval retry) ·
**Target rollout:** Dec 31, 23:59 CT — ATTENDED (Spenser + Aria together)

## PACKAGE COMPLETE — 10/10 files built, spec-verified (re-audited 2026-12-27, unchanged since)

All files in this GitHub directory (`update-package-20261231/`):

1. **webui.py** ✅ — daily-dedup visitor counter (`sha256(VISITOR_SALT + CDT date + X-Real-IP)`
   → `visitor_ips` table, PK (date, ip_hash); no cookies, no raw IPs, no IP logging.
   POST `/api/correction`: validates non-empty / ≤300 chars / control chars / badwords
   (`lexicon_badwords.txt`, case-insensitive substring) / PII digit-runs (SSN, phone,
   long runs, email, URL); rate-limited 5/day per ip-hash (`correction_log`); approved
   text appends to `dispatch_lexicon.txt` (deduped) + updates transcript; generic
   "Correction rejected." message only. `/alerts` + `/health` routes fully reachable
   (UI-hide only, no nginx changes). `SHOW_TRANSCRIPTS` env flag gates the kept
   TRANSCRIPT_NOTE/_mask code; rollout default true. `/transmissions` route added.
2. **whisper_daemon.py** ✅ — lexicon hot-reload thread (30s mtime/size poll, rebuilds
   LEXICON_PROMPT). All prior behavior preserved: garbage filter, subtitle-hallucination
   filter, confidence gate, cleanup_false_positives, rescan loop.
3. **templates/base.html** ✅ — Alerts link / flashing badge / Status link removed from
   nav; stats bar keeps Today + All Time; collapsible hamburger nav ≤768px;
   `.table-wrap` overflow wrapper; tablet tuning 769–1024px. Banner untouched.
4. **templates/index.html** ✅ — native `<audio controls>` removed; custom play/pause +
   always-visible volume slider; track meta + WAITING/PLAYING pill; auto-advance queue;
   ≤768px: table hidden, latest-transmission card below streamer. No banner markup in
   staged file (deploy copy removes the live banner).
5. **templates/all.html** ✅ — full paginated list (50/page, same filters) at
   `/transmissions`, linked from nav — the mobile list page.
6. **lexicon_badwords.txt** ✅ — modest seed (profanity/slur roots, spam patterns);
   PII enforced in code. Spenser extends.
7. **sql/migrate_v4.sql** ✅ — `visitor_ips` + `correction_log`, ADDITIVE ONLY
   (no drops; legacy tables kept for history).
8. **deploy.sh** ✅ — preflight, sources PG creds from `.env` itself, timestamped
   backup, migration, copy, `.env` update (SHOW_TRANSCRIPTS=true + VISITOR_SALT via
   openssl), banner-gone check, service restarts (sudo, attended), smoke tests.
9. **ROLLBACK.md** ✅ — restore from `rollout-<TS>/` or `pre-20261231-update/`.
10. **stage_test.sh** ✅ — staged webui on 127.0.0.1:8090 against live DB, full smoke
    suite, trap-kills instance. Never public-bound.

## 2026-12-30 session (rollout is TOMORROW, 23:59 CT)

- Live site verified via public fetch: banner up, old nav (Transmissions/Alerts/Status),
  old stats bar (Today/Elevated/High/Alerts/All Time), transcript mask active,
  transmissions flowing (newest 12/30 03:25 CT). dispatch-webui and dispatch-whisper
  both active (ssh_read). Live UNCHANGED — as intended.
- No package file changes needed (last full audit 12/27).
- **BLOCKER persists (7th session):** every `ssh_run` to optiplex5060 fails with
  "user did not approve (no approval dialog available)". `ssh_read` works fine.
  Package still NOT copied into `/opt/dispatch/updates-20261231/`; stage test NOT run.
  Email sent to Spenser with the approval batch + urgency note (below).

## REMAINING — needs optiplex5060 SSH write approval (blocked SEVEN sessions)

- [ ] Copy this directory's files into `/opt/dispatch/updates-20261231/`
      (or Spenser: `git clone` / manual copy from the GitHub mirror)
- [ ] Run `stage_test.sh` on 127.0.0.1:8090 — confirm all PASS, instance killed
- [ ] Re-diff staged vs LIVE `/opt/dispatch/` copies (live drift: TRANSCRIPT_NOTE
      wiring, record_visit, banner, detail.html/alerts.html) — reconcile before rollout
- [ ] Confirm `.env` has the keys webui needs (PG*, CONTACT_EMAIL, SITE_DOMAIN, BMAC_URL)

## Sudo / approval batch for Spenser

1. Approve Aria SSH writes to optiplex5060 (or copy the package manually):
   ```
   git clone https://github.com/rotarybean/harrisonfd.live /tmp/hfd-sync
   cp -a /tmp/hfd-sync/update-package-20261231/. /opt/dispatch/updates-20261231/
   ```
   Only files under `/opt/dispatch/updates-20261231/`; no live files touched.
2. If the staging dir isn't writable by the dispatch service user:
   `sudo chown -R <dispatch-user>:<dispatch-user> /opt/dispatch/updates-20261231`
3. At rollout (attended, deploy.sh prompts): `sudo systemctl restart dispatch-webui`
   and `sudo systemctl restart dispatch-whisper` — deploy.sh calls these with sudo.

## Rollout readiness

Package is **built, self-consistent, spec-verified (7 sessions), and ready** — pending
server-side copy + stage test. deploy.sh + ROLLBACK.md written for the attended
Dec 31 23:59 CT session. No live files touched; no services restarted; no nginx
changes anywhere. dispatch-whisper was NEVER restarted by Aria.