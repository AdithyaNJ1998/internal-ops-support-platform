import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import report_tz_name, settings
from database import close_pool, init_pool
from routes.approvals import router as approvals_router
from routes.auth import router as auth_router
from routes.business import router as business_router
from routes.categories import router as categories_router
from routes.customer import router as customer_router
from routes.fix_tools import router as fix_tools_router
from routes.dev_tools import router as dev_tools_router
from routes.performance import router as performance_router
from routes.plan_requests import router as plan_requests_router
from routes.reports import router as reports_router
from routes.ticket_fix_tools import router as ticket_fix_tools_router
from routes.staff_customers import router as staff_customers_router
from routes.inbound import router as inbound_router
from routes.staff_admin import router as staff_admin_router
from routes.staff_tickets import router as staff_tickets_router
from routes.voushes import router as voushes_router

logger = logging.getLogger("voushify")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not set. Copy .env.example to .env and set it.")
    if settings.env == "production" and settings.voushify_api_base_url == "inprocess":
        raise RuntimeError("Set VOUSHIFY_API_BASE_URL to the real Voushify ops API in production.")
    init_pool()
    try:  # tickets left without an owner (demo data, or nobody was free) get one now
        from database import transaction
        from tickets import assign_waiting
        with transaction() as conn:
            n = assign_waiting(conn)
        if n:
            logger.info("Auto-assigned %s waiting tickets", n)
    except Exception:  # noqa: BLE001 - never stop the server over this (e.g. setup_db not run yet)
        logger.exception("Could not auto-assign waiting tickets at startup")
    try:
        _sync_reported()
    except Exception:  # noqa: BLE001
        logger.exception("Could not turn reported voushes into tickets at startup")
    sweeper = asyncio.create_task(_auto_resolve_loop())
    yield
    sweeper.cancel()
    close_pool()


def _auto_resolve_once() -> None:
    from database import transaction
    from tickets import auto_resolve_stale
    with transaction() as conn:
        done = auto_resolve_stale(conn)
    if done:
        logger.info("Auto-resolved %s (no customer reply)", ", ".join(done))


def _expire_approvals() -> None:
    from database import transaction
    from routes.approvals import expire_stale
    with transaction() as conn:
        done = expire_stale(conn)
    if done:
        logger.info("Approval requests expired (nobody answered): %s", done)


def _sync_reported() -> None:
    import reported_tickets
    reported_tickets.sync(force=True)


async def _auto_resolve_loop() -> None:
    """Every 15 minutes, resolve tickets that waited on the customer too long (Reda: 5 days), expire
    approval requests nobody answered, and turn new reported voushes into tickets."""
    while True:
        try:
            await asyncio.to_thread(_auto_resolve_once)
        except Exception:  # noqa: BLE001 - keep the loop alive
            logger.exception("Auto-resolve run failed")
        try:
            await asyncio.to_thread(_expire_approvals)
        except Exception:  # noqa: BLE001
            logger.exception("Approval expiry run failed")
        try:
            await asyncio.to_thread(_sync_reported)
        except Exception:  # noqa: BLE001
            logger.exception("Reported voush sync failed")
        await asyncio.sleep(15 * 60)


app = FastAPI(title="Internal Ops Support Platform API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.cors_origin_regex or None,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    msg = str(first.get("msg", "Invalid request")).removeprefix("Value error, ")
    loc = [str(p) for p in first.get("loc", []) if p not in ("body", "query", "path")]
    if first.get("type") != "value_error" and loc:
        msg = f"{loc[-1]}: {msg}"
    return JSONResponse(status_code=422, content={"detail": msg})


@app.exception_handler(Exception)
async def unexpected_error(_: Request, exc: Exception):
    logger.exception("Unhandled error", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Something went wrong on our side."})


@app.get("/api/health")
def health():
    return {
        "status": "ok",
        "report_timezone": report_tz_name(),
        "mail_enabled": bool(settings.mail_host),
        "auto_resolve_days": settings.auto_resolve_days,
    }


for r in (approvals_router, business_router, auth_router, categories_router, staff_admin_router, staff_tickets_router, voushes_router, staff_customers_router, fix_tools_router, ticket_fix_tools_router, performance_router, reports_router, plan_requests_router, dev_tools_router, customer_router, inbound_router):
    app.include_router(r)


# The mock Voushify (customer sign-in page, consent answers, made-up company figures) served by this
# backend when it uses the in-process mock: http://<backend>/mock-voushify/mock/login. Teammates and the
# shared Render demo then need only this one backend, not a second server on port 8100.
if (settings.voushify_api_base_url == "inprocess" and settings.serve_mock_voushify
        and settings.env != "production"):
    from mock_voushify.app import app as _mock_app

    app.mount("/mock-voushify", _mock_app)
