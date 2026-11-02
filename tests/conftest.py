"""Test setup: a throwaway PostgreSQL database, created for the run and dropped afterwards.

The connection settings come from the same DB_* variables as the app (or .env). The database
user needs permission to create databases. Nothing here ever touches the configured database:
the tests use a new database named internal_ops_test_<random>.
"""
import os
import sys
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config import reload_settings, settings  # noqa: E402

DEMO_PASSWORD = "OpsDemo-Pass-1!"


def _admin_conn():
    kwargs = dict(host=settings.db_host, port=settings.db_port, user=settings.db_user, dbname="postgres", autocommit=True)
    if settings.db_password:
        kwargs["password"] = settings.db_password
    return psycopg.connect(**{k: v for k, v in kwargs.items() if v is not None})


@pytest.fixture(scope="session")
def test_db(tmp_path_factory):
    name = f"internal_ops_test_{uuid.uuid4().hex[:10]}"
    with _admin_conn() as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    os.environ["DB_NAME"] = name
    os.environ.pop("DATABASE_URL", None)
    os.environ["ENV"] = "dev"
    os.environ["DEV_AUTH_ENABLED"] = "false"
    os.environ["JWT_SECRET"] = "test-secret-not-for-real-use-0123456789abcdef"
    os.environ["UPLOAD_DIR"] = str(tmp_path_factory.mktemp("uploads"))
    os.environ["MAX_UPLOAD_BYTES"] = str(1024 * 1024)
    os.environ["MAX_ATTACHMENTS_PER_TICKET"] = "3"
    reload_settings()
    from scripts import setup_db

    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        for step in setup_db.STEPS:
            conn.execute((setup_db.DB_DIR / step).read_text())
    yield name
    from database import close_pool

    close_pool()
    with _admin_conn() as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(scope="session")
def demo_hash():
    from security import hash_password

    return hash_password(DEMO_PASSWORD)


@pytest.fixture(scope="session")
def client(test_db):
    from fastapi.testclient import TestClient

    from main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def fresh_data(test_db, demo_hash):
    """Every test starts from the same reference and demo data."""
    from scripts import setup_db

    settings.dev_auth_enabled = False
    settings.max_upload_bytes = 1024 * 1024
    settings.max_attachments_per_ticket = 3
    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        conn.execute(
            "TRUNCATE admin_audit_log, role_permissions, endorsements, ticket_attachments, ticket_activity, "
            "ticket_messages, tickets, ticket_categories, internal_team_members, internal_roles, users RESTART IDENTITY CASCADE"
        )
        conn.execute((setup_db.DB_DIR / "003_seed.sql").read_text())
        conn.execute((setup_db.DB_DIR / "004_demo_data.sql").read_text())
        conn.execute("UPDATE users SET hashed_password = %s WHERE hashed_password IS NULL", (demo_hash,))
    yield


@pytest.fixture
def db(test_db):
    """A direct connection for arranging data and checking rows."""
    with psycopg.connect(settings.conninfo(), autocommit=True, row_factory=dict_row) as conn:
        yield conn


class Api:
    """Small helper: sign in as a seeded person and call the API."""

    def __init__(self, client, db):
        self.client = client
        self.db = db
        self._tokens: dict[str, str] = {}

    def user_id(self, email: str) -> int:
        return self.db.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()["id"]

    def headers(self, email: str) -> dict:
        if email not in self._tokens:
            from security import create_access_token

            self._tokens[email] = create_access_token(self.user_id(email))[0]
        return {"Authorization": f"Bearer {self._tokens[email]}"}

    def get(self, email, url, **kw):
        return self.client.get(url, headers=self.headers(email), **kw)

    def post(self, email, url, json=None, **kw):
        return self.client.post(url, headers=self.headers(email), json=json, **kw)

    def put(self, email, url, json=None, **kw):
        return self.client.put(url, headers=self.headers(email), json=json, **kw)

    def patch(self, email, url, json=None, **kw):
        return self.client.patch(url, headers=self.headers(email), json=json, **kw)


@pytest.fixture
def api(client, db):
    return Api(client, db)


# Seeded people (see db/004_demo_data.sql)
ALEX = "alex@example.com"      # agent
SAM = "sam@example.com"        # agent
CHRIS = "chris@example.com"    # agent, owns nothing
MORGAN = "morgan@example.com"  # manager
JORDAN = "jordan@example.com"  # admin
TAYLOR = "taylor@example.com"  # super admin
PRIYA = "priya@email.com"       # pro
DAN = "dan.k@email.com"         # pro
MEI = "mei.l@email.com"         # pro
NINA = "nina.t@email.com"       # basic
RAVI = "ravi.m@email.com"       # free
OLD_PRIYA = "priya.old@email.com"  # pro, duplicate account


def new_ticket(api, email=PRIYA, category="Billing", issue_type="Change", subject="Refund please", description="I was charged twice this month.", **extra):
    body = {"category": category, "issue_type": issue_type, "subject": subject, "description": description, **extra}
    r = api.post(email, "/api/tickets", body)
    assert r.status_code == 201, r.text
    return r.json()
