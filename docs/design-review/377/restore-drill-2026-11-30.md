# #377 / #592: restore drill on the production server (2026-11-30)

Read-only drill (`scripts/restore_drill.py`, runbook: DEPLOYMENT.md "Read-only
restore drill (#586)") on the Contabo production server, from the production
backups. Each run restored into a scratch directory inside a container; the live
`/data` was never a target, and each scratch copy was removed afterwards.

| Source | Started (UTC) | Databases restored | `integrity_check` | Restore time | Wall time |
|---|---|---|---|---|---|
| Daily snapshot `20261130` (`/data/backups`) | 15:41:51 | catalog + 38 ledgers (no `deletions.db`, by design: ADR 039/044) | all ok | 2.6 s | 6.7 s |
| R2 Litestream replicas (production prefix) | 15:42:56 | 42: catalog (13.0 MB), `deletions.db`, 40 ledgers (38.7 MB) | all ok | 182.8 s | 188.9 s |

Notes:

- The daily drill ran in `mayos-api-1` (`docker exec`). The API image has no
  `litestream` binary, so the R2 drill ran in a throwaway container from the
  same image with the binary from `mayos-litestream-1` mounted read-only, and
  without the `/data` volume.
- `docker run --env-file /opt/mayos/.env` keeps the quotes around values that
  Compose strips, so botocore rejected the quoted `R2_ENDPOINT`. Pass the R2
  settings without quotes.
- R2 holds 2 more ledgers than the day's snapshot. A full restore removes
  deleted accounts with `scripts/reapply_deletions.py` before the API starts
  (DEPLOYMENT.md, "Litestream disaster restore").
- Off-site daily backups: the API log shows `Off-site R2 backup for 20261130
  complete` every hour, and local snapshots exist for 2026-11-26 to 2026-11-30.
