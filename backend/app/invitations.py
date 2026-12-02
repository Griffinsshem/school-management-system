"""Creating, revoking and accepting invitations.

Tokens are random (256 bits) and stored only as SHA-256 hashes, like session
tokens. Every way an invitation can be unusable (unknown, expired, revoked,
already used) gives the same answer, so nobody learns which tokens existed.

Holding the link is not proof of owning the invited email: links are passed
on by hand (WhatsApp, SMS), and anyone who gets one could otherwise create
the account for someone else's address, which then blocks that person from
every school. So a NEW account also needs a six-digit code sent to the
invited address (`send_verification_code`). An existing account proves
itself by logging in, as before.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime

from flask import current_app, g
from sqlalchemy import select, update

from app import audit, mailer
from app.auth.passwords import PasswordPolicyError, hash_password
from app.auth.sessions import current_user, hash_token, new_token, utcnow
from app.errors import ApiError
from app.extensions import db
from app.models import Invitation, Membership, School, User
from app.schemas.invitations import InvitationOut
from app.school_context import set_database_school

NOT_VALID = "This invitation link is not valid. Ask the school for a new one."
CODE_LENGTH = 6
EMAIL_UNAVAILABLE = "Email cannot be sent right now. Try again later, or ask the school for help."


def status_of(invitation: Invitation) -> str:
    if invitation.accepted_at is not None:
        return "accepted"
    if invitation.revoked_at is not None:
        return "revoked"
    if invitation.expires_at <= utcnow():
        return "expired"
    return "pending"


def to_json(invitation: Invitation) -> dict:
    """An invitation as its school sees it. Never includes the token."""
    out = InvitationOut(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        status=status_of(invitation),
        created_at=invitation.created_at,
        expires_at=invitation.expires_at,
    )
    return out.model_dump(mode="json")


def accept_url(token: str) -> str:
    # The token travels in the URL fragment (after #), which browsers never
    # send to servers, so it cannot reach any request log.
    return f"{current_app.config['FRONTEND_ORIGIN']}/invitations/accept#token={token}"


def create(school: School, email: str, role: str) -> tuple[Invitation, str]:
    """A new invitation for `email` to `role` in `school`, and its token.

    Replaces any pending invitation for the same person and role. The caller
    has set the database school and commits.
    """
    has_role = db.session.scalar(
        select(Membership.id)
        .join(User, Membership.user_id == User.id)
        .where(
            Membership.school_id == school.id,
            Membership.role == role,
            Membership.is_active.is_(True),
            User.email == email,
        )
    )
    if has_role is not None:
        raise ApiError(409, "already_member", "That person already has this role in the school.")

    now = utcnow()
    db.session.execute(
        update(Invitation)
        .where(
            Invitation.school_id == school.id,
            Invitation.email == email,
            Invitation.role == role,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .values(revoked_at=now)
    )
    token = new_token()
    invitation = Invitation(
        school_id=school.id,
        email=email,
        role=role,
        token_hash=hash_token(token),
        invited_by_user_id=g.current_user.id,
        created_at=now,
        expires_at=now + current_app.config["INVITATION_LIFETIME"],
    )
    db.session.add(invitation)
    db.session.flush()
    audit.record(
        "invitation.created",
        school_id=school.id,
        target_type="invitation",
        target_id=invitation.id,
    )
    return invitation, token


def find_usable(token: str, action: str) -> Invitation:
    """The pending, unexpired invitation for `token`, or a 404.

    Reusing a real invitation that is expired, revoked or already used is
    recorded in the audit trail. Unknown tokens are only logged: these
    endpoints need no login, and the audit trail can never be pruned, so
    recording every made-up token would let anyone fill the database.
    """
    invitation = Invitation.find_by_token_hash(hash_token(token))
    if invitation is None:
        current_app.logger.warning("Unknown invitation token")
        raise ApiError(404, "invitation_not_valid", NOT_VALID)
    if status_of(invitation) != "pending":
        audit.record_denied(action, target_type="invitation", target_id=invitation.id)
        raise ApiError(404, "invitation_not_valid", NOT_VALID)
    return invitation


def _code_hash(invitation_id: uuid.UUID, code: str) -> str:
    # Keyed with SECRET_KEY: there are only a million six-digit codes, so a
    # plain hash could be reversed by trying them all.
    secret = current_app.config["SECRET_KEY"].encode()
    message = f"invitation-verification:{invitation_id}:{code}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _new_code() -> str:
    return f"{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}"


def _lock_pending(found: Invitation) -> Invitation | None:
    """The invitation's row, locked, if it is still pending. Sets the school first."""
    set_database_school(found.school_id)
    return db.session.scalar(
        select(Invitation)
        .where(Invitation.id == found.id, Invitation.accepted_at.is_(None))
        .where(Invitation.revoked_at.is_(None))
        .with_for_update()
    )


