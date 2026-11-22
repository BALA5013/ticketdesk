from __future__ import annotations

from collections.abc import Iterator
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from .models import User


def get_db(request: Request) -> Iterator[Session]:
    factory = request.app.state.session_factory
    db: Session = factory()
    try:
        yield db
    finally:
        db.close()


def current_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    user = db.get(User, int(user_id))
    if user is None:
        request.session.clear()
    return user


def require_user(user: User | None = Depends(current_user)) -> User:
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="authentication required")
    return user


def page_redirect(request: Request) -> RedirectResponse:
    target = request.url.path
    if request.url.query:
        target = f"{target}?{request.url.query}"
    return RedirectResponse(f"/login?next={target}", status_code=status.HTTP_303_SEE_OTHER)


def flash(request: Request, message: str, kind: str = "info") -> None:
    # Re-assign a new list: Starlette's Session only persists when __setitem__
    # runs, and an in-place append would leave the cookie stale.
    messages = list(request.session.get("_flash", []))
    messages.append({"message": message, "kind": kind})
    request.session["_flash"] = messages


def pop_flash(request: Request) -> list[dict[str, str]]:
    return request.session.pop("_flash", [])


def ensure_same_origin(request: Request) -> None:
    """Reject state-changing posts that a browser says came from another site.

    SameSite=Lax already blocks most cross-site POSTs; this is the second lock.
    Non-browser clients that omit Origin/Referer are allowed through.
    """
    origin = request.headers.get("origin") or request.headers.get("referer")
    if not origin:
        return
    host = request.headers.get("host", "")
    if urlsplit(origin).netloc and urlsplit(origin).netloc != host:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="cross-origin submission blocked")
