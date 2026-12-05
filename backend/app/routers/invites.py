"""One-time invites: staff create a link and share it; whoever opens it joins the queue once.

Creating a link needs an administrator session. Previewing and redeeming are public: a
signed-in client joins as their account, anyone else joins as a guest by name.
"""

from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.exceptions import RequestValidationError
from sqlalchemy.orm import Session

from app.database import get_db
from app.invites import INVITE_LIFETIME, find_usable, hash_token, new_token
from app.models import JoinInvite, QueueEntry
from app.queueing import queue_state
from app.routers.queues import _waiting_out, join_service, join_wait
from app.routers.services import find_service
from app.schemas import InviteCreatedOut, InvitePreviewOut, RedeemInviteRequest, WaitingEntryOut
from app.security import current_user, require_admin
from app.store import Store, UserRecord, get_store, utc_now
from app.wait_estimates import load_model

router = APIRouter(tags=["invites"])


@router.post("/queues/{service_id}/invites", response_model=InviteCreatedOut, status_code=status.HTTP_201_CREATED)
def create_invite(service_id: str, admin: UserRecord = Depends(require_admin), db: Session = Depends(get_db)):
    """Create a one-time link to join this service's queue. The token is returned only here."""
    service = find_service(db, service_id)
    if not service.is_open:
        raise HTTPException(status.HTTP_409_CONFLICT, "Open the queue before creating invite links.")
    token = new_token()
    now = utc_now()
    invite = JoinInvite(
        id=f"inv-{uuid4().hex}",
        token_hash=hash_token(token),
        service_id=service.id,
        created_by=admin.id,
        created_at=now,
        expires_at=now + INVITE_LIFETIME,
    )
    db.add(invite)
    db.commit()
    return InviteCreatedOut(id=invite.id, service_id=service.id, token=token, expires_at=invite.expires_at)


@router.get("/invites/{token}", response_model=InvitePreviewOut)
def preview_invite(token: str, db: Session = Depends(get_db)):
    """What an invite link is for, shown before the visitor confirms joining."""
    invite = find_usable(db, token)
    service = find_service(db, invite.service_id)
    return InvitePreviewOut(
        service_id=service.id,
        service_name=service.name,
        is_open=service.is_open,
        estimated_wait_minutes=join_wait(load_model(db, service), queue_state(db, service)),
        expires_at=invite.expires_at,
    )


@router.post("/invites/{token}/redeem", response_model=WaitingEntryOut, status_code=status.HTTP_201_CREATED)
def redeem_invite(
    token: str,
    body: RedeemInviteRequest,
    user: UserRecord | None = Depends(current_user),
    db: Session = Depends(get_db),
    store: Store = Depends(get_store),
):
    """Join the queue with an invite. The invite is used up only if the join succeeds."""
    if user is not None and user.role != "client":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator accounts can't join queues.")
    if user is None and body.name is None:
        raise RequestValidationError([{"type": "missing", "loc": ("body", "name"), "msg": "Field required"}])
    invite = find_usable(db, token, lock=True)
    service = find_service(db, invite.service_id)

    def mark_used(entry: QueueEntry) -> None:
        invite.used_at = utc_now()
        invite.entry_id = entry.id

    entry, state, index = join_service(
        db, store, service,
        user.display_name if user else body.name,
        user_id=user.id if user else None,
        before_commit=mark_used,
    )
    return _waiting_out(load_model(db, service), state, index, entry)
