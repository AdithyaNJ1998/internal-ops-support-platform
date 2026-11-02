"""Login and the signed-in user (S0)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from auth import CurrentUser, get_current_user, load_user
from database import transaction
from security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["Auth"])

_DUMMY_HASH = hash_password("not-a-real-password")

# One message for every failure, so the response never says whether an email exists.
BAD_LOGIN = "Incorrect email or password."


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginBody):
    with transaction() as conn:
        row = conn.execute(
            "SELECT id, hashed_password FROM users WHERE lower(email) = lower(%s) AND is_active", (body.email.strip(),)
        ).fetchone()
        # Hash even when the email is unknown, so the response time does not reveal which emails exist.
        if not row or not verify_password(body.password, row["hashed_password"]):
            if not row:
                verify_password(body.password, _DUMMY_HASH)
            raise HTTPException(status_code=401, detail=BAD_LOGIN)

    user = load_user(row["id"])
    if user is None or (user.is_staff and user.role is None):
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    token, lifetime = create_access_token(user.id)
    return {"access_token": token, "token_type": "bearer", "expires_in": lifetime, "user": user.as_dict()}


@router.get("/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return user.as_dict()
