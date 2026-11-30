"""Create the admin-portal tables and (optionally) the example staff and demo tickets.

    python scripts/setup_db.py              schema + example staff + demo tickets
    python scripts/setup_db.py --no-demo    schema only (production)
    python scripts/setup_db.py --reset      DROP the admin-portal tables first (ENV=dev only)
    python scripts/setup_db.py --create-superadmin you@voushify.com "Your Name"
                                            make the first real Super Admin (asks for a password)

Example staff get the password in DEMO_PASSWORD (default Voushify-Demo-1!), only when ENV is not production.
Re-running is safe: nothing is dropped unless --reset.
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from config import settings  # noqa: E402
from security import hash_password  # noqa: E402

DB_DIR = ROOT / "db"
SCHEMA = "001_schema.sql"
DEMO_STEPS = ["002_seed_staff.sql", "003_demo_tickets.sql"]
DEMO_PACK = "012_demo_ticket_pack.sql"  # ~40 extra tickets covering every case (dev demo data)
DEMO_EXTRA = ["demo_nov3_approvals.sql"]  # approval flow examples (Nov 3); not numbered, so not a migration
# Every other numbered file in db/ is a migration, run in number order. To change the database, add the
# next number (e.g. db/014_something.sql), written so it is safe to run again (IF NOT EXISTS etc.).
MIGRATIONS = sorted(p.name for p in DB_DIR.glob("[0-9][0-9][0-9]_*.sql")
                    if p.name not in (SCHEMA, DEMO_PACK, *DEMO_STEPS))


def apply_all(conn, *, demo: bool = True, reset: bool = False, password: str | None = None, pack: bool = True) -> None:
    if reset:
        conn.execute((DB_DIR / "reset_dev.sql").read_text())
    conn.execute((DB_DIR / SCHEMA).read_text())
    for step in MIGRATIONS:
        conn.execute((DB_DIR / step).read_text())
    if demo:
        for step in DEMO_STEPS:
            conn.execute((DB_DIR / step).read_text())
        if pack:
            conn.execute((DB_DIR / DEMO_PACK).read_text())
            for step in DEMO_EXTRA:
                conn.execute((DB_DIR / step).read_text())
        if settings.env != "production":  # dev laptops and the shared staging demo
            conn.execute("UPDATE staff SET password_hash = %s WHERE password_hash = 'unset'",
                         (hash_password(password or os.getenv("DEMO_PASSWORD", "Voushify-Demo-1!")),))


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--no-demo", action="store_true")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--create-superadmin", nargs=2, metavar=("EMAIL", "NAME"))
    a = p.parse_args()
    if a.reset and settings.env != "dev":
        print("Refusing to reset: ENV is not dev.")
        return 1
    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        if a.create_superadmin:
            email, name = a.create_superadmin
            if not email.lower().endswith("@" + settings.staff_email_domain):
                print(f"Staff emails must end in @{settings.staff_email_domain}")
                return 1
            pw = os.getenv("SUPERADMIN_PASSWORD") or getpass.getpass("Password (10+ characters): ")
            if len(pw) < 10:
                print("Password too short.")
                return 1
            conn.execute((DB_DIR / SCHEMA).read_text())
            for step in MIGRATIONS:
                conn.execute((DB_DIR / step).read_text())
            conn.execute("INSERT INTO staff (email, name, role, password_hash) VALUES (lower(%s),%s,'superadmin',%s)",
                         (email, name, hash_password(pw)))
            print(f"created Super Admin {email}")
            return 0
        apply_all(conn, demo=not a.no_demo, reset=a.reset)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
