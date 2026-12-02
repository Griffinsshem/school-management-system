"""Schemas for the authentication endpoints."""

import uuid

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth.passwords import MAX_PASSWORD_LENGTH
from app.models.user import MAX_EMAIL_LENGTH, normalize_email, validate_email

MAX_TOKEN_LENGTH = 128


class LoginRequest(BaseModel):
    # Unknown fields are refused rather than silently ignored.
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_EMAIL_LENGTH)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class PasswordResetRequest(BaseModel):
    """Ask for a password reset link."""

    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=1, max_length=MAX_EMAIL_LENGTH + 10)

    @field_validator("email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        value = normalize_email(value)
        validate_email(value)  # EmailFormatError is a ValueError: reported as a 422.
        return value


class PasswordResetConfirmRequest(BaseModel):
    """Choose a new password with the token from a reset link."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, max_length=MAX_TOKEN_LENGTH)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH)


class UserOut(BaseModel):
    """The fields of a user that the API may return. Never the password hash."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    is_platform_admin: bool