def _verification_email(invitation: Invitation, school: School, code: str) -> mailer.Email:
    minutes = int(current_app.config["VERIFICATION_CODE_LIFETIME"].total_seconds() // 60)
    return mailer.Email(
        to=invitation.email,
        subject=f"Your verification code: {code}",
        body=(
            f"Your code to finish joining {school.name} on the School Management System is:\n\n"
            f"    {code}\n\n"
            f"Type it on the invitation page. It works for {minutes} minutes.\n\n"
            "If you did not ask for this, someone may have your invitation link. Do not share "
            "this code with anyone, and tell the school. Nobody from the school will ask you "
            "for it.\n"
        ),
    )


def send_verification_code(token: str) -> datetime:
    """Email a new code for creating the invited account. Returns its expiry. Commits.

    Only for invitations whose email has no account yet (an existing account
    logs in instead). Limited per invitation, with a pause between codes,
    so the invitee's mailbox cannot be flooded.
    """
    if not mailer.is_enabled():
        raise ApiError(503, "email_unavailable", EMAIL_UNAVAILABLE)
    found = find_usable(token, "invitation.verification_sent")
    invitation = _lock_pending(found)
    school = db.session.get(School, found.school_id)
    if invitation is None or school is None or not school.is_active:
        db.session.rollback()
        raise ApiError(404, "invitation_not_valid", NOT_VALID)
    if db.session.scalar(select(User.id).where(User.email == invitation.email)) is not None:
        db.session.rollback()
        raise ApiError(
            409, "log_in_first", "You already have an account. Log in, then open the link again."
        )

    config = current_app.config
    now = utcnow()
    if invitation.verification_sends >= config["VERIFICATION_CODE_MAX_SENDS"]:
        db.session.rollback()
        raise ApiError(
            429,
            "too_many_codes",
            "Too many codes have been sent for this invitation. "
            "Ask the school to invite you again.",
        )
    last = invitation.verification_last_sent_at
    wait = config["VERIFICATION_CODE_RESEND_INTERVAL"]
    if last is not None and now < last + wait:
        db.session.rollback()
        seconds = max(1, int((last + wait - now).total_seconds()) + 1)
        raise ApiError(
            429,
            "code_sent_recently",
            "A code was sent a moment ago. Check your email, or wait before asking again.",
            headers={"Retry-After": str(seconds)},
        )

    code = _new_code()
    invitation.verification_code_hash = _code_hash(invitation.id, code)
    invitation.verification_expires_at = now + config["VERIFICATION_CODE_LIFETIME"]
    invitation.verification_attempts = 0
    invitation.verification_sends += 1
    invitation.verification_last_sent_at = now
    expires_at = invitation.verification_expires_at
    invitation_id = invitation.id
    try:
        mailer.send(_verification_email(invitation, school, code))
    except mailer.EmailUnavailableError:
        # Nothing was sent, so nothing is counted.
        db.session.rollback()
        raise ApiError(503, "email_unavailable", EMAIL_UNAVAILABLE) from None
    audit.record(
        "invitation.verification_sent",
        school_id=found.school_id,
        target_type="invitation",
        target_id=invitation_id,
    )
    db.session.commit()
    current_app.logger.info("Verification code sent: invitation_id=%s", invitation_id)
    return expires_at


def _check_code(invitation: Invitation, code: str | None) -> None:
    """Refuse (422) unless `code` is the invitation's current code.

    A wrong code is counted (and committed, so a refused request cannot
    undo the count); after too many, the code stops working.
    """
    if not code:
        db.session.rollback()
        raise ApiError(
            422,
            "verification_code_needed",
            "Enter the code we sent to your email address.",
        )
    if invitation.verification_code_hash is None or invitation.verification_expires_at <= utcnow():
        db.session.rollback()
        raise ApiError(
            422,
            "verification_code_expired",
            "This code has expired or was replaced. Ask for a new code.",
        )
    if hmac.compare_digest(invitation.verification_code_hash, _code_hash(invitation.id, code)):
        return

    invitation.verification_attempts += 1
    max_attempts = current_app.config["VERIFICATION_CODE_MAX_ATTEMPTS"]
    used_up = invitation.verification_attempts >= max_attempts
    if used_up:
        invitation.verification_code_hash = None
        invitation.verification_expires_at = None
    invitation_id = invitation.id
    # The count and its audit event are saved together.
    audit.record(
        "invitation.verification_failed",
        school_id=invitation.school_id,
        target_type="invitation",
        target_id=invitation_id,
        outcome="denied",
    )
    db.session.commit()
    current_app.logger.warning("Wrong verification code: invitation_id=%s", invitation_id)
    if used_up:
        raise ApiError(
            422,
            "verification_code_expired",
            "Too many wrong codes. Ask for a new code.",
        )
    raise ApiError(
        422, "verification_code_wrong", "That code is not right. Check it and try again."
    )


def accept(
    token: str, full_name: str | None, password: str | None, verification_code: str | None = None
) -> tuple[User, Invitation, bool]:
    """Accept the invitation for `token`. Returns (user, invitation, account_created).

    - No account with the invited email: `full_name`, `password` and the
      `verification_code` emailed to that address create one.
    - An account exists: the caller must be logged in as that account.
    Commits.
    """
    found = find_usable(token, "invitation.accepted")
    school_id = found.school_id
    # Lock the invitation so two simultaneous acceptances cannot both succeed.
    invitation = _lock_pending(found)
    school = db.session.get(School, school_id)
    if invitation is None or school is None or not school.is_active:
        db.session.rollback()
        audit.record_denied("invitation.accepted", target_type="invitation", target_id=found.id)
        raise ApiError(404, "invitation_not_valid", NOT_VALID)

    signed_in = current_user()
    user = db.session.scalar(select(User).where(User.email == invitation.email))
    account_created = False

    if signed_in is not None and signed_in.email != invitation.email:
        db.session.rollback()
        raise ApiError(
            403, "wrong_account", "This invitation is for a different account. Log out first."
        )

    if user is None:
        if not full_name or not password:
            db.session.rollback()
            raise ApiError(
                422,
                "account_details_needed",
                "Enter your full name and choose a password to create your account.",
            )
        _check_code(invitation, verification_code)
        try:
            password_hash = hash_password(password)
        except PasswordPolicyError as error:
            db.session.rollback()
            raise ApiError(
                422,
                "invalid_request",
                "Some fields are missing or invalid.",
                details=[{"field": "password", "message": str(error)}],
            ) from None
        user = User(
            email=invitation.email,
            full_name=full_name,
            password_hash=password_hash,
            email_verified_at=utcnow(),
        )
        db.session.add(user)
        db.session.flush()
        account_created = True
    elif signed_in is None:
        db.session.rollback()
        raise ApiError(
            401, "log_in_first", "You already have an account. Log in, then open the link again."
        )
    elif not user.is_active:
        db.session.rollback()
        raise ApiError(404, "invitation_not_valid", NOT_VALID)

    membership = db.session.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.school_id == school_id,
            Membership.role == invitation.role,
        )
    )
    if membership is None:
        db.session.add(Membership(user_id=user.id, school_id=school_id, role=invitation.role))
    else:
        membership.is_active = True

    invitation.accepted_at = utcnow()
    invitation.accepted_by_user_id = user.id
    # The code has done its job; nothing reusable stays behind.
    invitation.verification_code_hash = None
    invitation.verification_expires_at = None
    audit.record(
        "invitation.accepted",
        school_id=school_id,
        target_type="invitation",
        target_id=invitation.id,
        actor_user_id=user.id,
    )
    user_id = user.id
    db.session.commit()
    current_app.logger.info(
        "Invitation accepted: invitation_id=%s user_id=%s school_id=%s new_account=%s",
        found.id,
        user_id,
        school_id,
        account_created,
    )
    return user, invitation, account_created


def revoke(invitation_id: uuid.UUID, school: School) -> Invitation:
    """Revoke a pending invitation of `school`; a recorded 404 if it is not the school's."""
    invitation = db.session.scalar(
        select(Invitation)
        .where(Invitation.id == invitation_id, Invitation.school_id == school.id)
        .with_for_update()
    )
    if invitation is None:
        audit.record_denied(
            "invitation.revoked",
            school_id=school.id,
            target_type="invitation",
            target_id=invitation_id,
        )
        raise ApiError(404, "not_found", "Invitation not found.")
    if invitation.accepted_at is not None:
        db.session.rollback()
        raise ApiError(409, "invitation_accepted", "This invitation has already been accepted.")
    if invitation.revoked_at is None:
        invitation.revoked_at = utcnow()
        audit.record(
            "invitation.revoked",
            school_id=school.id,
            target_type="invitation",
            target_id=invitation.id,
        )
    db.session.commit()
    return invitation
