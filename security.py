"""Password hashing (argon2) and signed login tokens (JWT)."""
import time

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from config import settings

_hasher = PasswordHasher()
ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return _hasher.verify(hashed, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def _secret() -> str:
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not set. Copy .env.example to .env and set it.")
    return settings.jwt_secret


def create_access_token(user_id: int) -> tuple[str, int]:
    """Returns the token and its lifetime in seconds."""
    now = int(time.time())
    lifetime = settings.jwt_expire_minutes * 60
    payload = {"sub": str(user_id), "iat": now, "exp": now + lifetime}
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM), lifetime


def decode_access_token(token: str) -> int | None:
    """The user id inside a valid, unexpired token, otherwise None."""
    try:
        data = jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub"]})
        return int(data["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
