"""A new account must prove it receives mail at the invited address.

Holding an invitation link is not enough: links are passed on by hand, and
without this anyone who saw one could create the account for someone else's
email and lock the real person out of every school.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app import create_app, invitations, mailer
from app.extensions import db
from app.models import AuditEvent, Invitation, User
from app.school_context import set_database_school

PASSWORD = "correct horse battery"
NEW_PASSWORD = "a brand new password"
INVITATIONS = "/api/v1/school/invitations"
ACCEPT = "/api/v1/invitations/accept"
CODE = "/api/v1/invitations/verification-code"
INVITEE = "new.teacher@example.com"


@pytest.fixture
def school(db_app, make_user, make_school, add_member):
    school_id = make_school(code="school-a", name="School A")
    add_member(make_user(email="admin@example.com"), school_id, "school_admin")
    return school_id


@pytest.fixture
def admin(db_app, school):
    client = db_app.test_client()
    response = client.post(
        "/api/v1/auth/login", json={"email": "admin@example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    return client


def _invite(admin, email=INVITEE) -> str:
    response = admin.post(INVITATIONS, json={"email": email, "role": "teacher"})
    assert response.status_code == 201
    return response.get_json()["accept_url"].split("#token=", 1)[1]


def _sent_code(app) -> str:
    return re.search(r"\b(\d{6})\b", mailer.outbox(app)[-1].body).group(1)


def _accept(client, token, code=None, **fields):
    body = {"token": token, "full_name": "New Teacher", "password": NEW_PASSWORD} | fields
    if code is not None:
        body["verification_code"] = code
    return client.post(ACCEPT, json=body)


def _users(app) -> int:
    with app.app_context():
        return db.session.scalar(select(func.count()).select_from(User))


def _invitation(app, school_id) -> Invitation:
    with app.app_context():
        set_database_school(school_id)
        invitation = db.session.scalar(select(Invitation))
        db.session.expunge(invitation)
        return invitation


def _change_invitation(app, school_id, **values) -> None:
    with app.app_context():
        set_database_school(school_id)
        invitation = db.session.scalar(select(Invitation))
        for name, value in values.items():
            setattr(invitation, name, value)
        db.session.commit()


def _audit(app, action) -> list[str]:
    with app.app_context():
        return list(
            db.session.scalars(select(AuditEvent.outcome).where(AuditEvent.action == action))
        )


# Sending the code.


def test_the_code_is_emailed_to_the_invited_address_only(db_app, school, admin):
    token = _invite(admin)

    response = db_app.test_client().post(CODE, json={"token": token})

    assert response.status_code == 202
    assert datetime.fromisoformat(response.get_json()["expires_at"]) > datetime.now(UTC)
    [message] = mailer.outbox(db_app)
    assert message.to == INVITEE
    assert "School A" in message.body
    assert re.search(r"\b\d{6}\b", message.subject)
    # The link's token never travels by email: only the code does.
    assert token not in message.body
    # The response never contains the code.
    assert _sent_code(db_app) not in response.get_data(as_text=True)
    assert _audit(db_app, "invitation.verification_sent") == ["success"]


def test_only_a_hash_of_the_code_is_stored(db_app, school, admin):
    token = _invite(admin)
    db_app.test_client().post(CODE, json={"token": token})

    invitation = _invitation(db_app, school)

    assert invitation.verification_code_hash is not None
    assert _sent_code(db_app) not in invitation.verification_code_hash
    assert len(invitation.verification_code_hash) == 64


def test_no_code_for_an_address_that_already_has_an_account(db_app, school, admin, make_user):
    make_user(email=INVITEE)
    token = _invite(admin)

    response = db_app.test_client().post(CODE, json={"token": token})

    assert response.status_code == 409
    assert response.get_json()["error"]["code"] == "log_in_first"
    assert mailer.outbox(db_app) == []


@pytest.mark.parametrize("token", ["made-up-token", None], ids=["unknown", "revoked"])
def test_no_code_for_an_unusable_link(db_app, school, admin, token):
    real = _invite(admin)
    if token is None:
        _change_invitation(db_app, school, revoked_at=datetime.now(UTC))
        token = real

    response = db_app.test_client().post(CODE, json={"token": token})

    assert response.status_code == 404
    assert response.get_json()["error"]["code"] == "invitation_not_valid"
    assert mailer.outbox(db_app) == []


def test_a_second_code_must_wait(db_app, school, admin, monkeypatch):
    token = _invite(admin)
    client = db_app.test_client()
    assert client.post(CODE, json={"token": token}).status_code == 202

    too_soon = client.post(CODE, json={"token": token})

    assert too_soon.status_code == 429
    assert too_soon.get_json()["error"]["code"] == "code_sent_recently"
    assert 1 <= int(too_soon.headers["Retry-After"]) <= 61
    assert len(mailer.outbox(db_app)) == 1

    later = datetime.now(UTC) + timedelta(seconds=61)
    monkeypatch.setattr(invitations, "utcnow", lambda: later)
    assert client.post(CODE, json={"token": token}).status_code == 202
    assert len(mailer.outbox(db_app)) == 2


def test_an_invitation_sends_a_limited_number_of_codes(db_app, school, admin, monkeypatch):
    token = _invite(admin)
    client = db_app.test_client()
    now = datetime.now(UTC)
    for minute in range(5):
        moment = now + timedelta(minutes=minute * 2)
        monkeypatch.setattr(invitations, "utcnow", lambda moment=moment: moment)
        assert client.post(CODE, json={"token": token}).status_code == 202

    monkeypatch.setattr(invitations, "utcnow", lambda: now + timedelta(hours=1))
    response = client.post(CODE, json={"token": token})

    assert response.status_code == 429
    assert response.get_json()["error"]["code"] == "too_many_codes"
    assert len(mailer.outbox(db_app)) == 5


def test_without_email_set_up_the_code_cannot_be_sent(db_app, school, admin):
    token = _invite(admin)
    db_app.config["EMAIL_BACKEND"] = "disabled"

    response = db_app.test_client().post(CODE, json={"token": token})

    assert response.status_code == 503
    assert response.get_json()["error"]["code"] == "email_unavailable"


def test_a_mail_server_failure_is_not_counted(db_app, school, admin, monkeypatch):
    token = _invite(admin)

    def failing_send(message, *, wait=True):
        raise mailer.EmailUnavailableError("down")

    monkeypatch.setattr(mailer, "send", failing_send)
    response = db_app.test_client().post(CODE, json={"token": token})

    assert response.status_code == 503
    invitation = _invitation(db_app, school)
    assert (invitation.verification_sends, invitation.verification_code_hash) == (0, None)


# Using the code.


def test_the_right_code_creates_a_verified_account(db_app, school, admin):
    token = _invite(admin)
    client = db_app.test_client()
    client.post(CODE, json={"token": token})

    # People often copy a code with a space in the middle.
    code = _sent_code(db_app)
    response = _accept(client, token, f"{code[:3]} {code[3:]}")

    assert response.status_code == 201
    with db_app.app_context():
        user = db.session.scalar(select(User).where(User.email == INVITEE))
        assert user.email_verified_at is not None
    invitation = _invitation(db_app, school)
    assert invitation.verification_code_hash is None


def test_holding_the_link_is_not_enough(db_app, school, admin):
    """Someone with the link but not the invitee's mailbox cannot make the account."""
    token = _invite(admin)
    users_before = _users(db_app)

    response = _accept(db_app.test_client(), token)

    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "verification_code_needed"
    assert _users(db_app) == users_before


