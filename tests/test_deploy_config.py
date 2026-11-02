"""Deployment settings: the connection string scheme and the demo password guard."""
import psycopg

from config import _normalize_database_url, settings
from scripts import setup_db


def test_postgres_scheme_is_rewritten():
    assert _normalize_database_url("postgres://u:p@h:5432/d") == "postgresql://u:p@h:5432/d"


def test_postgresql_scheme_and_empty_values_are_left_alone():
    assert _normalize_database_url("postgresql://u:p@h/d?sslmode=require") == "postgresql://u:p@h/d?sslmode=require"
    assert _normalize_database_url("") is None
    assert _normalize_database_url(None) is None


def test_demo_password_only_touches_demo_users_without_a_password(test_db, fresh_data):
    # A plain tuple-row connection, like the one setup_db.py uses.
    with psycopg.connect(settings.conninfo(), autocommit=True) as db:
        _check_demo_passwords(db)


def _check_demo_passwords(db):
    db.execute("UPDATE users SET hashed_password = NULL")
    db.execute(
        "INSERT INTO users (email, is_active, handle, is_staff, display_name, plan_tier, subscription_status) "
        "VALUES ('real.person@example.com', TRUE, 'realperson', FALSE, 'Real Person', 'free', 'none')"
    )
    n = setup_db.set_demo_passwords(db, "x", hashed="hash-value")
    assert n == len(setup_db.DEMO_EMAILS)
    row = db.execute("SELECT hashed_password FROM users WHERE email = 'real.person@example.com'").fetchone()
    assert row[0] is None
    assert setup_db.set_demo_passwords(db, "x", hashed="other") == 0
