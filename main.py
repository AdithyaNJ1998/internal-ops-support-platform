import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from config import settings
from database import close_pool, init_pool
from routes.admin import router as admin_router
from routes.attachments import customer_router as customer_attachments_router
from routes.attachments import staff_router as staff_attachments_router
from routes.auth import router as auth_router
from routes.customers import router as customers_router
from routes.staff_customers import router as staff_customers_router
from routes.staff_reports import router as staff_reports_router
from routes.staff_tickets import router as staff_tickets_router
from routes.ticket_categories import router as ticket_categories_router

logger = logging.getLogger("internal-ops")


@asynccontextmanager
async def lifespan(_: FastAPI):
    if not settings.jwt_secret:
        raise RuntimeError("JWT_SECRET is not set. Copy .env.example to .env and set it.")
    init_pool()
    yield
    close_pool()


app = FastAPI(title="Internal Ops Support Platform API", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Every error leaves the API as {"detail": "a plain sentence"}.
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


@app.get("/")
def home():
    return {"message": "Backend is working!"}


@app.get("/api/health")
def health():
    return {"status": "ok"}


app.include_router(auth_router)
app.include_router(ticket_categories_router)
app.include_router(customers_router)
app.include_router(customer_attachments_router)
app.include_router(staff_tickets_router)
app.include_router(staff_attachments_router)
app.include_router(staff_customers_router)
app.include_router(staff_reports_router)
app.include_router(admin_router)

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
