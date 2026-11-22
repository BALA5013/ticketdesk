from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from . import __version__
from .config import PROJECT_ROOT, Settings
from .db import init_db, make_engine, make_session_factory
from .routers import attachments, auth, pages
from .services.storage import build_storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("ticketdesk")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    storage = build_storage(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info(
            "ticketdesk %s starting env=%s storage=%s db=%s",
            __version__,
            settings.app_env,
            storage.backend,
            settings.database_url.split("://", 1)[0],
        )
        yield
        engine.dispose()

    app = FastAPI(
        title="TicketDesk",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.is_prod else "/api/docs",
        redoc_url=None,
        openapi_url=None if settings.is_prod else "/api/openapi.json",
    )

    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = session_factory
    app.state.storage = storage

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="ticketdesk_session",
        max_age=settings.session_max_age,
        same_site="lax",
        https_only=settings.session_https_only,
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "connect-src 'self' https://*.amazonaws.com; form-action 'self'; frame-ancestors 'none'",
        )
        return response

    app.mount("/static", StaticFiles(directory=str(PROJECT_ROOT / "app" / "static")), name="static")
    app.include_router(auth.router)
    app.include_router(pages.router)
    app.include_router(attachments.router)

    @app.get("/health")
    def health():
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_state = "ok"
        except Exception as exc:  # surfaced as a degraded health check
            log.error("health check db failure: %s", exc)
            db_state = "error"
        return {
            "status": "ok" if db_state == "ok" else "degraded",
            "version": __version__,
            "env": settings.app_env,
            "database": db_state,
            "storage": storage.backend,
        }

    return app
