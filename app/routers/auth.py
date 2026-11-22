from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import ensure_same_origin, flash, get_db
from ..models import User
from ..security import verify_password
from ..templating import render

router = APIRouter()
log = logging.getLogger("ticketdesk.auth")


def _safe_next(target: str) -> str:
    if not target or not target.startswith("/") or target.startswith("//"):
        return "/"
    return target


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/"):
    if request.session.get("user_id"):
        return RedirectResponse("/", status_code=303)
    return render(request, "login.html", {"next": _safe_next(next), "error": None})


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    next: str = Form("/"),
    db: Session = Depends(get_db),
):
    ensure_same_origin(request)
    user = db.execute(select(User).where(User.email == email.strip().lower())).scalar_one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        log.warning("failed login attempt for %s", email.strip().lower()[:120])
        return render(
            request,
            "login.html",
            {"next": _safe_next(next), "error": "Invalid email or password."},
            status_code=401,
        )
    request.session.clear()
    request.session["user_id"] = user.id
    log.info("login ok user_id=%s", user.id)
    return RedirectResponse(_safe_next(next), status_code=303)


@router.post("/logout")
def logout(request: Request):
    ensure_same_origin(request)
    request.session.clear()
    flash(request, "Signed out.")
    return RedirectResponse("/login", status_code=303)
