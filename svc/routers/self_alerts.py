"""Self-coach slip alerts for a lifter without a Coach (#741, ADR 127)."""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request

from service import self_alerts
from svc.dependencies import VerifiedAccount, get_db, get_verified_account
from svc.rate_limit import ASSIGNMENT_MUTATE_LIMIT, limiter

router = APIRouter(prefix="/self-alerts", tags=["self-alerts"])
Account = Annotated[VerifiedAccount, Depends(get_verified_account)]
Store = Annotated[Any, Depends(get_db)]


def _record(db: Any, account: VerifiedAccount) -> dict[str, Any]:
    record = db.get_account(account.account_id)
    if record is None:
        raise HTTPException(404, "Account not found.")
    return record


@router.get("")
async def list_open(account: Account, db: Store):
    """The Needs attention cards for Home; empty while a Coach is assigned."""
    record = await asyncio.to_thread(_record, db, account)
    return {"alerts": await asyncio.to_thread(self_alerts.open_alerts, db, record)}


@router.post("/{kind}/dismiss")
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def dismiss(request: Request, kind: str, account: Account, db: Store):
    """Hides one card until that slip gets worse."""
    if kind not in self_alerts.KINDS and kind not in self_alerts.NOTES:
        raise HTTPException(404, "Unknown alert.")
    record = await asyncio.to_thread(_record, db, account)
    if kind in self_alerts.KINDS and not await asyncio.to_thread(self_alerts.enabled, db, record):
        raise HTTPException(404, "Unknown alert.")
    dismissed = await asyncio.to_thread(self_alerts.dismiss, db, record, kind)
    return {"dismissed": dismissed}
