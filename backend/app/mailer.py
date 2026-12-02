"""Sending email: verification codes and password reset links.

One small interface, several backends chosen by `EMAIL_BACKEND`:

- `smtp`: a real mail server (any provider with SMTP: Brevo, Resend,
  Mailgun, Amazon SES, a Google Workspace relay...). The only backend
  allowed in production.
- `disabled`: nothing is sent; features that need email answer 503. The
  production default, so a server without mail settings fails visibly
  rather than pretending to send.
- `console` (development): the message is written to the log, not sent.
- `outbox` (browser tests): each message is saved as a JSON file in
  `EMAIL_OUTBOX_DIR`, where Playwright reads it.
- `memory` (automated tests): messages are kept in a list on the app.

`console`, `outbox` and `memory` put codes and links where other people
could read them, so the configuration refuses them outside development and
testing (see app.config).

Messages are plain text, so there is no HTML for anyone to inject into, and
logs never contain the recipient, the subject's personal parts or the body.
"""

import json
import smtplib
import ssl
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from email.message import EmailMessage as MimeMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

from flask import Flask, current_app

BACKENDS = ("disabled", "smtp", "console", "outbox", "memory")
LOCAL_BACKENDS = frozenset({"console", "outbox", "memory"})
SMTP_SECURITY_MODES = ("starttls", "ssl")
_OUTBOX_KEY = "sms_email_outbox"


@dataclass(frozen=True)
class Email:
    to: str
    subject: str
    body: str


class EmailUnavailableError(Exception):
    """Email could not be sent (not configured, or the mail server failed)."""


def is_enabled() -> bool:
    return current_app.config["EMAIL_BACKEND"] != "disabled"


def outbox(app: Flask) -> list[Email]:
    """Messages kept by the `memory` backend (automated tests only)."""
    return app.extensions.setdefault(_OUTBOX_KEY, [])


def send(message: Email, *, wait: bool = True) -> None:
    """Send `message`, or raise EmailUnavailableError.

    With `wait=False` a real mail server is contacted in the background, so
    the request's response time does not depend on whether a message was
    sent (used where timing must not reveal whether an account exists).
    Failures are then only logged.
    """
    config = current_app.config
    backend = config["EMAIL_BACKEND"]

    if backend == "disabled":
        raise EmailUnavailableError("Email is not configured.")
    if backend == "memory":
        outbox(current_app._get_current_object()).append(message)
        return
    if backend == "console":
        current_app.logger.warning(
            "Email NOT sent (development console backend).\nTo: %s\nSubject: %s\n\n%s",
            message.to,
            message.subject,
            message.body,
        )
        return
    if backend == "outbox":
        _write_outbox_file(Path(config["EMAIL_OUTBOX_DIR"]), message)
        return

    settings = _smtp_settings(config)
    logger = current_app.logger
    if wait:
        _send_smtp_or_raise(settings, message, logger)
    else:
        threading.Thread(
            target=_send_smtp_logged, args=(settings, message, logger), daemon=True
        ).start()


def _write_outbox_file(directory: Path, message: Email) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    name = f"{time.time_ns()}-{uuid.uuid4().hex}.json"
    temporary = directory / f".{name}.tmp"
    # Written under a temporary name and renamed, so a reader never sees half a file.
    temporary.write_text(json.dumps(asdict(message)), encoding="utf-8")
    temporary.replace(directory / name)


def _smtp_settings(config) -> dict:
    return {
        "host": config["SMTP_HOST"],
        "port": config["SMTP_PORT"],
        "username": config["SMTP_USERNAME"],
        "password": config["SMTP_PASSWORD"],
        "security": config["SMTP_SECURITY"],
        "sender": config["EMAIL_FROM"],
        "timeout": config["EMAIL_TIMEOUT_SECONDS"],
    }


def _mime(settings: dict, message: Email) -> MimeMessage:
    mime = MimeMessage()
    mime["From"] = settings["sender"]
    mime["To"] = message.to
    mime["Subject"] = message.subject
    mime["Date"] = formatdate(localtime=False)
    mime["Message-ID"] = make_msgid(domain=settings["sender"].rsplit("@", 1)[-1].strip(">"))
    mime.set_content(message.body)
    return mime


def _send_smtp(settings: dict, message: Email) -> None:
    context = ssl.create_default_context()
    if settings["security"] == "ssl":
        server = smtplib.SMTP_SSL(
            settings["host"], settings["port"], timeout=settings["timeout"], context=context
        )
    else:
        server = smtplib.SMTP(settings["host"], settings["port"], timeout=settings["timeout"])
    with server:
        if settings["security"] == "starttls":
            server.starttls(context=context)
        if settings["username"]:
            server.login(settings["username"], settings["password"])
        server.send_message(_mime(settings, message))


def _send_smtp_or_raise(settings: dict, message: Email, logger) -> None:
    try:
        _send_smtp(settings, message)
    except (smtplib.SMTPException, OSError) as error:
        # The error's type only: its text can repeat the recipient's address.
        logger.error("Email could not be sent: %s", type(error).__name__)
        raise EmailUnavailableError("The mail server did not accept the message.") from None


def _send_smtp_logged(settings: dict, message: Email, logger) -> None:
    try:
        _send_smtp_or_raise(settings, message, logger)
    except EmailUnavailableError:
        pass  # Already logged; nobody is waiting for the answer.