def test_a_wrong_code_is_refused_and_counted(db_app, school, admin):
    token = _invite(admin)
    client = db_app.test_client()
    client.post(CODE, json={"token": token})
    wrong = "000000" if _sent_code(db_app) != "000000" else "111111"

    response = _accept(client, token, wrong)

    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "verification_code_wrong"
    assert _invitation(db_app, school).verification_attempts == 1
    assert _audit(db_app, "invitation.verification_failed") == ["denied"]
    # The right code still works afterwards.
    assert _accept(client, token, _sent_code(db_app)).status_code == 201


def test_too_many_wrong_codes_cancel_the_code(db_app, school, admin):
    token = _invite(admin)
    client = db_app.test_client()
    client.post(CODE, json={"token": token})
    right = _sent_code(db_app)
    wrong = "000000" if right != "000000" else "111111"

    answers = [_accept(client, token, wrong).get_json()["error"]["code"] for _ in range(5)]

    assert answers == ["verification_code_wrong"] * 4 + ["verification_code_expired"]
    # Even the right code no longer works: a new one must be sent.
    late = _accept(client, token, right)
    assert late.get_json()["error"]["code"] == "verification_code_expired"
    assert _users(db_app) == 1


def test_an_expired_code_is_refused(db_app, school, admin):
    token = _invite(admin)
    client = db_app.test_client()
    client.post(CODE, json={"token": token})
    _change_invitation(db_app, school, verification_expires_at=datetime.now(UTC))

    response = _accept(client, token, _sent_code(db_app))

    assert response.get_json()["error"]["code"] == "verification_code_expired"


