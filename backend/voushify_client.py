"""VoushifyClient: the only way this backend reads or changes customer data.

Customer profiles, voushes, plans and consent answers stay in Voushify. We fetch them through the
Voushify ops API on demand and never store copies (apart from the ticket's own contact fields).

- VOUSHIFY_API_BASE_URL ends in /api for the real ops API (for example https://host/api).
  This client appends /ops/v1, so calls go to /api/ops/v1. Do not put /ops/v1 in the base URL.
  VOUSHIFY_API_BASE_URL=inprocess calls the bundled mock (mock_voushify/app.py) in this process.
- One API key per environment (VOUSHIFY_API_KEY). It goes on every call (header X-Ops-Api-Key).
  Server to server only: no route ever returns it, and the browser never calls Voushify.
- Changing calls send X-Acting-Staff-Email and the same address in the body as acting_staff_email.
  The address must be @voushify.com. The real API rejects the call when the two do not match.
- User ids are integers on the live API. Numeric ids are sent as JSON integers, and 1001 / u_1001
  are the same person. Responses are normalised to text so the rest of the app never compares
  str with int.
- Errors: 400/401/403/404/422/429 and 5xx become VoushifyError with the API's {"detail"} text.
  A 404 on /reported-voushes means that endpoint is not available yet, not an empty queue.
  429 is retried once after Retry-After (capped by VOUSHIFY_MAX_RETRY_AFTER).
- Lists are paged: {items, total, page, page_size}. iter_all() walks every page.
"""
import logging
import time
from typing import Any, Iterator

import httpx

from config import settings
from normalize import USER_ID_KEYS, normalize_tree, path_user_id, wire_user_id

logger = logging.getLogger("voushify.client")

API_PREFIX = "/ops/v1"
# The live API does not have every route yet. A 404 here is "not built", not "zero rows".
REPORTED_VOUSHES_UNAVAILABLE = "Reported voushes are not available from Voushify yet."

FRIENDLY = {
    400: "Voushify rejected the request.",
    401: "Voushify did not accept our API key.",
    403: "Voushify refused this action.",
    404: "Voushify could not find that record.",
    422: "Voushify could not process the request.",
    429: "Voushify is busy. Please try again in a moment.",
}


class VoushifyError(Exception):
    def __init__(self, status: int, detail: str, retry_after: float | None = None):
        super().__init__(f"Voushify API {status}: {detail}")
        self.status = status
        self.detail = detail
        self.retry_after = retry_after


def _retry_after(resp: httpx.Response) -> float | None:
    raw = resp.headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        return None


def _with_wire_user_ids(payload: dict | None) -> dict | None:
    if not payload:
        return payload
    out = dict(payload)
    for key in USER_ID_KEYS:
        if key in out and out[key] is not None and not isinstance(out[key], (dict, list)):
            out[key] = wire_user_id(out[key])
    return out


