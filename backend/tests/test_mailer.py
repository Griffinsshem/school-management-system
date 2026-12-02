"""Sending email: backends, SMTP security, and what never reaches the logs."""

import json
import smtplib

import pytest
from flask import Flask

from app import mailer

MESSAGE = mailer.Email(to="ann@example.com", subject="Your code: 123456", body="Code 123456")
SMTP_CONFIG = {
    "EMAIL_BACKEND": "smtp",
    "SMTP_HOST": "smtp.example.com",
    "SMTP_PORT": 587,
    "SMTP_USERNAME": "user",
    "SMTP_PASSWORD": "secret",
    "SMTP_SECURITY": "starttls",
    "EMAIL_FROM": "School System <no-reply@school.example>",
    "EMAIL_TIMEOUT_SECONDS": 10,
}


@pytest.fixture
def flask_app():
    app = Flask(__name__)
    app.config.update(SMTP_CONFIG)
    return app


class FakeSMTP:
    instances: list["FakeSMTP"] = []
    fail_with: Exception | None = None

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.timeout, self.context = host, port, timeout, context
        self.calls: list[str] = []
        self.sent = None
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.calls.append("quit")

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, username, password):
        self.calls.append(f"login:{username}")

    def send_message(self, message):
        if FakeSMTP.fail_with:
            raise FakeSMTP.fail_with
        self.calls.append("send")
        self.sent = message


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []
    FakeSMTP.fail_with = None
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


def test_smtp_upgrades_to_tls_before_logging_in(flask_app, fake_smtp):
    with flask_app.app_context():
        mailer.send(MESSAGE)

    [server] = fake_smtp.instances
    assert (server.host, server.port, server.timeout) == ("smtp.example.com", 587, 10)
    assert server.calls == ["starttls", "login:user", "send", "quit"]
    assert server.sent["To"] == "ann@example.com"
    assert server.sent["From"] == "School System <no-reply@school.example>"
    assert server.sent["Subject"] == "Your code: 123456"
    assert server.sent["Message-ID"].endswith("@school.example>")
    assert server.sent.get_content().strip() == "Code 123456"


def test_smtp_over_ssl_needs_no_starttls(flask_app, fake_smtp):
    flask_app.config.update(SMTP_SECURITY="ssl", SMTP_PORT=465)
    with flask_app.app_context():
        mailer.send(MESSAGE)

    [server] = fake_smtp.instances
    assert server.context is not None
    assert server.calls == ["login:user", "send", "quit"]


def test_a_mail_server_failure_is_reported_without_the_address(flask_app, fake_smtp, caplog):
    fake_smtp.fail_with = smtplib.SMTPRecipientsRefused({"ann@example.com": (550, b"no")})
    with flask_app.app_context(), pytest.raises(mailer.EmailUnavailableError):
        mailer.send(MESSAGE)

    assert "SMTPRecipientsRefused" in caplog.text
    assert "ann@example.com" not in caplog.text
    assert "123456" not in caplog.text


def test_background_sending_does_not_raise(flask_app, fake_smtp, monkeypatch):
    threads = []

    class InlineThread:
        def __init__(self, target, args, daemon):
            threads.append(daemon)
            self.target, self.args = target, args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr(mailer.threading, "Thread", InlineThread)
    fake_smtp.fail_with = OSError("network down")
    with flask_app.app_context():
        mailer.send(MESSAGE, wait=False)

    assert threads == [True]


def test_disabled_email_raises(flask_app):
    flask_app.config["EMAIL_BACKEND"] = "disabled"
    with flask_app.app_context():
        assert mailer.is_enabled() is False
        with pytest.raises(mailer.EmailUnavailableError):
            mailer.send(MESSAGE)


def test_the_memory_backend_keeps_messages(flask_app):
    flask_app.config["EMAIL_BACKEND"] = "memory"
    with flask_app.app_context():
        mailer.send(MESSAGE)
    assert mailer.outbox(flask_app) == [MESSAGE]


def test_the_outbox_backend_writes_whole_json_files(flask_app, tmp_path):
    flask_app.config.update(EMAIL_BACKEND="outbox", EMAIL_OUTBOX_DIR=str(tmp_path / "out"))
    with flask_app.app_context():
        mailer.send(MESSAGE)

    [written] = list((tmp_path / "out").iterdir())
    assert written.suffix == ".json" and not written.name.startswith(".")
    assert json.loads(written.read_text()) == {
        "to": "ann@example.com",
        "subject": "Your code: 123456",
        "body": "Code 123456",
    }
