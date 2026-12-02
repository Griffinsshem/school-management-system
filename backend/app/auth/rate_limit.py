"""Rate limiting for failed logins and password reset requests, in PostgreSQL
(no Redis on the free tier).

Counters are keyed by an HMAC of the normalized email or the client IP, so
neither is stored. Accounts are never locked permanently: once attempts fall
out of the sliding window, they are allowed again. Logins and reset requests
are counted separately, each with its own window and limits.
"""

import hashlib
import hmac
import math
from datetime import datetime, timedelta

from flask import current_app
from sqlalchemy import delete, func, select

from app.extensions import db
from app.frontend_proxy import client_ip
from app.models import LoginAttempt


def _key_hash(key_type: str, value: str) -> str:
    secret = current_app.config["SECRET_KEY"].encode()
    message = f"login-rate-limit:{key_type}:{value}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _client_ip() -> str:
    # The frontend's client-IP header is trusted only on requests that carry
    # the shared proxy secret (see app.frontend_proxy).
    return client_ip()


def _keys(email: str) -> list[tuple[str, str, int]]:
    config = current_app.config
    return [
        ("account", _key_hash("account", email), config["LOGIN_MAX_FAILURES_PER_ACCOUNT"]),
        ("ip", _key_hash("ip", _client_ip()), config["LOGIN_MAX_FAILURES_PER_IP"]),
    ]


def _reset_keys(email: str) -> list[tuple[str, str, int]]:
    config = current_app.config
    return [
        (
            "reset_account",
            _key_hash("reset_account", email),
            config["PASSWORD_RESET_MAX_PER_ACCOUNT"],
        ),
        ("reset_ip", _key_hash("reset_ip", _client_ip()), config["PASSWORD_RESET_MAX_PER_IP"]),
    ]


def _windows() -> dict[str, timedelta]:
    config = current_app.config
    return {
        "account": config["LOGIN_WINDOW"],
        "ip": config["LOGIN_WINDOW"],
        "reset_account": config["PASSWORD_RESET_WINDOW"],
        "reset_ip": config["PASSWORD_RESET_WINDOW"],
    }


def retry_after_seconds(email: str, now: datetime) -> int | None:
    """Seconds until a login may be tried again, or None if it is allowed now."""
    return _retry_after(_keys(email), current_app.config["LOGIN_WINDOW"], now)


def reset_retry_after_seconds(email: str, now: datetime) -> int | None:
    """Seconds until a password reset may be requested again, or None if allowed now.

    Counted for every request, whether or not the address has an account, so
    the answer reveals nothing about which addresses exist.
    """
    return _retry_after(_reset_keys(email), current_app.config["PASSWORD_RESET_WINDOW"], now)


def _retry_after(keys: list[tuple[str, str, int]], window: timedelta, now: datetime) -> int | None:
    since = now - window
    longest_wait = None

    for key_type, key_hash, limit in keys:
        recent = (
            LoginAttempt.key_type == key_type,
            LoginAttempt.key_hash == key_hash,
            LoginAttempt.attempted_at > since,
        )
        failures = db.session.scalar(select(func.count()).select_from(LoginAttempt).where(*recent))
        if failures >= limit:
            # Blocked until enough of the oldest failures leave the window.
            oldest_counted = db.session.scalars(
                select(LoginAttempt.attempted_at)
                .where(*recent)
                .order_by(LoginAttempt.attempted_at.desc())
                .offset(limit - 1)
                .limit(1)
            ).one()
            wait = max(1, math.ceil((oldest_counted + window - now).total_seconds()))
            longest_wait = max(longest_wait or 0, wait)

    return longest_wait


def record_failure(email: str, now: datetime) -> None:
    """Count one failed attempt against the account and the IP. The caller commits."""
    for key_type, key_hash, _limit in _keys(email):
        db.session.add(LoginAttempt(key_type=key_type, key_hash=key_hash, attempted_at=now))


def record_reset_request(email: str, now: datetime) -> None:
    """Count one password reset request against the address and the IP. The caller commits."""
    for key_type, key_hash, _limit in _reset_keys(email):
        db.session.add(LoginAttempt(key_type=key_type, key_hash=key_hash, attempted_at=now))


def clear_account_failures(email: str) -> None:
    """After a successful login, forget the account's failures. The caller commits."""
    db.session.execute(
        delete(LoginAttempt).where(
            LoginAttempt.key_type == "account",
            LoginAttempt.key_hash == _key_hash("account", email),
        )
    )


def prune(now: datetime) -> int:
    """Delete attempts that have left their window. Returns how many. The caller commits."""
    deleted = 0
    for key_type, window in _windows().items():
        result = db.session.execute(
            delete(LoginAttempt).where(
                LoginAttempt.key_type == key_type, LoginAttempt.attempted_at <= now - window
            )
        )
        deleted += result.rowcount
    return deleted
