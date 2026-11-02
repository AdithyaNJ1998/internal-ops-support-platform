"""Create or upgrade the database schema and load the seed data.

    python scripts/setup_db.py                 schema, reference data and demo data
    python scripts/setup_db.py --no-demo       schema and reference data only
    python scripts/setup_db.py --reset         DROP everything first (local development only)

It reads the same DB_* settings as the app (.env). Files in db/ run in order, each in its own
transaction. Re-running is safe: nothing is dropped unless you pass --reset.
Demo users get the password from DEMO_PASSWORD, and only when ENV=dev.
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from config import settings  # noqa: E402
from security import hash_password  # noqa: E402

DB_DIR = ROOT / "db"
STEPS = ["001_schema.sql", "002_plan_basic.sql", "003_seed.sql"]
DEMO_STEP = "004_demo_data.sql"
DEFAULT_DEMO_PASSWORD = "OpsDemo-Pass-1!"
# The people created by 004_demo_data.sql. Only these ever receive the demo password.
DEMO_EMAILS = (
    "alex@example.com", "sam@example.com", "chris@example.com", "morgan@example.com",
    "jordan@example.com", "taylor@example.com", "priya@email.com", "dan.k@email.com",
    "mei.l@email.com", "omar.r@email.com", "lena.b@email.com", "nina.t@email.com",
    "ravi.m@email.com", "priya.old@email.com",
)


def run_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text())
    print(f"applied {path.name}")


def set_demo_passwords(conn: psycopg.Connection, password: str, hashed: str | None = None) -> int:
    """Give each demo user who has no password yet the demo password. Dev only.

    Only the demo emails are touched and only while hashed_password is NULL, so a password that was
    changed later, and any real user added later, is never overwritten on a restart."""
    rows = conn.execute(
        "SELECT id FROM users WHERE hashed_password IS NULL AND lower(email) = ANY(%s)",
        (list(DEMO_EMAILS),),
    ).fetchall()
    for (uid,) in rows:
        conn.execute(
            "UPDATE users SET hashed_password = %s, password_changed_at = now() WHERE id = %s",
            (hashed or hash_password(password), uid),
        )
    return len(rows)


def apply_all(conn: psycopg.Connection, *, demo: bool = True, reset: bool = False, password: str | None = None) -> None:
    if reset:
        run_file(conn, DB_DIR / "reset_dev.sql")
    for name in STEPS:
        run_file(conn, DB_DIR / name)
    if demo:
        run_file(conn, DB_DIR / DEMO_STEP)
        if settings.env == "dev":
            password = password or os.getenv("DEMO_PASSWORD")
            if not password and settings.database_url:
                # A hosted database must never fall back to the public default password.
                print("DEMO_PASSWORD is not set and DATABASE_URL is in use, so no demo passwords were set")
            else:
                n = set_demo_passwords(conn, password or DEFAULT_DEMO_PASSWORD)
                print(f"set the demo password on {n} user(s)")
        else:
            print("ENV is not dev, so no demo passwords were set")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-demo", action="store_true", help="skip the demo people, endorsements and tickets")
    parser.add_argument("--reset", action="store_true", help="DROP all support tables first (local development only)")
    args = parser.parse_args()
    if args.reset and settings.env != "dev":
        print("Refusing to reset: ENV is not dev.")
        return 1
    if not settings.conninfo():
        print("No database settings found. Copy .env.example to .env first.")
        return 1
    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        apply_all(conn, demo=not args.no_demo, reset=args.reset)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
