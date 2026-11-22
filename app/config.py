"""Runtime configuration.

Real environment variables always win over values found in `.env`, which keeps
CI and systemd in control of production settings.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEV_SECRET = "dev-insecure-secret-do-not-use-in-production"

DEFAULT_ALLOWED = (".pdf", ".png", ".jpg", ".jpeg", ".txt", ".csv", ".log")


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def _bool(name: str, default: bool) -> bool:
    raw = _env(name)
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _extensions(raw: str) -> tuple[str, ...]:
    items = [part.strip().lower() for part in raw.split(",") if part.strip()]
    return tuple(part if part.startswith(".") else f".{part}" for part in items)


@dataclass(frozen=True)
class Settings:
    app_env: str = "dev"
    secret_key: str = DEV_SECRET
    database_url: str = ""
    storage_backend: str = "local"
    s3_bucket: str = ""
    s3_region: str = "ap-south-1"
    local_storage_dir: Path = PROJECT_ROOT / ".data" / "attachments"
    max_upload_bytes: int = 5 * 1024 * 1024
    allowed_extensions: tuple[str, ...] = DEFAULT_ALLOWED
    session_https_only: bool = False
    session_max_age: int = 8 * 3600
    seed_admin_email: str = "agent@ticketdesk.local"
    seed_admin_password: str = "TicketDesk#2026"
    seed_admin_name: str = "Demo Agent"

    @property
    def is_prod(self) -> bool:
        return self.app_env.lower() in {"prod", "production"}

    @classmethod
    def from_env(cls, dotenv_path: Path | None = None) -> "Settings":
        load_dotenv(dotenv_path or PROJECT_ROOT / ".env")

        app_env = (_env("APP_ENV", "dev") or "dev").lower()
        secret_key = _env("SECRET_KEY")
        if not secret_key:
            if app_env in {"prod", "production"}:
                raise RuntimeError("SECRET_KEY must be set when APP_ENV=prod")
            secret_key = DEV_SECRET

        storage_backend = (_env("STORAGE_BACKEND", "local") or "local").lower()
        if storage_backend not in {"local", "s3"}:
            raise RuntimeError("STORAGE_BACKEND must be 'local' or 's3'")
        s3_bucket = _env("S3_BUCKET")
        if storage_backend == "s3" and not s3_bucket:
            raise RuntimeError("S3_BUCKET must be set when STORAGE_BACKEND=s3")

        local_dir = Path(_env("LOCAL_STORAGE_DIR", ".data/attachments"))
        if not local_dir.is_absolute():
            local_dir = PROJECT_ROOT / local_dir

        database_url = _env("DATABASE_URL") or f"sqlite:///{(PROJECT_ROOT / '.data' / 'ticketdesk.db').as_posix()}"

        return cls(
            app_env=app_env,
            secret_key=secret_key,
            database_url=database_url,
            storage_backend=storage_backend,
            s3_bucket=s3_bucket,
            s3_region=_env("S3_REGION", "ap-south-1") or "ap-south-1",
            local_storage_dir=local_dir,
            max_upload_bytes=int(_env("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024))),
            allowed_extensions=_extensions(_env("ALLOWED_EXTENSIONS", ",".join(DEFAULT_ALLOWED))),
            session_https_only=_bool("SESSION_HTTPS_ONLY", app_env in {"prod", "production"}),
            session_max_age=int(_env("SESSION_MAX_AGE", str(8 * 3600))),
            seed_admin_email=_env("SEED_ADMIN_EMAIL", "agent@ticketdesk.local"),
            seed_admin_password=_env("SEED_ADMIN_PASSWORD", "TicketDesk#2026"),
            seed_admin_name=_env("SEED_ADMIN_NAME", "Demo Agent"),
        )
