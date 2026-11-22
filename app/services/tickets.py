"""Ticket domain rules: creation, the status state machine and dashboard metrics."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import STATUS_ORDER, Attachment, Ticket, TicketEvent, TicketStatus, User, utcnow

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    TicketStatus.OPEN.value: {TicketStatus.IN_PROGRESS.value},
    TicketStatus.IN_PROGRESS.value: {TicketStatus.RESOLVED.value},
    TicketStatus.RESOLVED.value: {TicketStatus.CLOSED.value},
    TicketStatus.CLOSED.value: set(),
}


class InvalidTransition(ValueError):
    def __init__(self, current: str, requested: str) -> None:
        self.current = current
        self.requested = requested
        super().__init__(f"cannot move ticket from '{current}' to '{requested}'")


def create_ticket(
    db: Session,
    *,
    title: str,
    description: str,
    priority: str,
    created_by: int,
    assignee: str = "Unassigned",
) -> Ticket:
    ticket = Ticket(
        title=title.strip(),
        description=description.strip(),
        priority=priority,
        assignee=assignee.strip() or "Unassigned",
        status=TicketStatus.OPEN.value,
        created_by=created_by,
    )
    db.add(ticket)
    db.flush()
    ticket.ref = f"TKT-{ticket.id:04d}"
    db.add(
        TicketEvent(
            ticket_id=ticket.id,
            actor_id=created_by,
            from_status=None,
            to_status=TicketStatus.OPEN.value,
            note="Ticket created",
        )
    )
    db.commit()
    db.refresh(ticket)
    return ticket


def change_status(db: Session, ticket: Ticket, requested: str, *, actor_id: int, note: str = "") -> TicketEvent:
    if requested not in STATUS_ORDER:
        raise InvalidTransition(ticket.status, requested)
    if requested not in ALLOWED_TRANSITIONS[ticket.status]:
        raise InvalidTransition(ticket.status, requested)

    previous = ticket.status
    ticket.status = requested
    ticket.updated_at = utcnow()
    event = TicketEvent(
        ticket_id=ticket.id,
        actor_id=actor_id,
        from_status=previous,
        to_status=requested,
        note=note.strip()[:500],
    )
    db.add(event)
    db.commit()
    db.refresh(ticket)
    db.refresh(event)
    return event


def next_statuses(ticket: Ticket) -> list[str]:
    return [s for s in STATUS_ORDER if s in ALLOWED_TRANSITIONS[ticket.status]]


@dataclass
class Metrics:
    counts: dict[str, int]
    total: int
    my_open: int
    attachments: int
    created_series: list[tuple[str, int]]


def dashboard_metrics(db: Session, user_id: int, days: int = 7, owner_id: int | None = None) -> Metrics:
    """Queue-wide metrics for agents, own-ticket metrics for requesters."""
    counts_stmt = select(Ticket.status, func.count(Ticket.id)).group_by(Ticket.status)
    attachments_stmt = select(func.count(Attachment.id)).join(Ticket, Attachment.ticket_id == Ticket.id)
    if owner_id is not None:
        counts_stmt = counts_stmt.where(Ticket.created_by == owner_id)
        attachments_stmt = attachments_stmt.where(Ticket.created_by == owner_id)
    counts = {status: 0 for status in STATUS_ORDER}
    for status, total in db.execute(counts_stmt):
        if status in counts:
            counts[status] = total

    total = sum(counts.values())
    my_open = db.scalar(
        select(func.count(Ticket.id)).where(
            Ticket.created_by == user_id, Ticket.status.in_([TicketStatus.OPEN.value, TicketStatus.IN_PROGRESS.value])
        )
    ) or 0
    attachments = db.scalar(attachments_stmt) or 0

    today = dt.datetime.now(dt.timezone.utc).date()
    window_start = today - dt.timedelta(days=days - 1)
    created_stmt = select(Ticket.created_at).where(Ticket.created_at >= window_start)
    if owner_id is not None:
        created_stmt = created_stmt.where(Ticket.created_by == owner_id)
    rows = db.execute(created_stmt).scalars().all()

    buckets = {window_start + dt.timedelta(days=offset): 0 for offset in range(days)}
    for created_at in rows:
        day = created_at.date() if created_at.tzinfo else created_at.replace(tzinfo=dt.timezone.utc).date()
        if day in buckets:
            buckets[day] += 1

    series = [(day.strftime("%a %d"), buckets[day]) for day in sorted(buckets)]
    return Metrics(counts=counts, total=total, my_open=my_open, attachments=attachments, created_series=series)


def recent_activity(db: Session, limit: int = 8, owner_id: int | None = None) -> list[TicketEvent]:
    stmt = select(TicketEvent)
    if owner_id is not None:
        stmt = stmt.join(Ticket, TicketEvent.ticket_id == Ticket.id).where(Ticket.created_by == owner_id)
    return list(db.execute(stmt.order_by(TicketEvent.created_at.desc(), TicketEvent.id.desc()).limit(limit)).scalars())


def list_tickets(db: Session, *, status: str | None = None, search: str = "", mine: int | None = None) -> list[Ticket]:
    stmt = select(Ticket)
    if status in STATUS_ORDER:
        stmt = stmt.where(Ticket.status == status)
    if mine is not None:
        stmt = stmt.where(Ticket.created_by == mine)
    if search:
        like = f"%{search.strip()}%"
        stmt = stmt.where(Ticket.title.ilike(like) | Ticket.ref.ilike(like) | Ticket.description.ilike(like))
    stmt = stmt.order_by(Ticket.updated_at.desc(), Ticket.id.desc())
    return list(db.execute(stmt).scalars())


def get_ticket(db: Session, ticket_id: int) -> Ticket | None:
    return db.get(Ticket, ticket_id)


def user_label(db: Session, user_id: int | None) -> str:
    if user_id is None:
        return "system"
    user = db.get(User, user_id)
    return user.name if user else "unknown"
