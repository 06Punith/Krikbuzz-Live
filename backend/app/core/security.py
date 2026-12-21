from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash

from app.core.config import get_settings

_password_hash = PasswordHash.recommended()

# Common choices are rejected only when they are also short/simple; the policy is
# deliberately usable for competition judges while still meaningful.
_COMMON_PASSWORDS = {
    "password",
    "password1",
    "password123",
    "12345678",
    "123456789",
    "qwerty123",
    "letmein1",
    "admin123",
    "welcome1",
    "iloveyou1",
}


class TokenError(Exception):
    """Raised when an access token is missing, malformed, expired or forged."""


@dataclass(frozen=True)
class TokenPayload:
    user_id: uuid.UUID
    role: str
    jti: str
    issued_at: datetime
    expires_at: datetime


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hash.verify(password, password_hash)
    except Exception:
        # Malformed hashes must never authenticate a user.
        return False


def password_policy_error(password: str) -> str | None:
    if len(password) < 8:
        return "Password must be at least 8 characters."
    if len(password) > 128:
        return "Password must be at most 128 characters."
    if password.lower() in _COMMON_PASSWORDS:
        return "Password is too common. Choose something less predictable."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None


def create_access_token(
    *, user_id: uuid.UUID, role: str, expires_delta: timedelta | None = None
) -> tuple[str, datetime]:
    settings = get_settings()
    now = datetime.now(UTC)
    expires_at = now + (
        expires_delta
        if expires_delta is not None
        else timedelta(minutes=settings.access_token_expire_minutes)
    )
    payload = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "jti": str(uuid.uuid4()),
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    token = jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_at


def decode_access_token(token: str) -> TokenPayload:
    settings = get_settings()
    try:
        payload = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={
                "require": ["exp", "iat", "sub", "jti", "type", "aud", "iss"],
                "verify_signature": True,
                "verify_exp": True,
                "verify_iat": True,
                "verify_aud": True,
                "verify_iss": True,
            },
        )
        if payload.get("type") != "access":
            raise TokenError("Not an access token.")
        user_id = uuid.UUID(str(payload["sub"]))
        jti = str(payload["jti"])
        if not jti:
            raise TokenError("Token has no identifier.")
        issued_at = datetime.fromtimestamp(int(payload["iat"]), tz=UTC)
        expires_at = datetime.fromtimestamp(int(payload["exp"]), tz=UTC)
    except TokenError:
        raise
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise TokenError("Invalid or expired token.") from exc

    return TokenPayload(
        user_id=user_id,
        role=str(payload.get("role", "fan")),
        jti=jti,
        issued_at=issued_at,
        expires_at=expires_at,
    )
