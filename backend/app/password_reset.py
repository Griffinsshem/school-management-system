"""Resetting a forgotten password through a link sent by email.

- Asking for a link always gets the same answer, whether or not the address
  has an account, and the email is sent in the background, so neither the
  answer nor its timing reveals which addresses have accounts. Requests are
  limited per address and per IP (whether or not the address exists).
- Links carry a random 256-bit token after "#" (so it never reaches server
  logs); only its SHA-256 hash is stored. A link works once, for 30 minutes,
  and asking again replaces it.
- Choosing the new password signs the account out everywhere: whoever had
  the old password loses access at once. The link also proves the person
  receives mail at the address, so the account counts as verified.
"""

from flask import current_app
from sqlalchemy import delete, select

from app import audit, mailer
from app.auth import rate_limit
from app.auth.passwords import PasswordPolicyError, hash_password
from app.auth.sessions import end_all_sessions, hash_token, new_token, utcnow
from app.errors import ApiError
from app.extensions import db
from app.models import PasswordResetToken, User

REQUESTED = (
    "If an account uses that email address, we have sent it a link to choose a new "
    "password. Check your inbox (and spam folder)."
)
NOT_VALID = (
    "This password reset link is not valid. It may have expired or been used. Ask for a new one."
)
EMAIL_UNAVAILABLE = "Email cannot be sent right now. Try again later, or ask your school for help."


def reset_url(token: str) -> str:
    # After "#": browsers never send it to servers, so it cannot reach request logs.
    return f"{current_app.config['FRONTEND_ORIGIN']}/reset-password#token={token}"


def _reset_email(user: User, token: str) -> mailer.Email:
    minutes = int(current_app.config["PASSWORD_RESET_LIFETIME"].total_seconds() // 60)
    return mailer.Email(
        to=user.email,
        subject="Choose a new password for the School Management System",
        body=(
            f"Hello {user.full_name},\n\n"
            "Someone (we hope you) asked to reset the password of your School Management "
            "System account. To choose a new password, open this link:\n\n"
            f"{reset_url(token)}\n\n"
            f"It works once, for {minutes} minutes. Choosing a new password signs you out "
            "on every device.\n\n"
            "If you did not ask for this, you can ignore this email: your password has not "
            "changed.\n"
        ),
    )


def request_reset(email: str) -> None:
    """Send a reset link to `email` if an active account uses it. Commits.

    Raises 503 if email is not set up (for every address alike) and 429 when
    the address or the IP has asked too often.
    """
    if not mailer.is_enabled():
        raise ApiError(503, "email_unavailable", EMAIL_UNAVAILABLE)

    now = utcnow()
    retry_after = rate_limit.reset_retry_after_seconds(email, now)
    if retry_after is not None:
        current_app.logger.warning("Password reset rate-limited")
        raise ApiError(
            429,
            "too_many_requests",
            "Too many password reset requests. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )
    rate_limit.record_reset_request(email, now)

    user = db.session.scalar(select(User).where(User.email == email))
    message = None
    if user is not None and user.is_active:
        # Only the newest link works.
        db.session.execute(
            delete(PasswordResetToken).where(
                PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None)
            )
        )
        token = new_token()
        db.session.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=hash_token(token),
                created_at=now,
                expires_at=now + current_app.config["PASSWORD_RESET_LIFETIME"],
            )
        )
        audit.record("password_reset.requested", target_type="user", target_id=user.id)
        message = _reset_email(user, token)
        current_app.logger.info("Password reset link created: user_id=%s", user.id)
    db.session.commit()

    if message is not None:
        # In the background: waiting for the mail server would make known
        # addresses answer more slowly than unknown ones.
        try:
            mailer.send(message, wait=False)
        except mailer.EmailUnavailableError:
            current_app.logger.error("Password reset email could not be sent")


def confirm_reset(token: str, password: str) -> User:
    """Set a new password with a reset link's token. Signs out every session. Commits."""
    reset = db.session.scalar(
        select(PasswordResetToken)
        .where(PasswordResetToken.token_hash == hash_token(token))
        .with_for_update()
    )
    now = utcnow()
    user = db.session.get(User, reset.user_id) if reset is not None else None
    if reset is None or reset.used_at is not None or reset.expires_at <= now:
        db.session.rollback()
        current_app.logger.warning("Unusable password reset link")
        raise ApiError(404, "reset_link_not_valid", NOT_VALID)
    if user is None or not user.is_active:
        db.session.rollback()
        raise ApiError(404, "reset_link_not_valid", NOT_VALID)

    try:
        password_hash = hash_password(password)
    except PasswordPolicyError as error:
        # The link stays usable: the person just picks a better password.
        db.session.rollback()
        raise ApiError(
            422,
            "invalid_request",
            "Some fields are missing or invalid.",
            details=[{"field": "password", "message": str(error)}],
        ) from None

    user.password_hash = password_hash
    if user.email_verified_at is None:
        user.email_verified_at = now
    reset.used_at = now
    db.session.execute(
        delete(PasswordResetToken).where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.id != reset.id
        )
    )
    end_all_sessions(user)
    # Whoever was guessing the old password has nothing left to guess.
    rate_limit.clear_account_failures(user.email)
    audit.record(
        "user.password_reset", target_type="user", target_id=user.id, actor_user_id=user.id
    )
    user_id = user.id
    db.session.commit()
    current_app.logger.info("Password reset: user_id=%s", user_id)
    return user


def prune(now) -> int:
    """Delete used and expired reset links. Returns how many. The caller commits."""
    result = db.session.execute(
        delete(PasswordResetToken).where(
            (PasswordResetToken.expires_at <= now) | PasswordResetToken.used_at.is_not(None)
        )
    )
    return result.rowcount
