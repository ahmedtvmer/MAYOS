"""Coach capability redemption and coach-authored profile endpoints.

Issuance is intentionally absent here: during the closed trial only the owner
runs ``scripts/issue_coach_invite.py`` to mint an account-bound code. Redemption
is the sole path that sets ``is_coach``, and it requires a live invite bound to
the caller's immutable account id. The client body can never set the capability.
"""

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from service import assignments as assignment_service
from service import analytics as analytics_service
from service import auth as auth_service
from service import coach as coach_service
from service import coach_ai as coach_ai_service
from service import coach_roster_ai as coach_roster_ai_service
from service import coach_settings as coach_settings_service
from service import roster_snapshot as roster_snapshot_service
from service.messages import MessageMetadata
from service import plans as plans_service
from svc.dependencies import VerifiedPlayer, get_current_coach, get_current_player, get_db
from svc.errors import message_http_exception
from svc.rate_limit import ASSIGNMENT_MUTATE_LIMIT, COACH_INVITE_LIMIT, limiter
from svc.schemas import (
    AccountCapabilitiesOut,
    AccountOut,
    AccountPlansOut,
    CoachCapabilityDisableOut,
    CoachInviteRedeemIn,
    CoachProfileOut,
    CoachProfileUpdate,
    CoachSettingsOut,
    CoachSettingsUpdate,
    CoachRosterSnapshotResponseOut,
)

router = APIRouter(prefix="/coach", tags=["coach"])


@router.post("/invite/redeem", response_model=AccountOut)
@limiter.limit(COACH_INVITE_LIMIT)
async def redeem_coach_invite(
    request: Request,
    body: CoachInviteRedeemIn,
    player: Annotated[VerifiedPlayer, Depends(get_current_player)],
    db: Annotated[Any, Depends(get_db)],
):
    """Authenticated single-use redemption of an owner-issued coach invite."""
    client = analytics_service.client_context(request)

    def _run():
        result = coach_service.redeem_coach_invite(db, player.account_id, body.token, client=client)
        if not result["ok"]:
            raise message_http_exception(
                status.HTTP_400_BAD_REQUEST,
                result["error"],
                MessageMetadata("coach_invite.invalid_code.v1"),
            )
        # Same sign-in-method fields /auth/me reports (#114), read for real
        # rather than defaulted, so the two AccountOut producers agree.
        account = db.get_account(result["account_id"])
        result["plans"] = plans_service.effective_plans_for_account(db, account)
        result["has_password"] = auth_service.account_has_password(db, account)
        result["linked_sign_ins"] = db.list_linked_sign_in_providers(result["account_id"])
        result["display_language"] = account["display_language"]
        result["tour_seen_version"] = account["tour_seen_version"]
        result["tour_created_version"] = account["tour_created_version"]
        result["guides_seen"] = account["guides_seen"]
        result["whats_new_seen_release"] = account["whats_new_seen_release"]
        result["recovery_email_verified"] = db.is_recovery_email_verified(result["account_id"])
        result["google_email"] = db.get_linked_sign_in_email(result["account_id"])
        result["product_emails_opted_in"] = db.get_product_email_consent(result["account_id"])[0]
        return result

    result = await asyncio.to_thread(_run)
    return AccountOut(
        account_id=result["account_id"],
        trainee_id=result["username"],
        capabilities=AccountCapabilitiesOut(**result["capabilities"]),
        plans=AccountPlansOut(**result["plans"]),
        has_password=result["has_password"],
        linked_sign_ins=result["linked_sign_ins"],
        display_language=result["display_language"],
        tour_seen_version=result["tour_seen_version"],
        tour_created_version=result["tour_created_version"],
        guides_seen=result["guides_seen"],
        whats_new_seen_release=result["whats_new_seen_release"],
        recovery_email_verified=result["recovery_email_verified"],
        google_email=result["google_email"],
        product_emails_opted_in=result["product_emails_opted_in"],
        coach_ai_enabled=coach_ai_service.coach_ai_enabled(),
        coach_roster_ai_enabled=coach_roster_ai_service.coach_roster_ai_enabled(),
    )


@router.get("/profile", response_model=CoachProfileOut)
async def read_coach_profile(
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Reads the caller's coach profile; coach capability is required."""

    def _run():
        profile = coach_service.get_coach_profile(db, coach.account_id)
        if profile is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No coach profile yet.")
        return profile

    return CoachProfileOut(**await asyncio.to_thread(_run))


@router.put("/profile", response_model=CoachProfileOut)
async def update_coach_profile(
    body: CoachProfileUpdate,
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Updates display name, bio, specialization, and capacity; coach capability required."""

    def _run():
        result = coach_service.update_coach_profile(db, coach.account_id, body.model_dump())
        if not result["ok"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
        return result["profile"]

    return CoachProfileOut(**await asyncio.to_thread(_run))


@router.get("/settings", response_model=CoachSettingsOut)
async def read_coach_settings(
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Reads Coach mode settings; only the authenticated Coach can access them."""
    settings = await asyncio.to_thread(
        coach_settings_service.get_settings, db, coach.account_id
    )
    if settings is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coach settings not found.")
    return CoachSettingsOut(**settings)


@router.put("/settings", response_model=CoachSettingsOut)
async def update_coach_settings(
    body: CoachSettingsUpdate,
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Updates the bounded calendar-week Stall threshold."""
    settings = await asyncio.to_thread(
        coach_settings_service.update_settings,
        db,
        coach.account_id,
        body.stall_threshold_weeks,
    )
    if settings is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Coach settings not found.")
    return CoachSettingsOut(**settings)


@router.get("/roster/snapshot", response_model=CoachRosterSnapshotResponseOut)
async def read_roster_snapshot(
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Returns deterministic roster signals and a separate client-only identity map."""
    response = await asyncio.to_thread(
        roster_snapshot_service.roster_signal_snapshot, db, coach.account_id
    )
    return CoachRosterSnapshotResponseOut(**response)


@router.post("/capability/disable", response_model=CoachCapabilityDisableOut)
@limiter.limit(ASSIGNMENT_MUTATE_LIMIT)
async def disable_coach_capability(
    request: Request,
    coach: Annotated[VerifiedPlayer, Depends(get_current_coach)],
    db: Annotated[Any, Depends(get_db)],
):
    """Ends every assignment and clears the coach capability, preserving the player ledger."""
    client = analytics_service.client_context(request)

    def _run():
        result = assignment_service.disable_coach_capability(db, coach.account_id, client=client)
        if not result["ok"]:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
        return result

    result = await asyncio.to_thread(_run)
    return CoachCapabilityDisableOut(coach=False, ended_assignments=result["ended_assignments"])
