"""Admin audit log writer. Call it inside the same transaction as the change it records."""
from psycopg.types.json import Jsonb


def write_audit(conn, actor_id: int, action: str, summary: str, *, target_type: str | None = None,
                target_id: str | int | None = None, old: dict | None = None, new: dict | None = None) -> None:
    conn.execute(
        "INSERT INTO admin_audit_log (actor_id, action, target_type, target_id, summary, old_value, new_value) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (actor_id, action, target_type, None if target_id is None else str(target_id), summary,
         Jsonb(old) if old is not None else None, Jsonb(new) if new is not None else None),
    )
