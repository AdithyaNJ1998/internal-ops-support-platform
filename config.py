"""Settings read from environment variables (and a local .env file in development)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")

DEV_PLACEHOLDER_SECRET_MARKER = "dev-only-example"


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _normalize_database_url(url: str | None) -> str | None:
    """Accept the postgres:// scheme that some hosts hand out. libpq wants postgresql://."""
    if not url:
        return None
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url or None


def _origins() -> list[str]:
    raw = os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5199,http://127.0.0.1:5199",
    )
    return [o.strip() for o in raw.split(",") if o.strip()]


@dataclass
class Settings:
    env: str = "dev"
    dev_auth_enabled: bool = False
    database_url: str | None = None
    db_host: str | None = None
    db_port: str | None = None
    db_name: str | None = None
    db_user: str | None = None
    db_password: str | None = None
    db_pool_min: int = 1
    db_pool_max: int = 10
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60
    cors_origins: list[str] = field(default_factory=list)
    upload_dir: str = "./uploads"
    max_upload_bytes: int = 5 * 1024 * 1024
    max_attachments_per_ticket: int = 10
    # Placeholder monthly prices used only for the Home and Sales estimates.
    plan_prices: dict[str, int] = field(default_factory=lambda: {"basic": 9, "pro": 19, "premium": 49})

    @property
    def dev_header_allowed(self) -> bool:
        """The X-Dev-User-Id header works only in dev and only when switched on."""
        return self.env == "dev" and self.dev_auth_enabled

    def conninfo(self) -> str:
        if self.database_url:
            return self.database_url
        parts = {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
        }
        return " ".join(f"{k}={_quote(v)}" for k, v in parts.items() if v)


def _quote(value: str) -> str:
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def load_settings() -> Settings:
    return Settings(
        env=os.getenv("ENV", "dev").strip().lower(),
        dev_auth_enabled=_bool("DEV_AUTH_ENABLED", False),
        database_url=_normalize_database_url(os.getenv("DATABASE_URL")),
        db_host=os.getenv("DB_HOST"),
        db_port=os.getenv("DB_PORT"),
        db_name=os.getenv("DB_NAME"),
        db_user=os.getenv("DB_USER"),
        db_password=os.getenv("DB_PASSWORD"),
        db_pool_min=int(os.getenv("DB_POOL_MIN", "1")),
        db_pool_max=int(os.getenv("DB_POOL_MAX", "10")),
        jwt_secret=os.getenv("JWT_SECRET", ""),
        jwt_expire_minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "60")),
        cors_origins=_origins(),
        upload_dir=os.getenv("UPLOAD_DIR", "./uploads"),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
        max_attachments_per_ticket=int(os.getenv("MAX_ATTACHMENTS_PER_TICKET", "10")),
    )


settings = load_settings()


def reload_settings() -> Settings:
    """Re-read the environment (used by tests that point at a throwaway database)."""
    new = load_settings()
    settings.__dict__.update(new.__dict__)
    return settings
