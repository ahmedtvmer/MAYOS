"""Backfill past account_daily_activity rows from catalog backups and live ledgers (ADR 130, #1136).

Runs inside the API container beside the live API. Never writes to backups or
ledgers, never lowers or doubles live counts, skips today (UTC) so live
counting owns it, and prints aggregate totals only (no usernames, account ids,
or ledger ids).

Usage:
    python scripts/backfill_account_activity.py --dry-run
    python scripts/backfill_account_activity.py
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from database.backup import (  # noqa: E402
    CATALOG_SNAPSHOT_NAME,
    daily_backups_root,
    list_daily_backups,
)
from database.database_manager import (  # noqa: E402
    DEFAULT_BACKUPS_DIR,
    DEFAULT_CATALOG_PATH,
    DEFAULT_LEDGERS_DIR,
    DatabaseManager,
)
from service.account_activity import ACTIVITY_VISIT, utc_day_of  # noqa: E402

#: Ledger queries for backfillable actions. ``weight_logged`` and ``program_changed``
#: are intentionally omitted because the ledger cannot distinguish Player edits
#: from setup or system writes.
LEDGER_ACTIVITY_QUERIES: tuple[tuple[str, str], ...] = (
    ("chat", "SELECT created_at FROM chat_history WHERE role = 'user' AND created_at IS NOT NULL"),
    ("workout", "SELECT committed_at FROM session_commits WHERE committed_at IS NOT NULL"),
    ("meal_ticked", "SELECT created_at FROM nutrition_adherence WHERE created_at IS NOT NULL"),
    ("food_logged", "SELECT created_at FROM food_log_entries WHERE created_at IS NOT NULL"),
    ("water_logged", "SELECT updated_at FROM water_log WHERE updated_at IS NOT NULL"),
    ("injury_reported", "SELECT reported_at FROM injury_records WHERE reported_at IS NOT NULL"),
    ("setup_finished", "SELECT completed_at FROM onboarding_analytics WHERE completed_at IS NOT NULL"),
    ("meal_plan_opened", "SELECT created_at FROM nutrition_meal_generation_cache WHERE created_at IS NOT NULL"),
)


def parse_utc_day(raw: Any, *, today_utc: str) -> str | None:
    """Parses a stored date/timestamp into a UTC day strictly before ``today_utc``."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    day: str | None = None
    if len(text) == 10 and text[4] == "-" and text[7] == "-":
        try:
            day = date.fromisoformat(text).isoformat()
        except ValueError:
            return None
    else:
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        else:
            dt = dt.astimezone(UTC)
        day = dt.date().isoformat()
    if day >= today_utc:
        return None
    return day


def _connect_readonly(path: Path, *, immutable: bool) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    if immutable:
        uri += "&immutable=1"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.execute("PRAGMA query_only = ON;")
    return conn


def _is_missing_schema_error(exc: sqlite3.OperationalError) -> bool:
    message = str(exc).lower()
    return "no such table" in message or "no such column" in message


def _collect_backup_visits(
    backups_dir: Path,
    live_account_ids: set[str],
    today_utc: str,
) -> tuple[dict[str, set[str]], int, int]:
    """Reads ``accounts.last_seen_at`` from every daily catalog snapshot."""
    visits: dict[str, set[str]] = {}
    skipped_files = 0
    missing_tables = 0
    root = daily_backups_root(backups_dir)
    if not root.is_dir():
        return visits, skipped_files, missing_tables
    for snapshot_dir in list_daily_backups(backups_dir):
        catalog_file = snapshot_dir / CATALOG_SNAPSHOT_NAME
        conn: sqlite3.Connection | None = None
        try:
            conn = _connect_readonly(catalog_file, immutable=True)
            rows = conn.execute(
                "SELECT account_id, last_seen_at FROM accounts WHERE last_seen_at IS NOT NULL"
            ).fetchall()
        except sqlite3.OperationalError as exc:
            if _is_missing_schema_error(exc):
                missing_tables += 1
            else:
                skipped_files += 1
            continue
        except (sqlite3.Error, OSError):
            skipped_files += 1
            continue
        finally:
            if conn is not None:
                conn.close()
        for account_id, last_seen_at in rows:
            aid = str(account_id)
            if aid not in live_account_ids:
                continue
            day = parse_utc_day(last_seen_at, today_utc=today_utc)
            if day is not None:
                visits.setdefault(aid, set()).add(day)
    return visits, skipped_files, missing_tables


def _collect_ledger_actions(
    ledger_path: Path,
    today_utc: str,
) -> tuple[Counter[tuple[str, str]], int, int]:
    """Reads backfillable action counts per UTC day from one live ledger (read-only)."""
    counts: Counter[tuple[str, str]] = Counter()
    skipped_files = 0
    missing_tables = 0
    if not ledger_path.is_file():
        return counts, skipped_files, missing_tables
    conn: sqlite3.Connection | None = None
    try:
        conn = _connect_readonly(ledger_path, immutable=False)
        for activity, sql in LEDGER_ACTIVITY_QUERIES:
            try:
                rows = conn.execute(sql).fetchall()
            except sqlite3.OperationalError as exc:
                if _is_missing_schema_error(exc):
                    missing_tables += 1
                    continue
                skipped_files += 1
                break
            except (sqlite3.Error, OSError):
                skipped_files += 1
                break
            for (raw_ts,) in rows:
                day = parse_utc_day(raw_ts, today_utc=today_utc)
                if day is not None:
                    counts[(day, activity)] += 1
    except (sqlite3.Error, OSError):
        skipped_files += 1
    finally:
        if conn is not None:
            conn.close()
    return counts, skipped_files, missing_tables


