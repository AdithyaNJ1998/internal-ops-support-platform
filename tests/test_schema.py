"""The SQL files: safe to re-run, and they leave the right reference data."""
import psycopg

from config import settings
from scripts import setup_db
from tests.conftest import ALEX, PRIYA, new_ticket


def run(name):
    with psycopg.connect(settings.conninfo(), autocommit=True) as conn:
        conn.execute((setup_db.DB_DIR / name).read_text())


def test_sql_files_can_be_rerun_without_losing_data(api, db):
    t = new_ticket(api)
    before = db.execute("SELECT (SELECT count(*) FROM users) u, (SELECT count(*) FROM tickets) t, (SELECT count(*) FROM role_permissions) p, (SELECT count(*) FROM ticket_categories) c").fetchone()
    for name in setup_db.STEPS + [setup_db.DEMO_STEP]:
        run(name)
        run(name)
    after = db.execute("SELECT (SELECT count(*) FROM users) u, (SELECT count(*) FROM tickets) t, (SELECT count(*) FROM role_permissions) p, (SELECT count(*) FROM ticket_categories) c").fetchone()
    assert before == after
    assert api.get(PRIYA, f"/api/tickets/{t['id']}").status_code == 200


def test_rerunning_seed_does_not_undo_permission_edits(api, db):
    db.execute("DELETE FROM role_permissions WHERE permission = 'reply' AND role_id = (SELECT id FROM internal_roles WHERE name = 'agent')")
    run("003_seed.sql")
    assert api.post(ALEX, "/api/staff/tickets/OPS-1042/messages", {"body": "x", "kind": "public"}).status_code == 403


def test_plan_enum_order_and_basic(db):
    assert [r["e"] for r in db.execute("SELECT unnest(enum_range(NULL::plan_tier))::text AS e").fetchall()] == ["free", "basic", "pro", "premium"]


def test_ticket_reference_format_and_first_new_id(api, db):
    refs = [r["ticket_number"] for r in db.execute("SELECT ticket_number FROM tickets ORDER BY id").fetchall()]
    assert "OPS-0951" in refs and "OPS-1042" in refs
    assert new_ticket(api)["id"] == "OPS-1046"


def test_table_constraints_hold(db):
    import pytest

    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE tickets SET issue_type = 'Refund' WHERE ticket_number = 'OPS-1042'")
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE tickets SET csat_rating = 'meh' WHERE ticket_number = 'OPS-0987'")
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE tickets SET status = 'auto_closed' WHERE ticket_number = 'OPS-1042'")
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("INSERT INTO endorsements (user_id, from_name, visibility) VALUES (1, 'x', 'secret')")


def test_demo_data_matches_frontend_sample(db):
    names = [r["display_name"] for r in db.execute("SELECT display_name FROM users WHERE is_staff ORDER BY id").fetchall()]
    assert names == ["Alex Garcia", "Sam Patel", "Chris Wong", "Morgan Lee", "Jordan Park", "Taylor Reed"]
    assert db.execute("SELECT count(*) AS n FROM tickets").fetchone()["n"] == 15
    assert db.execute("SELECT count(*) AS n FROM ticket_messages WHERE is_internal").fetchone()["n"] == 1
