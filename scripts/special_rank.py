"""Give one player a special rank in place of their XP rank, or take it back.

The special rank replaces the XP rank in the app (no progress bar, no ladder,
no rank-up pushes). XP keeps counting, so ``clear`` returns the player to the
XP rank they earned with nothing lost.

Usage:
    python scripts/special_rank.py show <username>
    python scripts/special_rank.py set <username> --en "Larper" --ar "لاربر"
    python scripts/special_rank.py clear <username>
"""

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.append(str(BASE_DIR))

from database import special_ranks  # noqa: E402
from database.database_manager import (  # noqa: E402
    DEFAULT_BACKUPS_DIR,
    DEFAULT_CATALOG_PATH,
    DEFAULT_LEDGERS_DIR,
    DatabaseManager,
)


def run(db, action: str, username: str, name_en: str | None = None, name_ar: str | None = None) -> str:
    account = db.get_active_account_by_username(username)
    if account is None:
        raise LookupError(f"No active account named {username!r}.")
    account_id = account["account_id"]
    current = special_ranks.get(db, account_id)
    if action == "show":
        return f"{username}: {current['name_en']} / {current['name_ar']}" if current else f"{username}: normal XP rank"
    if action == "clear":
        removed = special_ranks.clear(db, account_id)
        return f"{username}: back to the normal XP rank" if removed else f"{username}: had no special rank"
    if not name_en or not name_ar:
        raise ValueError("set needs --en and --ar.")
    special_ranks.set_rank(db, account_id, name_en, name_ar, datetime.now(UTC).isoformat())
    before = f" (was {current['name_en']} / {current['name_ar']})" if current else ""
    return f"{username}: special rank {name_en} / {name_ar}{before}. Undo: special_rank.py clear {username}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set, show or clear one player's special rank.")
    parser.add_argument("action", choices=("show", "set", "clear"))
    parser.add_argument("username")
    parser.add_argument("--en", dest="name_en")
    parser.add_argument("--ar", dest="name_ar")
    parser.add_argument("--catalog", default=os.getenv("CATALOG_PATH", str(DEFAULT_CATALOG_PATH)))
    parser.add_argument("--users-dir", dest="ledgers_dir", default=os.getenv("USERS_DIR", str(DEFAULT_LEDGERS_DIR)))
    parser.add_argument("--backups-dir", default=os.getenv("BACKUPS_DIR", str(DEFAULT_BACKUPS_DIR)))
    args = parser.parse_args(argv)
    db = DatabaseManager(catalog_path=args.catalog, ledgers_dir=args.ledgers_dir, backups_dir=args.backups_dir)
    try:
        print(run(db, args.action, args.username, args.name_en, args.name_ar))
    except (LookupError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    finally:
        close = getattr(db, "close", None)
        if callable(close):
            close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
