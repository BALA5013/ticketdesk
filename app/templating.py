"""Shared Jinja2 environment."""

from __future__ import annotations

from fastapi import Request
from fastapi.templating import Jinja2Templates

from .config import PROJECT_ROOT
from .deps import pop_flash

templates = Jinja2Templates(directory=str(PROJECT_ROOT / "app" / "templates"))


def _fmt(value, pattern: str = "%d %b %Y %H:%M") -> str:
    return f"{value.strftime(pattern)} UTC" if value else ""


templates.env.filters["fmt"] = _fmt


def render(request: Request, name: str, context: dict | None = None, status_code: int = 200):
    payload: dict = {"request": request, "user": None, "flash": pop_flash(request)}
    payload.update(context or {})
    return templates.TemplateResponse(request, name, payload, status_code=status_code)
