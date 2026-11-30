"""Staff sign-in: email + password, @voushify.com addresses only. No Google/Microsoft sign-in."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from config import settings
from database import transaction
from deps import Staff, current_staff
from security import create_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["Staff auth"])

_DUMMY_HASH = hash_password("not-a-real-password")
BAD_LOGIN = "Incorrect email or password."


def staff_domain_ok(email: str) -> bool:
    email = email.strip().lower()
    return email.count("@") == 1 and email.endswith("@" + settings.staff_email_domain) and len(email) > len(settings.staff_email_domain) + 1


class LoginBody(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(body: LoginBody):
    if not staff_domain_ok(body.email):
        raise HTTPException(status_code=403, detail=f"Only @{settings.staff_email_domain} staff accounts can sign in.")
    with transaction() as conn:
        row = conn.execute("SELECT id, password_hash FROM staff WHERE lower(email) = lower(%s) AND is_active",
                           (body.email.strip(),)).fetchone()
    if not row or not verify_password(body.password, row["password_hash"]):
        if not row:
            verify_password(body.password, _DUMMY_HASH)  # same timing for unknown emails
        raise HTTPException(status_code=401, detail=BAD_LOGIN)
    from deps import load_staff

    staff = load_staff(row["id"])
    token, lifetime = create_token("staff", str(row["id"]), settings.staff_session_minutes)
    return {"access_token": token, "token_type": "bearer", "expires_in": lifetime, "staff": staff.as_dict()}


@router.get("/me")
def me(staff: Staff = Depends(current_staff)):
    return staff.as_dict()


class PasswordBody(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=10, max_length=200)


@router.post("/password", status_code=204)
def change_password(body: PasswordBody, staff: Staff = Depends(current_staff)):
    with transaction() as conn:
        row = conn.execute("SELECT password_hash FROM staff WHERE id = %s", (staff.id,)).fetchone()
        if not verify_password(body.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Your current password is not right.")
        conn.execute("UPDATE staff SET password_hash = %s, updated_at = now() WHERE id = %s",
                     (hash_password(body.new_password), staff.id))
