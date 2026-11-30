"""A throwaway PostgreSQL database per run (voushify_test_<random>), dropped afterwards.
Connection settings come from the same DB_* variables as the app (or .env). The Voushify API
is the in-process mock, and email is captured in mailer.OUTBOX (MAIL_HOST empty)."""
import io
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

PASSWORD = "Voushify-Demo-1!"
INBOUND_SECRET = "test-inbound-secret"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _admin_conn():
    kw = dict(host=settings.db_host, port=settings.db_port, user=settings.db_user, dbname="postgres",
              password=settings.db_password, autocommit=True)
    return psycopg.connect(**{k: v for k, v in kw.items() if v is not None})


@pytest.fixture(scope="session")
def test_db(tmp_path_factory):
    name = f"voushify_test_{uuid.uuid4().hex[:10]}"
    with _admin_conn() as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    os.environ.update(DB_NAME=name, ENV="dev", JWT_SECRET="test-secret-not-for-real-use-0123456789abcdef",
                      UPLOAD_DIR=str(tmp_path_factory.mktemp("uploads")), VOUSHIFY_API_BASE_URL="inprocess",
                      VOUSHIFY_API_KEY="dev-mock-key", MOCK_VOUSHIFY_API_KEY="dev-mock-key",
                      INBOUND_EMAIL_SECRET=INBOUND_SECRET, MAIL_HOST="", AUTO_ASSIGN="false",
                      REPORTED_VOUSH_TICKETS="false")  # tests/test_auto_assign.py turns it on
    os.environ.pop("DATABASE_URL", None)
    reload_settings()
    from scripts import setup_db

    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        setup_db.apply_all(conn, demo=False)
    yield name
    from database import close_pool

    close_pool()
    with _admin_conn() as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(scope="session")
def client(test_db):
    from fastapi.testclient import TestClient

    from main import app

    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def fresh(test_db):
    import mailer
    from mock_voushify import app as mock
    from scripts import setup_db

    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        conn.execute("TRUNCATE plan_change_requests, consent_requests, ticket_attachments, ticket_events, ticket_messages, tickets, staff "
                     "RESTART IDENTITY CASCADE")
        conn.execute("ALTER SEQUENCE ticket_reference_seq RESTART WITH 1001")
        conn.execute("DROP TABLE IF EXISTS role_permissions, role_permissions_seeded, ticket_categories, "
                     "ticket_categories_seeded, reda_rest_seeded, nov3_seeded, agent_types_seeded, "
                     "manager_category_permission_seeded, roles CASCADE")
        setup_db.apply_all(conn, demo=True, password=PASSWORD, pack=False)
    import categories
    import permissions
    permissions.invalidate()
    categories.invalidate()
    mailer.OUTBOX.clear()
    mock.CONSENTS.clear()
    for _v in mock.VOUSHES.values():
        _v["hidden"] = False
        _v.pop("report_resolution", None)
    mock.HANDOFFS.clear()
    mock.reset_fix_tool_state()
    yield


@pytest.fixture
def db(test_db):
    with psycopg.connect(settings.conninfo(), autocommit=True, row_factory=dict_row) as conn:
        yield conn


class Api:
    def __init__(self, client):
        self.c = client
        self._tokens: dict[str, str] = {}

    def staff(self, who: str) -> dict:
        email = who if "@" in who else f"{who}@voushify.com"
        if email not in self._tokens:
            r = self.c.post("/api/auth/login", json={"email": email, "password": PASSWORD})
            assert r.status_code == 200, r.text
            self._tokens[email] = r.json()["access_token"]
        return {"Authorization": f"Bearer {self._tokens[email]}"}

    def customer(self, user_id: str = "u_1001") -> dict:
        from mock_voushify.app import _issue_handoff

        r = self.c.post("/api/customer/session", json={"token": _issue_handoff(user_id)})
        assert r.status_code == 200, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    def new_ticket(self, user_id="u_1001", topic="sharing_reports", images=0) -> str:
        files = [("images", (f"shot{i}.png", io.BytesIO(PNG), "image/png")) for i in range(images)]
        r = self.c.post("/api/customer/tickets", headers=self.customer(user_id), files=files or None,
                        data={"topic": topic, "subject": "Help me please", "description": "Something is wrong here."})
        assert r.status_code == 201, r.text
        return r.json()["reference"]


@pytest.fixture
def api(client):
    return Api(client)