def test_a_new_code_replaces_the_old_one(db_app, school, admin, monkeypatch):
    token = _invite(admin)
    client = db_app.test_client()
    client.post(CODE, json={"token": token})
    first = _sent_code(db_app)
    later = datetime.now(UTC) + timedelta(minutes=2)
    monkeypatch.setattr(invitations, "utcnow", lambda: later)
    client.post(CODE, json={"token": token})
    second = _sent_code(db_app)

    if first != second:
        assert _accept(client, token, first).status_code == 422
    assert _accept(client, token, second).status_code == 201


@pytest.mark.parametrize("code", ["12345", "1234567", "12ab56", ""])
def test_malformed_codes_are_rejected(db_app, school, admin, code):
    token = _invite(admin)

    response = _accept(db_app.test_client(), token, code)

    assert response.status_code == 422
    assert response.get_json()["error"]["code"] == "invalid_request"


def test_an_existing_account_needs_no_code(db_app, school, admin, make_user):
    make_user(email=INVITEE)
    token = _invite(admin)
    client = db_app.test_client()
    client.post("/api/v1/auth/login", json={"email": INVITEE, "password": PASSWORD})

    response = client.post(ACCEPT, json={"token": token})

    assert response.status_code == 200
    assert mailer.outbox(db_app) == []


def test_logs_hold_no_codes_or_addresses(migrated_database, school, capsys):
    app = create_app("testing")
    client = app.test_client()
    client.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": PASSWORD})
    token = _invite(client)
    capsys.readouterr()

    app.test_client().post(CODE, json={"token": token})
    code = _sent_code(app)
    _accept(app.test_client(), token, "000000" if code != "000000" else "111111")
    assert _accept(app.test_client(), token, code).status_code == 201
    output = capsys.readouterr().out

    assert "Verification code sent: invitation_id=" in output
    assert code not in output
    assert INVITEE not in output
    assert token not in output


def test_the_invitation_function_still_finds_only_exact_hashes(db_app, school, admin):
    """The lookup function returns whole rows, now with the new columns."""
    token = _invite(admin)
    with db_app.app_context():
        import hashlib

        found = Invitation.find_by_token_hash(hashlib.sha256(token.encode()).hexdigest())
        assert found is not None
        assert found.verification_sends == 0
        assert Invitation.find_by_token_hash("%") is None
        assert Invitation.find_by_token_hash(str(uuid.uuid4())) is None
