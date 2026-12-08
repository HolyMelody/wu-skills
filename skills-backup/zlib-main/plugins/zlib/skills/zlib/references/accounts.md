# Multiple accounts and quota rotation

The `zlib` CLI stores exactly one session at `~/.config/zlib/session.json`
(`{cookies, domain, mode}`). There is no built-in profile switch, but sessions
can be swapped: each account's `session.json` is saved under
`~/.config/zlib/accounts/<label>.json` and copied back into place when that
account is needed.

Use the helper script `scripts/zlib-accounts.sh` inside this skill folder
(Git Bash or any POSIX shell):

```sh
bash scripts/zlib-accounts.sh list                  # accounts in the pool
bash scripts/zlib-accounts.sh status                # active account + quota
bash scripts/zlib-accounts.sh use <label>           # switch to a saved account
bash scripts/zlib-accounts.sh next                  # switch to a RANDOM other account after jitter
bash scripts/zlib-accounts.sh save <label>          # snapshot the current login
bash scripts/zlib-accounts.sh add <label> <email> <password>   # log in, then snapshot
```

Without the script, the equivalent is `cp` between `session.json` and
`accounts/<label>.json`, then `zlib profile --json` to verify.

## Rotation procedure during a download task

1. Run `zlib profile --json`. If `quota_known` is true and `daily_remaining`
   is 0, the active account is exhausted — do not attempt the download.
2. Switch accounts with `zlib-accounts.sh next` (random pick + 20–90 s jitter).
   Do NOT always rotate in a fixed order — predictable round-robin across
   accounts from one IP is a bot signal. If `next` reports no other accounts,
   every pool account is exhausted or expired.
3. `next`/`use` prints the profile. Proceed only when `daily_remaining` > 0.
   If the profile call fails with an auth/session error, that account's
   cookies expired — mark it, try another account, and ask the user to
   re-login the expired one later.
4. Quota is daily and resets; an exhausted account becomes usable again
   later, so keep it in the pool rather than discarding it.

## Anti-detection rules (risk control)

Z-Library flags coordinated multi-accounting. Follow these strictly:

- **One download at a time.** Never run parallel `zlib download` calls or
  rotate accounts mid-batch to speed things up.
- **Randomize, don't pattern.** Use `next` (random + jitter), not `use` in a
  fixed cycle. Vary which account goes first across sessions.
- **Respect the daily cap.** Never attempt a download when
  `daily_remaining` is 0 — a rejected attempt still counts as a signal.
- **Human pacing.** After switching accounts, the jitter delay in `next`
  stands in for a human pause; do not remove it. For large batches, prefer
  spreading downloads across the day rather than finishing in minutes.
- **One domain for all accounts.** Keep `ZLIB_DOMAIN` fixed; hopping
  domains per account looks like evasion. If the domain fails, run
  `zlib doctor` once and pick one healthy domain, then leave it.
- **Same IP reality.** All accounts share this machine's IP/proxy. That is
  normal for a household, but it means account links are trivially visible
  to Z-Library — keep total volume modest and stop at the first sign of
  trouble.
- **Stop on challenge.** If any response shows captcha, "unusual activity",
  email/SMS verification, or repeated auth failures, STOP rotating and ask
  the user to complete verification manually. Do not retry-loop — retries
  escalate the flag.
- **No credential leaks.** Never print `session.json`, `accounts/*.json`,
  cookies, or passwords into chat or logs.

## Notes

- `add` runs `zlib login`, which can rewrite the saved domain — pass or
  confirm a working domain so all accounts stay on it.
- If every account in the pool is exhausted or expired, tell the user and ask
  for more accounts or a wait until the daily reset.
