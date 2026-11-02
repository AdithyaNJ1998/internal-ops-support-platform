"""Ticket attachments: upload and download (customer and staff).

Files go to a local directory (UPLOAD_DIR) under random names. The database keeps the metadata
in ticket_attachments. A file is checked for size, extension and its first bytes before it is
stored. Download follows the same rules as reading the ticket: a customer gets only files on
their own ticket that are shared with them, staff need the ticket permission.
"""
import os
import re
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from auth import CurrentUser, current_customer, require_permission
from config import settings
from database import transaction
from routes.staff_tickets import act_on_ticket
from tickets_core import fetch_ticket, record_activity
from workflow import is_open

customer_router = APIRouter(prefix="/api/tickets", tags=["Attachments"])
staff_router = APIRouter(prefix="/api/staff/tickets", tags=["Attachments"])

# extension -> (mime type, kind of check on the first bytes)
ALLOWED_TYPES = {
    "png": ("image/png", b"\x89PNG\r\n\x1a\n"),
    "jpg": ("image/jpeg", b"\xff\xd8\xff"),
    "jpeg": ("image/jpeg", b"\xff\xd8\xff"),
    "gif": ("image/gif", b"GIF8"),
    "webp": ("image/webp", b"RIFF"),
    "pdf": ("application/pdf", b"%PDF-"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", b"PK"),
    "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK"),
    "txt": ("text/plain", None),
    "csv": ("text/csv", None),
    "log": ("text/plain", None),
}
ALLOWED_LIST = ", ".join(sorted(ALLOWED_TYPES))


def _upload_root() -> Path:
    root = Path(settings.upload_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def clean_filename(name: str | None) -> str:
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip().strip(".")
    return base[:200]


def read_and_check(upload: UploadFile) -> tuple[str, str, bytes]:
    """Returns (clean filename, mime type, content) or raises with a plain message."""
    filename = clean_filename(upload.filename)
    if not filename:
        raise HTTPException(status_code=422, detail="The file needs a name.")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_TYPES:
        raise HTTPException(status_code=415, detail=f"This file type is not allowed. Allowed types: {ALLOWED_LIST}.")
    content = upload.file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        mb = settings.max_upload_bytes / (1024 * 1024)
        raise HTTPException(status_code=413, detail=f"The file is too large. The limit is {mb:g} MB.")
    if not content:
        raise HTTPException(status_code=422, detail="The file is empty.")
    mime, magic = ALLOWED_TYPES[ext]
    if magic is not None and not content.startswith(magic):
        raise HTTPException(status_code=415, detail="The file content does not match its type.")
    if magic is None:
        if b"\x00" in content:
            raise HTTPException(status_code=415, detail="The file content does not match its type.")
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(status_code=415, detail="Text files must be UTF-8.")
    return filename, mime, content


def store_attachment(conn, row: dict, user: CurrentUser, upload: UploadFile, visible_to_customer: bool) -> dict:
    n = conn.execute("SELECT count(*) AS n FROM ticket_attachments WHERE ticket_id = %s", (row["numeric_id"],)).fetchone()["n"]
    if n >= settings.max_attachments_per_ticket:
        raise HTTPException(status_code=409, detail=f"A ticket can have at most {settings.max_attachments_per_ticket} attachments.")
    filename, mime, content = read_and_check(upload)
    key = f"{row['numeric_id']}/{uuid.uuid4().hex}"
    path = _upload_root() / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    try:
        att = conn.execute(
            """
            INSERT INTO ticket_attachments (ticket_id, uploaded_by, original_filename, storage_key, mime_type, size_bytes, visible_to_customer)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            RETURNING id, original_filename AS filename, mime_type, size_bytes, created_at, visible_to_customer
            """,
            (row["numeric_id"], user.id, filename, key, mime, len(content), visible_to_customer),
        ).fetchone()
        record_activity(conn, row["numeric_id"], user.id, "attachment_added", new={"filename": filename})
        conn.execute("UPDATE tickets SET updated_at = now() WHERE id = %s", (row["numeric_id"],))
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return att


def send_file(conn, row: dict, attachment_id: int, *, customer_view: bool) -> FileResponse:
    sql = "SELECT original_filename, storage_key, mime_type FROM ticket_attachments WHERE id = %s AND ticket_id = %s"
    if customer_view:
        sql += " AND visible_to_customer"
    att = conn.execute(sql, (attachment_id, row["numeric_id"])).fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Attachment not found.")
    path = (_upload_root() / att["storage_key"]).resolve()
    if _upload_root() not in path.parents or not path.is_file():
        raise HTTPException(status_code=404, detail="Attachment not found.")
    return FileResponse(
        path,
        media_type=att["mime_type"],
        filename=att["original_filename"],
        content_disposition_type="attachment",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@customer_router.post("/{ref}/attachments", status_code=201)
def customer_upload(ref: str, file: UploadFile = File(...), user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id, lock=True)
        if not is_open(row["status"]):
            raise HTTPException(status_code=409, detail="This ticket is finished. Submit a new request if you still need help.")
        return store_attachment(conn, row, user, file, True)


@customer_router.get("/{ref}/attachments/{attachment_id}")
def customer_download(ref: str, attachment_id: int, user: CurrentUser = Depends(current_customer)):
    with transaction() as conn:
        row = fetch_ticket(conn, ref, customer_id=user.id)
        return send_file(conn, row, attachment_id, customer_view=True)


@staff_router.post("/{ref}/attachments", status_code=201)
def staff_upload(
    ref: str,
    file: UploadFile = File(...),
    visible_to_customer: bool = Form(default=False),
    user: CurrentUser = Depends(require_permission("viewTickets")),
):
    with transaction() as conn:
        row = act_on_ticket(conn, ref, user, "reply")
        return store_attachment(conn, row, user, file, visible_to_customer)


@staff_router.get("/{ref}/attachments/{attachment_id}")
def staff_download(ref: str, attachment_id: int, user: CurrentUser = Depends(require_permission("viewTickets"))):
    with transaction() as conn:
        row = fetch_ticket(conn, ref)
        return send_file(conn, row, attachment_id, customer_view=False)