def run_backfill(
    db: Any,
    *,
    dry_run: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Backfills ``account_daily_activity`` for all live accounts; returns aggregate totals only."""
    today_utc = utc_day_of(now)
    db.ensure_account_schema()

    with db.catalog_locked() as conn:
        live_rows = conn.execute(
            "SELECT account_id, ledger_id, created_at, last_seen_at"
            " FROM accounts"
            " WHERE status = 'active' AND deleted_at IS NULL"
        ).fetchall()

    live_accounts = [
        (str(row[0]), str(row[1]), row[2], row[3])
        for row in live_rows
    ]
    live_account_ids = {account_id for account_id, _, _, _ in live_accounts}

    backup_visits, skipped_files, missing_tables = _collect_backup_visits(
        Path(db.backups_dir), live_account_ids, today_utc
    )

    days_seen: set[str] = set()
    rows_by_activity: Counter[str] = Counter()
    inserted_rows = 0

    for account_id, ledger_id, created_at, last_seen_at in live_accounts:
        visit_days: set[str] = set(backup_visits.get(account_id, ()))
        for raw_ts in (created_at, last_seen_at):
            day = parse_utc_day(raw_ts, today_utc=today_utc)
            if day is not None:
                visit_days.add(day)

        ledger_path = Path(db.ledgers_dir) / f"{ledger_id}.db"
        action_counts, ledger_skipped, ledger_missing = _collect_ledger_actions(
            ledger_path, today_utc
        )
        skipped_files += ledger_skipped
        missing_tables += ledger_missing

        for day, _activity in action_counts:
            visit_days.add(day)

        account_rows: list[tuple[str, str, str, int]] = []
        for day in sorted(visit_days):
            account_rows.append((account_id, day, ACTIVITY_VISIT, 1))
            days_seen.add(day)
            rows_by_activity[ACTIVITY_VISIT] += 1
        for (day, activity), count in sorted(action_counts.items()):
            account_rows.append((account_id, day, activity, int(count)))
            days_seen.add(day)
            rows_by_activity[activity] += 1

        if not dry_run and account_rows:
            inserted_rows += db.backfill_account_daily_activity(account_rows)

    return {
        "dry_run": dry_run,
        "before_utc_day": today_utc,
        "accounts": len(live_accounts),
        "days": len(days_seen),
        "rows_by_activity": dict(sorted(rows_by_activity.items())),
        "total_candidate_rows": sum(rows_by_activity.values()),
        "inserted_rows": inserted_rows,
        "skipped_files": skipped_files,
        "missing_tables": missing_tables,
    }


def format_summary(summary: dict[str, Any]) -> str:
    """Formats aggregate-only output; never includes account, ledger, or username identifiers."""
    mode = "DRY RUN" if summary["dry_run"] else "BACKFILL"
    lines = [
        f"[{mode}] account_daily_activity (days before {summary['before_utc_day']} UTC)",
        f"  accounts: {summary['accounts']}",
        f"  days: {summary['days']}",
        f"  candidate_rows: {summary['total_candidate_rows']}",
    ]
    if not summary["dry_run"]:
        lines.append(f"  inserted_rows: {summary['inserted_rows']}")
    lines.append(f"  skipped_files: {summary['skipped_files']}")
    lines.append(f"  missing_tables: {summary['missing_tables']}")
    if summary["rows_by_activity"]:
        lines.append("  rows_by_activity:")
        for activity, count in summary["rows_by_activity"].items():
            lines.append(f"    {activity}: {count}")
    else:
        lines.append("  rows_by_activity: none")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Backfill historical account_daily_activity rows from backups and ledgers."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Read backups and ledgers and print totals without writing to the catalog.",
    )
    parser.add_argument("--catalog", default=os.getenv("CATALOG_PATH", str(DEFAULT_CATALOG_PATH)))
    parser.add_argument("--users-dir", dest="ledgers_dir", default=os.getenv("USERS_DIR", str(DEFAULT_LEDGERS_DIR)))
    parser.add_argument("--backups-dir", default=os.getenv("BACKUPS_DIR", str(DEFAULT_BACKUPS_DIR)))
    args = parser.parse_args(argv)

    db = DatabaseManager(
        catalog_path=args.catalog,
        ledgers_dir=args.ledgers_dir,
        backups_dir=args.backups_dir,
    )
    try:
        summary = run_backfill(db, dry_run=args.dry_run)
    finally:
        db.catalog_conn.close()

    print(format_summary(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
