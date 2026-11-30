"""Add the team's shared test staff logins (the "Voushify test logins" Google Doc) to your LOCAL database.

    python scripts/add_doc_logins.py

It asks for the shared password, so no password is stored in this file. Running it again is safe:
an existing account just gets its role and password updated. Only runs when ENV=dev.
"""
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from config import settings  # noqa: E402
from security import hash_password  # noqa: E402

DOC_STAFF = [
    ("taylor@voushify.com", "Taylor", "superadmin"),
    ("jordan@voushify.com", "Jordan", "admin"),
    ("morgan@voushify.com", "Morgan", "manager"),
    ("alex@voushify.com", "Alex", "agent"),
]


def main() -> int:
    if settings.env != "dev":
        print("Refusing: ENV is not dev. This is for local testing only.")
        return 1
    password = os.getenv("DOC_PASSWORD") or getpass.getpass("Shared password from the Google Doc: ")
    if len(password) < 10:
        print("Password too short (10+ characters).")
        return 1
    hashed = hash_password(password)
    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        for email, name, role in DOC_STAFF:
            conn.execute(
                """INSERT INTO staff (email, name, role, password_hash) VALUES (%s, %s, %s, %s)
                   ON CONFLICT ((lower(email))) DO UPDATE
                   SET role = EXCLUDED.role, password_hash = EXCLUDED.password_hash, is_active = true,
                       updated_at = now()""",
                (email, name, role, hashed),
            )
            print(f"ready: {email} ({role})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
