"""Single-use invitation links that let a person without an account join an organization.

An invitation to an address that has no account carries a random token. Only its
SHA-256 hash is stored (``token_hash``), so a database read never yields a usable
link. The link is bound to the invited address, expires after ``TOKEN_LIFETIME`` and
is spent by removing the invitation in one atomic update. Nothing is created before
the invitee acts, and the invitation never grants an account role: org_admin follows
from the membership (utils/org_admin_role.py).

Off unless ``ORG_INVITE_ACCOUNT_CREATION_ENABLED`` is true.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from flask import current_app, has_app_context

from mielenosoitukset_fi.utils.invitations import invitation_expired

TOKEN_LIFETIME = timedelta(days=7)
_TOKEN_LENGTH_MAX = 128


def enabled() -> bool:
    return bool(has_app_context() and current_app.config.get("ORG_INVITE_ACCOUNT_CREATION_ENABLED") is True)


def account_exists(db, email: str) -> bool:
    """True when an account already uses ``email`` (canonical or legacy casing)."""
    import re

    return bool(
        db.users.find_one({"email_canonical": email}, {"_id": 1})
        or db.users.find_one({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}}, {"_id": 1})
    )


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_invitation(email: str, invited_by, now: datetime | None = None) -> tuple[dict, str]:
    """The stored invitation for ``email`` and the plain token to put in the mail."""
    now = now or datetime.now(timezone.utc)
    token = new_token()
    return {
        "email": email,
        "invited_at": now,
        "expires_at": now + TOKEN_LIFETIME,
        "invited_by": invited_by,
        "token_hash": hash_token(token),
    }, token


def find_invitation(db, organization_id, token, now: datetime | None = None):
    """``(organization, invitation)`` for a live token, else ``(None, None)``."""
    if not isinstance(token, str) or not token or len(token) > _TOKEN_LENGTH_MAX:
        return None, None
    try:
        org_oid = ObjectId(str(organization_id))
    except Exception:
        return None, None
    digest = hash_token(token)
    organization = db.organizations.find_one({"_id": org_oid, "invitations.token_hash": digest})
    if not organization:
        return None, None
    for invitation in organization.get("invitations", []):
        if (
            isinstance(invitation, dict)
            and isinstance(invitation.get("token_hash"), str)
            and hmac.compare_digest(invitation["token_hash"], digest)
        ):
            if invitation_expired(invitation, now):
                return None, None
            return organization, invitation
    return None, None


def spend_invitation(db, organization_id, invitation) -> bool:
    """Remove the invitation; True for exactly one caller, so a link works once."""
    result = db.organizations.update_one(
        {
            "_id": ObjectId(str(organization_id)),
            "invitations": {"$elemMatch": {"token_hash": invitation["token_hash"], "email": invitation["email"]}},
        },
        {"$pull": {"invitations": {"token_hash": invitation["token_hash"], "email": invitation["email"]}}},
    )
    return result.modified_count == 1


def restore_invitation(db, organization_id, invitation) -> None:
    """Put a spent invitation back when the account could not be created."""
    db.organizations.update_one(
        {"_id": ObjectId(str(organization_id)), "invitations.token_hash": {"$ne": invitation["token_hash"]}},
        {"$push": {"invitations": invitation}},
    )
