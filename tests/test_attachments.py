import io
from pathlib import Path

from config import settings
from tests.conftest import ALEX, DAN, JORDAN, MORGAN, PRIYA, SAM, new_ticket

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
PDF = b"%PDF-1.4\n" + b"x" * 40


def up(api, who, url, name="shot.png", data=PNG, **fields):
    return api.client.post(url, headers=api.headers(who), files={"file": (name, io.BytesIO(data))}, data=fields)


def test_customer_uploads_and_downloads_on_own_ticket(api, db):
    t = new_ticket(api)
    r = up(api, PRIYA, f"/api/tickets/{t['id']}/attachments")
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["filename"] == "shot.png" and a["mime_type"] == "image/png" and a["size_bytes"] == len(PNG)
    d = api.get(PRIYA, f"/api/tickets/{t['id']}").json()
    assert [x["filename"] for x in d["attachments"]] == ["shot.png"]
    dl = api.get(PRIYA, f"/api/tickets/{t['id']}/attachments/{a['id']}")
    assert dl.status_code == 200 and dl.content == PNG
    assert dl.headers["content-type"] == "image/png"
    assert "attachment" in dl.headers["content-disposition"] and dl.headers["x-content-type-options"] == "nosniff"
    # metadata in the database, file on disk under a random key, not the file name
    row = db.execute("SELECT storage_key, original_filename FROM ticket_attachments WHERE id = %s", (a["id"],)).fetchone()
    assert "shot" not in row["storage_key"] and (Path(settings.upload_dir) / row["storage_key"]).read_bytes() == PNG
    # staff can open it and see it in the queue row
    assert api.get(ALEX, f"/api/staff/tickets/{t['id']}/attachments/{a['id']}").content == PNG
    assert api.get(ALEX, f"/api/staff/tickets/{t['id']}").json()["attachments"][0]["filename"] == "shot.png"
    # the upload is logged for staff, not shown to the customer
    assert any("Attachment added: shot.png." in m["body"] for m in api.get(ALEX, f"/api/staff/tickets/{t['id']}").json()["messages"])
    assert not any("Attachment added" in m["body"] for m in d["messages"])


def test_other_customers_cannot_download_or_upload(api):
    t = new_ticket(api)
    a = up(api, PRIYA, f"/api/tickets/{t['id']}/attachments").json()
    assert api.get(DAN, f"/api/tickets/{t['id']}/attachments/{a['id']}").status_code == 404
    assert up(api, DAN, f"/api/tickets/{t['id']}/attachments").status_code == 404
    assert api.get(PRIYA, f"/api/tickets/{t['id']}/attachments/99999").status_code == 404
    # an attachment id from another ticket does not work through this ticket
    t2 = new_ticket(api)
    assert api.get(PRIYA, f"/api/tickets/{t2['id']}/attachments/{a['id']}").status_code == 404


def test_type_size_and_content_checks(api):
    t = new_ticket(api)
    url = f"/api/tickets/{t['id']}/attachments"
    assert up(api, PRIYA, url, "malware.exe", b"MZ" + b"0" * 20).status_code == 415
    assert up(api, PRIYA, url, "page.html", b"<script>alert(1)</script>").status_code == 415
    assert up(api, PRIYA, url, "pic.svg", b"<svg onload=alert(1)>").status_code == 415
    assert up(api, PRIYA, url, "noext", b"hello").status_code == 415
    assert up(api, PRIYA, url, "fake.png", b"this is not a png").status_code == 415  # content must match
    assert up(api, PRIYA, url, "empty.txt", b"").status_code == 422
    assert up(api, PRIYA, url, "bin.txt", b"abc\x00def").status_code == 415
    big = up(api, PRIYA, url, "big.pdf", PDF + b"0" * (settings.max_upload_bytes + 1))
    assert big.status_code == 413 and "too large" in big.json()["detail"]
    assert up(api, PRIYA, url, "ok.pdf", PDF).status_code == 201
    assert up(api, PRIYA, url, "notes.txt", "naïve café".encode()).status_code == 201
    assert up(api, PRIYA, url, "data.csv", b"a,b\n1,2\n").status_code == 201


def test_path_tricks_in_file_names_are_neutralised(api, db):
    t = new_ticket(api)
    r = up(api, PRIYA, f"/api/tickets/{t['id']}/attachments", "../../etc/passwd.txt", b"hello")
    assert r.status_code == 201 and r.json()["filename"] == "passwd.txt"
    key = db.execute("SELECT storage_key FROM ticket_attachments").fetchone()["storage_key"]
    assert ".." not in key and (Path(settings.upload_dir) / key).is_file()


def test_attachment_count_limit_and_finished_tickets(api):
    t = new_ticket(api)
    url = f"/api/tickets/{t['id']}/attachments"
    for i in range(settings.max_attachments_per_ticket):
        assert up(api, PRIYA, url, f"f{i}.txt", b"x").status_code == 201
    assert up(api, PRIYA, url, "one-more.txt", b"x").status_code == 409
    assert up(api, PRIYA, "/api/tickets/OPS-0987/attachments").status_code == 409  # resolved ticket


def test_staff_upload_follows_ownership_rule_and_private_by_default(api):
    ref = "OPS-1042"  # owned by Alex
    assert up(api, SAM, f"/api/staff/tickets/{ref}/attachments").status_code == 403
    assert up(api, JORDAN, f"/api/staff/tickets/{ref}/attachments").status_code == 403
    r = up(api, ALEX, f"/api/staff/tickets/{ref}/attachments", "internal.pdf", PDF)
    assert r.status_code == 201 and r.json()["visible_to_customer"] is False
    shared = up(api, MORGAN, f"/api/staff/tickets/{ref}/attachments", "guide.pdf", PDF, visible_to_customer="true").json()
    cust = api.get(PRIYA, f"/api/tickets/{ref}").json()
    assert [a["filename"] for a in cust["attachments"]] == ["guide.pdf"]
    assert api.get(PRIYA, f"/api/tickets/{ref}/attachments/{r.json()['id']}").status_code == 404
    assert api.get(PRIYA, f"/api/tickets/{ref}/attachments/{shared['id']}").status_code == 200
    staff = api.get(JORDAN, f"/api/staff/tickets/{ref}").json()
    assert {a["filename"] for a in staff["attachments"]} == {"internal.pdf", "guide.pdf"}
    assert api.get(JORDAN, f"/api/staff/tickets/{ref}/attachments/{r.json()['id']}").status_code == 200  # read only access is enough


def test_staff_cannot_use_customer_attachment_routes_and_vice_versa(api):
    t = new_ticket(api)
    assert up(api, ALEX, f"/api/tickets/{t['id']}/attachments").status_code == 403
    assert up(api, PRIYA, f"/api/staff/tickets/{t['id']}/attachments").status_code == 403
    assert api.client.get(f"/api/tickets/{t['id']}/attachments/1").status_code == 401
