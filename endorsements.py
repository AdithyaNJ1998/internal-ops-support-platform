"""Endorsement reads with the privacy rule applied on the server.

Public endorsements are always visible to staff. Network and restricted endorsements are visible only when
the customer allowed it on the ticket (endorsement_access_granted) or the role has viewPrivateEndorsements
(Super Admin). A hidden endorsement is returned without the sender or relationship, so the private
details never leave the server.
"""


def endorsement_list(conn, customer_id: int, *, allowed_private: bool) -> list[dict]:
    rows = conn.execute(
        "SELECT id, from_name, relationship, visibility FROM endorsements WHERE user_id = %s ORDER BY id",
        (customer_id,),
    ).fetchall()
    out = []
    for r in rows:
        hidden = r["visibility"] != "public" and not allowed_private
        out.append({
            "id": r["id"],
            "visibility": r["visibility"],
            "hidden": hidden,
            "from": None if hidden else r["from_name"],
            "relationship": None if hidden else r["relationship"],
        })
    return out


def endorsement_summary(received: int, pending: int) -> str:
    return f"{received} received \u00b7 {pending} pending"
