from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from ..deps import current_user, ensure_same_origin, flash, get_db, page_redirect
from ..models import PRIORITIES, ROLE_AGENT, STATUS_LABELS, STATUS_ORDER, Ticket, User
from ..services.tickets import (
    InvalidTransition,
    change_status,
    create_ticket,
    dashboard_metrics,
    get_ticket,
    list_tickets,
    next_statuses,
    recent_activity,
    user_label,
)
from ..templating import render

router = APIRouter()


def _is_agent(user: User) -> bool:
    return user.role == ROLE_AGENT


@router.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), user: User | None = Depends(current_user)):
    if user is None:
        return page_redirect(request)
    owner_id = None if _is_agent(user) else user.id
    metrics = dashboard_metrics(db, user.id, owner_id=owner_id)
    activity = [
        {
            "ref": event.ticket.ref if event.ticket else "-",
            "ticket_id": event.ticket_id,
            "actor": user_label(db, event.actor_id),
            "from": STATUS_LABELS.get(event.from_status or "", ""),
            "to": STATUS_LABELS.get(event.to_status or "", ""),
            "note": event.note,
            "when": event.created_at,
        }
        for event in recent_activity(db, owner_id=owner_id)
    ]
    mine = list_tickets(db, mine=user.id)[:5]
    return render(
        request,
        "dashboard.html",
        {
            "user": user,
            "metrics": metrics,
            "status_order": STATUS_ORDER,
            "status_labels": STATUS_LABELS,
            "activity": activity,
            "mine": mine,
        },
    )


@router.get("/tickets", response_class=HTMLResponse)
def tickets(
    request: Request,
    status: str = "",
    q: str = "",
    mine: str = "",
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    if user is None:
        return page_redirect(request)
    # Requesters never see the team queue, even if they edit the query string.
    mine_id = user.id if (not _is_agent(user) or mine == "1") else None
    rows = list_tickets(db, status=status or None, search=q, mine=mine_id)
    return render(
        request,
        "tickets.html",
        {
            "user": user,
            "tickets": rows,
            "status_order": STATUS_ORDER,
            "status_labels": STATUS_LABELS,
            "filters": {"status": status, "q": q, "mine": mine},
        },
    )


@router.get("/tickets/new", response_class=HTMLResponse)
def new_ticket_page(request: Request, user: User | None = Depends(current_user)):
    if user is None:
        return page_redirect(request)
    return render(request, "ticket_new.html", {"user": user, "priorities": PRIORITIES, "error": None})


@router.post("/tickets")
def new_ticket_submit(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    priority: str = Form("medium"),
    assignee: str = Form("Unassigned"),
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    if user is None:
        return page_redirect(request)
    ensure_same_origin(request)
    title = title.strip()
    if len(title) < 3:
        return render(
            request,
            "ticket_new.html",
            {"user": user, "priorities": PRIORITIES, "error": "Title must be at least 3 characters."},
            status_code=400,
        )
    ticket = create_ticket(
        db,
        title=title[:200],
        description=description,
        priority=priority if priority in PRIORITIES else "medium",
        created_by=user.id,
        assignee=assignee,
    )
    flash(request, f"{ticket.ref} created.")
    return RedirectResponse(f"/tickets/{ticket.id}", status_code=303)


@router.get("/tickets/{ticket_id}", response_class=HTMLResponse)
def ticket_detail(
    ticket_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    if user is None:
        return page_redirect(request)
    ticket = get_ticket(db, ticket_id)
    if ticket is None or (not _is_agent(user) and ticket.created_by != user.id):
        # 404 rather than 403 so requesters cannot probe other people's IDs.
        return render(request, "not_found.html", {"user": user}, status_code=404)
    events = [
        {
            "actor": user_label(db, event.actor_id),
            "from": STATUS_LABELS.get(event.from_status) if event.from_status else None,
            "to": STATUS_LABELS.get(event.to_status or "", ""),
            "note": event.note,
            "when": event.created_at,
        }
        for event in ticket.events
    ]
    return render(
        request,
        "ticket_detail.html",
        {
            "user": user,
            "ticket": ticket,
            "events": events,
            "status_labels": STATUS_LABELS,
            "status_order": STATUS_ORDER,
            "next_statuses": next_statuses(ticket),
            "attachments": ticket.attachments,
            "max_upload_mb": request.app.state.settings.max_upload_bytes // (1024 * 1024),
            "allowed_extensions": request.app.state.settings.allowed_extensions,
            # The Lambda only runs against real S3 objects, so local mode skips polling.
            "poll_processing": request.app.state.storage.backend == "s3",
        },
    )


@router.post("/tickets/{ticket_id}/status")
def status_submit(
    ticket_id: int,
    request: Request,
    status: str = Form(...),
    note: str = Form(""),
    db: Session = Depends(get_db),
    user: User | None = Depends(current_user),
):
    if user is None:
        return page_redirect(request)
    ensure_same_origin(request)
    if not _is_agent(user):
        flash(request, "Only the helpdesk can change ticket status.", kind="error")
        return RedirectResponse(f"/tickets/{ticket_id}", status_code=303)
    ticket = get_ticket(db, ticket_id)
    if ticket is None:
        return render(request, "not_found.html", {"user": user}, status_code=404)
    try:
        change_status(db, ticket, status, actor_id=user.id, note=note)
    except InvalidTransition as exc:
        flash(request, str(exc), kind="error")
        return RedirectResponse(f"/tickets/{ticket.id}", status_code=303)
    flash(request, f"{ticket.ref} moved to {STATUS_LABELS[status]}.")
    return RedirectResponse(f"/tickets/{ticket.id}", status_code=303)