class VoushifyClient:
    def __init__(self, base_url: str, api_key: str, *, http: httpx.Client | None = None,
                 timeout: float = 10.0, max_retry_after: float = 5.0, sleep=time.sleep):
        self.api_key = api_key
        self.max_retry_after = max_retry_after
        self._sleep = sleep
        base = base_url.rstrip("/")
        # Real ops base URLs are https and must end in /api. Tests and the in-process mock use other hosts.
        if base.startswith("https://") and not base.endswith("/api"):
            logger.warning(
                "VOUSHIFY_API_BASE_URL should end in /api (this client appends /ops/v1). Got %s", base)
        self.http = http or httpx.Client(base_url=base, timeout=timeout)

    # ---- transport -----------------------------------------------------------------------
    def _request(self, method: str, path: str, *, staff_email: str | None = None,
                 params: dict | None = None, json: dict | None = None) -> Any:
        headers = {"X-Ops-Api-Key": self.api_key, "Accept": "application/json"}
        body = _with_wire_user_ids(json)
        if method != "GET":
            if not staff_email:
                raise ValueError("Changing calls to Voushify need the acting staff email.")
            staff_email = staff_email.strip()
            headers["X-Acting-Staff-Email"] = staff_email
            if body is not None:
                # The live API requires the header to match the body address.
                if "acting_staff_email" in body and str(body["acting_staff_email"]).strip() != staff_email:
                    raise ValueError("acting_staff_email must match the X-Acting-Staff-Email header.")
                body["acting_staff_email"] = staff_email
        url = API_PREFIX + path
        for attempt in (1, 2):
            try:
                resp = self.http.request(method, url, headers=headers, params=params, json=body)
            except httpx.HTTPError as exc:
                logger.warning("Voushify API unreachable: %s", exc)
                raise VoushifyError(503, "Voushify is not reachable right now.") from exc
            if resp.status_code == 429 and attempt == 1:
                wait = _retry_after(resp)
                if wait is not None and wait <= self.max_retry_after:
                    self._sleep(wait)
                    continue
            break
        if resp.status_code >= 400:
            detail = None
            try:
                body = resp.json()
                if isinstance(body, dict) and isinstance(body.get("detail"), str):
                    detail = body["detail"]
            except ValueError:
                pass
            status = resp.status_code
            if status == 404 and "reported-voushes" in path and not path.rstrip("/").endswith("/resolve"):
                detail = REPORTED_VOUSHES_UNAVAILABLE
            raise VoushifyError(status, detail or FRIENDLY.get(status, "Voushify had a problem."),
                                _retry_after(resp) if status == 429 else None)
        if resp.status_code == 204 or not resp.content:
            return None
        return normalize_tree(resp.json())

    def _page(self, path: str, page: int = 1, page_size: int = 20, **params) -> dict:
        data = self._request("GET", path, params={**params, "page": page, "page_size": page_size})
        return {"items": data.get("items", []), "total": data.get("total", 0),
                "page": data.get("page", page), "page_size": data.get("page_size", page_size)}

    def iter_all(self, path: str, page_size: int = 100, max_pages: int = 50, **params) -> Iterator[dict]:
        for page in range(1, max_pages + 1):
            data = self._page(path, page, page_size, **params)
            yield from data["items"]
            if page * page_size >= data["total"] or not data["items"]:
                return

    # ---- reads ---------------------------------------------------------------------------
    def get_user(self, user_id: str) -> dict:
        return self._request("GET", f"/users/{path_user_id(user_id)}")

    def list_users(self, q: str | None = None, page: int = 1, page_size: int = 20) -> dict:
        # The Voushify ops API searches customers with ?email=, not ?q= (Al Amin).
        # `q` is still the staff search box text; the mock matches email, name, handle and id.
        params = {"email": q.strip()} if q and q.strip() else {}
        return self._page("/users", page, page_size, **params)

    def list_user_voushes(self, user_id: str, ticket_reference: str) -> list[dict]:
        # Voushify applies the visibility rule: text, author and attachments only come back when allowed.
        return list(self.iter_all(f"/users/{path_user_id(user_id)}/voushes", ticket_reference=ticket_reference))

    def get_voush_attachment(self, voush_id: str, attachment_id: str, ticket_reference: str | None) -> httpx.Response:
        params = {"ticket_reference": ticket_reference} if ticket_reference else None
        headers = {"X-Ops-Api-Key": self.api_key}
        try:
            resp = self.http.get(f"{API_PREFIX}/voushes/{voush_id}/attachments/{attachment_id}",
                                 params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise VoushifyError(503, "Voushify is not reachable right now.") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail")
            except ValueError:
                detail = None
            raise VoushifyError(resp.status_code, detail or FRIENDLY.get(resp.status_code, "Voushify had a problem."),
                                _retry_after(resp) if resp.status_code == 429 else None)
        return resp

    def list_reported_voushes(self, page: int = 1, page_size: int = 20) -> dict:
        return self._page("/reported-voushes", page, page_size)

    def user_metrics(self, date_from, date_to) -> dict:
        """Company figures (users, plans, revenue, activity) for the admin Home report. Totals and per-day
        counts only, never customer records."""
        return self._request("GET", "/metrics/users", params={"date_from": str(date_from), "date_to": str(date_to)})

    def get_consent_request(self, consent_id: str) -> dict:
        return self._request("GET", f"/consent-requests/{consent_id}")

    def verify_handoff(self, token: str) -> dict:
        # POST because the token must not sit in URLs or logs; it changes nothing on behalf of staff.
        headers = {"X-Ops-Api-Key": self.api_key}
        try:
            resp = self.http.post(API_PREFIX + "/handoff/verify", json={"token": token}, headers=headers)
        except httpx.HTTPError as exc:
            raise VoushifyError(503, "Voushify is not reachable right now.") from exc
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail")
            except ValueError:
                detail = None
            raise VoushifyError(resp.status_code, detail or FRIENDLY.get(resp.status_code, "Voushify had a problem."))
        return normalize_tree(resp.json())

    # ---- changes (always with the acting staff email) -----------------------------------
    def resolve_reported_voush(self, voush_id: str, *, action: str, staff_email: str,
                               note: str | None = None) -> dict:
        # The live API's take-down action is remove. hide was an older name and is not sent.
        if action == "hide":
            action = "remove"
        return self._request("POST", f"/reported-voushes/{voush_id}/resolve", staff_email=staff_email,
                             json={"action": action, "acting_staff_email": staff_email, "note": note})

    def merge_users(self, *, keep_user_id: str, merge_user_id: str, staff_email: str, reason: str) -> dict:
        return self._request("POST", "/users/merge", staff_email=staff_email,
                             json={"keep_user_id": keep_user_id, "merge_user_id": merge_user_id,
                                   "acting_staff_email": staff_email, "reason": reason})

    def set_account_status(self, user_id: str, *, account_status: str, staff_email: str, reason: str) -> dict:
        return self._request("POST", f"/users/{path_user_id(user_id)}/status", staff_email=staff_email,
                             json={"account_status": account_status, "acting_staff_email": staff_email,
                                   "reason": reason})

    def user_action(self, user_id: str, action: str, *, staff_email: str, reason: str, **extra) -> dict:
        """Small account fixes: password-reset, email, plan, verify, refunds (see the mock for each)."""
        return self._request("POST", f"/users/{path_user_id(user_id)}/{action}", staff_email=staff_email,
                             json={"acting_staff_email": staff_email, "reason": reason, **extra})

    def create_consent_request(self, *, user_id: str, ticket_reference: str, staff_email: str,
                               message: str | None = None) -> dict:
        return self._request("POST", "/consent-requests", staff_email=staff_email,
                             json={"user_id": user_id, "ticket_reference": ticket_reference,
                                   "acting_staff_email": staff_email, "message": message})

    def close_consent_request(self, consent_id: str, *, staff_email: str) -> dict:
        """Close a consent request that is still waiting, for example because the ticket was resolved."""
        return self._request("POST", f"/consent-requests/{consent_id}/close", staff_email=staff_email,
                             json={"acting_staff_email": staff_email})


_client: VoushifyClient | None = None


def build_client() -> VoushifyClient:
    base = settings.voushify_api_base_url
    if base == "inprocess":
        if settings.env == "production":
            raise RuntimeError("VOUSHIFY_API_BASE_URL=inprocess (the mock) is not allowed in production.")
        import os

        from fastapi.testclient import TestClient

        from mock_voushify.app import app as mock_app

        key = settings.voushify_api_key or "dev-mock-key"
        os.environ.setdefault("MOCK_VOUSHIFY_API_KEY", key)
        return VoushifyClient("http://mock-voushify", key, http=TestClient(mock_app, base_url="http://mock-voushify"))
    if not settings.voushify_api_key:
        raise RuntimeError("VOUSHIFY_API_KEY is not set.")
    return VoushifyClient(base, settings.voushify_api_key, timeout=settings.voushify_api_timeout,
                          max_retry_after=settings.voushify_max_retry_after)


def get_voushify() -> VoushifyClient:
    """FastAPI dependency (tests override it)."""
    global _client
    if _client is None:
        _client = build_client()
    return _client


def reset_client() -> None:
    global _client
    _client = None
