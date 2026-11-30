"""Password hashing (argon2) and signed session tokens (JWT, HS256).

Two kinds of token, never interchangeable:
  typ=staff     sub = staff id                (ops dashboard)
  typ=customer  sub = Voushify user id         (customer ticket pages, made by the handoff)
"""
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


def create_token(typ: str, sub: str, minutes: int, **claims) -> tuple[str, int]:
    now = int(time.time())
    lifetime = minutes * 60
    payload = {"typ": typ, "sub": str(sub), "iat": now, "exp": now + lifetime, **claims}
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM), lifetime


def decode_token(token: str, typ: str) -> dict | None:
    try:
        data = jwt.decode(token, _secret(), algorithms=[ALGORITHM], options={"require": ["exp", "sub", "typ"]})
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == typ else None
