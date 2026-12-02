"""Resetting a forgotten password through a link sent by email."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import create_app, mailer
from app.extensions import db
from app.models import AuditEvent, LoginAttempt, PasswordResetToken, User

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new password"
LOGIN = "/api/v1/auth/login"
ME = "/api/v1/auth/me"
REQUEST = "/api/v1/auth/password-reset"
CONFIRM = "/api/v1/auth/password-reset/confirm"
EMAIL = "ada@example.com"
GENERIC = (
    "If an account uses that email address, we have sent it a link to choose a new "
    "password. Check your inbox (and spam folder)."
)


@pytest.fixture
def user(make_user):
    return make_user(email=EMAIL)


def _request(app, email=EMAIL, client=None):
    return (client or app.test_client()).post(REQUEST, json={"email": email})


def _link_token(app) -> str:
    body = mailer.outbox(app)[-1].body
    url = next(line for line in body.splitlines() if "/reset-password#token=" in line)
    assert url.startswith("http://localhost:3000/reset-password#token=")
    return url.split("#token=", 1)[1]


def _confirm(app, token, password=NEW_PASSWORD, client=None):
    client = client or app.test_client()
    return client.post(CONFIRM, json={"token": token, "password": password})


def _login(app, password, email=EMAIL):
    client = app.test_client()
    return client, client.post(LOGIN, json={"email": email, "password": password})


def _count(app, model, *conditions) -> int:
    with app.app_context():
        return db.session.scalar(select(func.count()).select_from(model).where(*conditions))


def _audit(app, action) -> list[str]:
    with app.app_context():
        return list(
            db.session.scalars(select(AuditEvent.outcome).where(AuditEvent.action == action))
        )


# Asking for a link.


def test_a_link_is_emailed_to_the_account(db_app, user):
    response = _request(db_app, " Ada@Example.com ")

    assert response.status_code == 202
    assert response.get_json() == {"message": GENERIC}
    [message] = mailer.outbox(db_app)
    assert message.to == EMAIL
    assert "Ada Example" in message.body
    token = _link_token(db_app)
    # Only a hash is stored, never the token.
    with db_app.app_context():
        stored = db.session.scalar(select(PasswordResetToken))
        assert stored.user_id == user and token not in stored.token_hash
        lifetime = stored.expires_at - stored.created_at
        assert lifetime == timedelta(minutes=30)
    assert _audit(db_app, "password_reset.requested") == ["success"]


@pytest.mark.parametrize("who", ["unknown", "deactivated"])
def test_the_answer_is_the_same_without_an_account(db_app, user, who):
    email = "nobody@example.com"
    if who == "deactivated":
        email = EMAIL
        with db_app.app_context():
            db.session.get(User, user).is_active = False
            db.session.commit()

    response = _request(db_app, email)

    assert response.status_code == 202
    assert response.get_json() == {"message": GENERIC}
    assert mailer.outbox(db_app) == []
    assert _count(db_app, PasswordResetToken) == 0


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
def test_without_email_set_up_every_address_gets_503(db_app, user, email):
    db_app.config["EMAIL_BACKEND"] = "disabled"

    response = _request(db_app, email)

    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "email_unavailable"


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
def test_requests_per_address_are_limited_alike(db_app, user, email):
    answers = [_request(db_app, email).status_code for _ in range(4)]

    assert answers == [202, 202, 202, 429]
    limited = _request(db_app, email)
    assert 1 <= int(limited.headers["Retry-After"]) <= 3600
    assert limited.get_json()["error"]["code"] == "too_many_requests"


def test_requests_per_ip_are_limited(db_app, user):
    answers = [_request(db_app, f"person{n}@example.com").status_code for n in range(21)]

    assert answers == [202] * 20 + [429]


def test_neither_email_nor_ip_is_stored_for_limits(db_app, user):
    _request(db_app)

    with db_app.app_context():
        rows = db.session.execute(select(LoginAttempt.key_type, LoginAttempt.key_hash)).all()
    assert sorted(key_type for key_type, _ in rows) == ["reset_account", "reset_ip"]
    assert all(EMAIL not in key_hash and "127.0.0.1" not in key_hash for _, key_hash in rows)


def test_only_the_newest_link_works(db_app, user):
    _request(db_app)
    first = _link_token(db_app)
    _request(db_app)
    second = _link_token(db_app)

    assert _confirm(db_app, first).status_code == 404
    assert _confirm(db_app, second).status_code == 200


@pytest.mark.parametrize(
    "body",
    [{}, {"email": "not-an-email"}, {"email": EMAIL, "extra": 1}, {"email": "x" * 300}],
)
def test_malformed_requests_are_rejected(db_app, body):
    assert db_app.test_client().post(REQUEST, json=body).status_code == 422


# Choosing the new password.


def test_the_link_sets_a_new_password(db_app, user):
    _request(db_app)

    response = _confirm(db_app, _link_token(db_app))

    assert response.status_code == 200
    assert _login(db_app, PASSWORD)[1].status_code == 401
    assert _login(db_app, NEW_PASSWORD)[1].status_code == 200
    with db_app.app_context():
        assert db.session.get(User, user).email_verified_at is not None
    assert _audit(db_app, "user.password_reset") == ["success"]


def test_a_reset_signs_the_account_out_everywhere(db_app, user):
    """Whoever had the old password (for example someone who set it) loses access."""
    other_device, login = _login(db_app, PASSWORD)
    assert login.status_code == 200
    _request(db_app)

    browser = db_app.test_client()
    _confirm(db_app, _link_token(db_app), client=browser)

    assert other_device.get(ME).status_code == 401
    assert _count(db_app, PasswordResetToken, PasswordResetToken.used_at.is_(None)) == 0


def test_the_response_clears_the_session_cookie(db_app, user):
    _request(db_app)

    response = _confirm(db_app, _link_token(db_app))

    cookie = response.headers.get("Set-Cookie", "")
    assert cookie.startswith("sms_session=;")
    assert "Expires=Thu, 01 Jan 1970" in cookie


def test_a_reset_lifts_the_login_limit_on_the_account(db_app, user):
    for _ in range(10):
        _login(db_app, "a wrong password guess")
    assert _login(db_app, PASSWORD)[1].status_code == 429
    _request(db_app)

    _confirm(db_app, _link_token(db_app))

    assert _login(db_app, NEW_PASSWORD)[1].status_code == 200


def test_a_link_works_only_once(db_app, user):
    _request(db_app)
    token = _link_token(db_app)

    assert _confirm(db_app, token).status_code == 200
    again = _confirm(db_app, token, password="yet another password")

    assert again.status_code == 404
    assert again.get_json()["error"]["code"] == "reset_link_not_valid"
    assert _login(db_app, NEW_PASSWORD)[1].status_code == 200


def test_an_expired_link_is_refused(db_app, user):
    _request(db_app)
    token = _link_token(db_app)
    with db_app.app_context():
        stored = db.session.scalar(select(PasswordResetToken))
        stored.created_at = datetime.now(UTC) - timedelta(hours=1)
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.session.commit()

    assert _confirm(db_app, token).status_code == 404
    assert _login(db_app, PASSWORD)[1].status_code == 200


def test_a_deactivated_account_cannot_use_its_link(db_app, user):
    _request(db_app)
    token = _link_token(db_app)
    with db_app.app_context():
        db.session.get(User, user).is_active = False
        db.session.commit()

    assert _confirm(db_app, token).status_code == 404


def test_a_weak_password_keeps_the_link_usable(db_app, user):
    _request(db_app)
    token = _link_token(db_app)

    weak = _confirm(db_app, token, password="short")

    assert weak.status_code == 422
    assert weak.get_json()["error"]["details"][0]["field"] == "password"
    assert "short" not in weak.get_data(as_text=True)
    assert _confirm(db_app, token).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"token": "made-up-token", "password": NEW_PASSWORD},
        {"token": "", "password": NEW_PASSWORD},
        {"token": "x" * 129, "password": NEW_PASSWORD},
        {"token": "t"},
    ],
)
def test_unknown_or_malformed_tokens_are_refused(db_app, user, body):
    response = db_app.test_client().post(CONFIRM, json=body)

    assert response.status_code in (404, 422)
    assert _login(db_app, PASSWORD)[1].status_code == 200


def test_prune_deletes_used_and_expired_links(db_app, user, make_user):
    _request(db_app)
    _confirm(db_app, _link_token(db_app))
    make_user(email="bea@example.com")
    _request(db_app, "bea@example.com")

    result = db_app.test_cli_runner().invoke(args=["prune-sessions"])

    assert result.exit_code == 0, result.output
    assert "1 used or expired password reset links" in result.output
    assert _count(db_app, PasswordResetToken) == 1


def test_prune_keeps_reset_limits_for_their_whole_window(db_app, user, monkeypatch):
    for _ in range(3):
        _request(db_app)
    # Older than the 15-minute login window, inside the 1-hour reset window.
    with db_app.app_context():
        for attempt in db.session.scalars(select(LoginAttempt)):
            attempt.attempted_at = datetime.now(UTC) - timedelta(minutes=30)
        db.session.commit()

    db_app.test_cli_runner().invoke(args=["prune-sessions"])

    assert _request(db_app).status_code == 429


def test_logs_hold_no_addresses_or_tokens(migrated_database, user, capsys):
    app = create_app("testing")
    capsys.readouterr()

    _request(app)
    token = _link_token(app)
    _confirm(app, token)
    _confirm(app, token)
    _request(app, "nobody@example.com")
    output = capsys.readouterr().out

    assert "Password reset link created: user_id=" in output
    assert "Password reset: user_id=" in output
    assert EMAIL not in output
    assert "nobody@example.com" not in output
    assert token not in output
