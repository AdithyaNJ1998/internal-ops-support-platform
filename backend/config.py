"""Settings read from environment variables (and a local .env file in development)."""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _list(name: str, default: str) -> list[str]:
    return [o.strip() for o in os.getenv(name, default).split(",") if o.strip()]


@dataclass
class Settings:
    env: str = "dev"
    database_url: str | None = None
    db_host: str | None = None
    db_port: str | None = None
    db_name: str | None = None
    db_user: str | None = None
    db_password: str | None = None
    db_pool_min: int = 1
    db_pool_max: int = 10

    jwt_secret: str = ""
    staff_session_minutes: int = 480
    customer_session_minutes: int = 120
    staff_email_domain: str = "voushify.com"
    cors_origins: list[str] = field(default_factory=list)
    # Optional regex matched in addition to cors_origins. The Render blueprint allows Vercel
    # preview and production hostnames (https://*.vercel.app) so the dashboard can call the API.
    cors_origin_regex: str = ""

    upload_dir: str = "./uploads"
    max_upload_bytes: int = 5 * 1024 * 1024
    max_images_per_ticket: int = 3

    # Voushify ops API (server to server; the key never reaches a browser).
    # VOUSHIFY_API_BASE_URL=inprocess runs the bundled mock inside this process (local/tests only).
    # The real value ends in /api. This process appends /ops/v1, so calls go to /api/ops/v1.
    voushify_api_base_url: str = "inprocess"
    voushify_api_key: str = ""
    voushify_api_timeout: float = 10.0
    voushify_max_retry_after: float = 5.0

    # Email (same settings names as the Voushify app). MAIL_HOST empty = emails are skipped.
    mail_host: str = ""
    mail_port: int = 587
    mail_use_tls: bool = True
    mail_username: str = ""
    mail_password: str = ""
    mail_from: str = "trust@voushify.com"
    mail_from_name: str = "Voushify Support"
    # Shared secret the inbound email webhook must send in X-Inbound-Secret.
    inbound_email_secret: str = ""
    # Public link to the customer ticket pages, used in emails.
    support_app_url: str = "http://localhost:5173"
    # New and reopened tickets are given to someone automatically (see tickets.auto_assign).
    auto_assign: bool = True
    # A ticket waiting on the customer this many days with no reply is resolved by itself (0 = never).
    auto_resolve_days: int = 5
    # Reported voushes become tickets automatically (reported_tickets.py). false = off.
    reported_voush_tickets: bool = True
    # An approval request no manager answers in this many hours expires (it is not the same as declined;
    # Nov 3). The agent can ask again. 0 = never.
    approval_expire_hours: int = 72
    # Days in reports (Home company report, overview) are counted in this time zone.
    report_timezone: str = "America/New_York"
    # With VOUSHIFY_API_BASE_URL=inprocess, also serve the mock Voushify (customer sign-in page) from this
    # backend at /mock-voushify, so one backend is enough on any laptop and on a shared Render demo.
    # Never in production.
    serve_mock_voushify: bool = True

    def conninfo(self) -> str:
        if self.database_url:
            return self.database_url
        parts = {"host": self.db_host, "port": self.db_port, "dbname": self.db_name,
                 "user": self.db_user, "password": self.db_password}
        return " ".join(f"{k}={_quote(v)}" for k, v in parts.items() if v)


def _quote(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def load_settings() -> Settings:
    return Settings(
        env=os.getenv("ENV", "dev").strip().lower(),
        database_url=os.getenv("DATABASE_URL") or None,
        db_host=os.getenv("DB_HOST"),
        db_port=os.getenv("DB_PORT"),
        db_name=os.getenv("DB_NAME"),
        db_user=os.getenv("DB_USER"),
        db_password=os.getenv("DB_PASSWORD"),
        db_pool_min=int(os.getenv("DB_POOL_MIN", "1")),
        db_pool_max=int(os.getenv("DB_POOL_MAX", "10")),
        jwt_secret=os.getenv("JWT_SECRET", ""),
        staff_session_minutes=int(os.getenv("STAFF_SESSION_MINUTES", "480")),
        customer_session_minutes=int(os.getenv("CUSTOMER_SESSION_MINUTES", "120")),
        staff_email_domain=os.getenv("STAFF_EMAIL_DOMAIN", "voushify.com").strip().lower().lstrip("@"),
        cors_origins=_list("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"),
        cors_origin_regex=os.getenv("CORS_ORIGIN_REGEX", r"https://.*\.vercel\.app").strip(),
        upload_dir=os.getenv("UPLOAD_DIR", "./uploads"),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
        max_images_per_ticket=int(os.getenv("MAX_IMAGES_PER_TICKET", "3")),
        voushify_api_base_url=os.getenv("VOUSHIFY_API_BASE_URL", "inprocess").strip(),
        voushify_api_key=os.getenv("VOUSHIFY_API_KEY", ""),
        voushify_api_timeout=float(os.getenv("VOUSHIFY_API_TIMEOUT", "10")),
        voushify_max_retry_after=float(os.getenv("VOUSHIFY_MAX_RETRY_AFTER", "5")),
        mail_host=os.getenv("MAIL_HOST", ""),
        mail_port=int(os.getenv("MAIL_PORT", "587")),
        mail_use_tls=_bool("MAIL_USE_TLS", True),
        mail_username=os.getenv("MAIL_USERNAME", ""),
        mail_password=os.getenv("MAIL_PASSWORD", ""),
        mail_from=os.getenv("MAIL_FROM", "trust@voushify.com"),
        mail_from_name=os.getenv("MAIL_FROM_NAME", "Voushify Support"),
        inbound_email_secret=os.getenv("INBOUND_EMAIL_SECRET", ""),
        support_app_url=os.getenv("SUPPORT_APP_URL", "http://localhost:5173"),
        auto_assign=_bool("AUTO_ASSIGN", True),
        auto_resolve_days=int(os.getenv("AUTO_RESOLVE_DAYS", "5") or 0),
        reported_voush_tickets=_bool("REPORTED_VOUSH_TICKETS", True),
        approval_expire_hours=int(os.getenv("APPROVAL_EXPIRE_HOURS", "72") or 0),
        report_timezone=os.getenv("REPORT_TIMEZONE", "America/New_York").strip() or "America/New_York",
        serve_mock_voushify=_bool("SERVE_MOCK_VOUSHIFY", True),
    )


settings = load_settings()


def reload_settings() -> Settings:
    new = load_settings()
    settings.__dict__.update(new.__dict__)
    return settings


_TZ_RE = re.compile(r"[A-Za-z0-9_+\-/]{1,64}")


def report_tz_name() -> str:
    """IANA name used for report days, queue date filters and overview periods.

    REPORT_TIMEZONE is the only source. A missing or invalid value falls back to America/New_York,
    which is also the default in .env.example. The name is checked before it is interpolated into SQL.
    """
    name = (settings.report_timezone or "America/New_York").strip() or "America/New_York"
    if not _TZ_RE.fullmatch(name):
        return "America/New_York"
    try:
        ZoneInfo(name)
    except Exception:
        return "America/New_York"
    return name
