# STATUS — harrisonfd.live frontend update package (nightly build sessions)

**Sessions:** 2026-12-23 (build), 2026-12-24 (verify + fix), 2026-12-25 (re-audit) ·
**Target rollout:** Dec 31, 23:59 CT — ATTENDED (Spenser + Aria together)

## PACKAGE COMPLETE — 10/10 files built, spec-verified (re-audited 2026-12-25)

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
8. **deploy.sh** ✅ (fixed 2026-12-24) — preflight, sources PG creds from `.env` itself,
   timestamped backup, migration, copy, `.env` update (SHOW_TRANSCRIPTS=true +
   VISITOR_SALT via openssl), banner-gone check, service restarts (sudo, attended),
   smoke tests.
9. **ROLLBACK.md** ✅ — restore from `rollout-<TS>/` or `pre-20261231-update/`.
10. **stage_test.sh** ✅ — staged webui on 127.0.0.1:8090 against live DB, full smoke
    suite, trap-kills instance. Never public-bound.

## 2026-12-25 session

- Full re-audit of all 10 files against the build spec — all compliant, no changes
  needed to code files.
- Fixed README.md inaccuracies (migrate_v4 described as additive-only; removed
  "correction form" claim for index.html; deploy.sh step order; stage_test.sh row).
- Live site verified via public fetch: banner still up, old nav/stats live,
  transcript mask active — untouched, as intended. `/api/visitors` live endpoint
  responding (legacy counter). dispatch-webui active on optiplex5060; disk 39% used.
- Confirmed staged webui.py covers live routes/templates (/, /transmissions,
  /transmission/<id>, /alerts + ack, /health with JSON fallback, /audio proxy,
  /api/stats, /api/latest, /api/visitors) and is compatible with live
  alerts.html (expects `alerts` var — staged route provides it).

## REMAINING — needs optiplex5060 SSH write approval (blocked THREE sessions)

Every `ssh_run` to optiplex5060 returns "user did not approve (no approval dialog
available)" — retried 3x on 2026-12-25, same result. `ssh_read` works fine. Package
is NOT yet copied into `/opt/dispatch/updates-20261231/` and stage test NOT yet run.

- [ ] Copy this directory's files into `/opt/dispatch/updates-20261231/`
      (or Spenser: `git clone` / manual copy from the GitHub mirror)
- [ ] Run `stage_test.sh` on 127.0.0.1:8090 — confirm all PASS, instance killed
- [ ] Re-diff staged vs LIVE `/opt/dispatch/` copies (live drift: TRANSCRIPT_NOTE
      wiring, record_visit, banner, detail.html/alerts.html) — reconcile before rollout
- [ ] Confirm `.env` has the keys webui needs (PG*, CONTACT_EMAIL, SITE_DOMAIN, BMAC_URL)

## Sudo / approval batch for Spenser

1. Approve Aria SSH writes to optiplex5060 (or copy the package manually) — only
   files under `/opt/dispatch/updates-20261231/`; no live files touched.
2. If the staging dir isn't writable by the dispatch service user:
   `sudo chown -R <dispatch-user>:<dispatch-user> /opt/dispatch/updates-20261231`
3. At rollout (attended, deploy.sh prompts): `sudo systemctl restart dispatch-webui`
   and `sudo systemctl restart dispatch-whisper` — deploy.sh calls these with sudo.

## Rollout readiness

Package is **built, self-consistent, spec-verified (3x), and ready** — pending
server-side copy + stage test. deploy.sh + ROLLBACK.md written for the attended
Dec 31 23:59 CT session. No live files touched; no services restarted; no nginx
changes anywhere. dispatch-whisper was NEVER restarted by Aria.