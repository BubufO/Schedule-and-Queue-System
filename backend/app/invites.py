"""One-time queue invites: tokens and lookups.

An administrator creates an invite link for a service and shares it however they like (copy
and paste into a message, read it out, show it on screen). The link carries a random token.
Only its SHA-256 hash is saved, and whoever opens the link can use it once to join, before it
expires.
"""

import hashlib
import secrets
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import JoinInvite
from app.store import utc_now

INVITE_LIFETIME = timedelta(hours=24)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def find_usable(db: Session, token: str, *, lock: bool = False) -> JoinInvite:
    """The invite for a link's token, if it can still be used. With lock, holds its row."""
    stmt = select(JoinInvite).where(JoinInvite.token_hash == hash_token(token))
    if lock:
        stmt = stmt.with_for_update()
    invite = db.scalar(stmt)
    if invite is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This invite link isn't valid. Check that you copied all of it.")
    if invite.used_at is not None:
        raise HTTPException(status.HTTP_410_GONE, "This invite has already been used.")
    if invite.expires_at <= utc_now():
        raise HTTPException(status.HTTP_410_GONE, "This invite has expired. Ask staff for a new one.")
    return invite
