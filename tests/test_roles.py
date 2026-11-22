"""Role separation: requesters raise tickets, agents run the queue."""

from __future__ import annotations

from sqlalchemy import select

from app.models import Ticket, TicketStatus, User
from app.services.tickets import create_ticket as create_ticket_record
from tests.conftest import EMAIL, PASSWORD, REQUESTER_EMAIL, create_ticket


def _user_id(db, email: str) -> int:
    return db.execute(select(User.id).where(User.email == email)).scalar_one()


def _login_as_agent(client):
    response = client.post(
        "/login", data={"email": EMAIL, "password": PASSWORD, "next": "/"}, follow_redirects=False
    )
    assert response.status_code == 303, response.text
    return client


def test_requester_cannot_advance_status(requester_client, db):
    ticket_id = create_ticket(requester_client)

    response = requester_client.post(
        f"/tickets/{ticket_id}/status",
        data={"status": "in_progress", "note": "self-service"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    db.expire_all()
    ticket = db.get(Ticket, ticket_id)
    assert ticket.status == TicketStatus.OPEN.value
    assert len(ticket.events) == 1  # created only, no transition recorded


def test_requester_sees_read_only_status_card(requester_client, db):
    ticket_id = create_ticket(requester_client)

    detail = requester_client.get(f"/tickets/{ticket_id}")
    assert detail.status_code == 200
    assert "Only the helpdesk can move this ticket" in detail.text
    assert f'action="/tickets/{ticket_id}/status"' not in detail.text


def test_agent_can_advance_requester_ticket(requester_client, db):
    ticket_id = create_ticket(requester_client)
    requester_client.post("/logout", follow_redirects=False)
    _login_as_agent(requester_client)

    response = requester_client.post(
        f"/tickets/{ticket_id}/status",
        data={"status": "in_progress", "note": "picked up"},
        follow_redirects=False,
    )
    assert response.status_code == 303

    db.expire_all()
    assert db.get(Ticket, ticket_id).status == TicketStatus.IN_PROGRESS.value


def test_requester_only_sees_own_tickets(requester_client, db):
    requester_id = _user_id(db, REQUESTER_EMAIL)
    agent_id = _user_id(db, EMAIL)
    create_ticket_record(
        db, title="My laptop is slow", description="", priority="low", created_by=requester_id
    )
    other = create_ticket_record(
        db, title="Agent only queue item", description="", priority="high", created_by=agent_id
    )

    listing = requester_client.get("/tickets")
    assert listing.status_code == 200
    assert "My laptop is slow" in listing.text
    assert "Agent only queue item" not in listing.text

    # Even with the queue filter forced on, requesters stay scoped to their own.
    forced = requester_client.get("/tickets?mine=0")
    assert "Agent only queue item" not in forced.text

    detail = requester_client.get(f"/tickets/{other.id}")
    assert detail.status_code == 404


def test_requester_dashboard_counts_only_own(requester_client, db):
    requester_id = _user_id(db, REQUESTER_EMAIL)
    agent_id = _user_id(db, EMAIL)
    create_ticket_record(db, title="Own ticket", description="", priority="low", created_by=requester_id)
    create_ticket_record(db, title="Foreign ticket", description="", priority="high", created_by=agent_id)

    page = requester_client.get("/")
    assert page.status_code == 200
    assert "Your tickets at a glance." in page.text
    assert "1 ticket total." in page.text
    assert "Foreign ticket" not in page.text


def test_agent_dashboard_shows_full_queue(requester_client, db):
    requester_id = _user_id(db, REQUESTER_EMAIL)
    agent_id = _user_id(db, EMAIL)
    create_ticket_record(db, title="Own ticket", description="", priority="low", created_by=requester_id)
    create_ticket_record(db, title="Foreign ticket", description="", priority="high", created_by=agent_id)
    requester_client.post("/logout", follow_redirects=False)
    _login_as_agent(requester_client)

    page = requester_client.get("/")
    assert "Live queue snapshot." in page.text
    assert "2 tickets total." in page.text


def test_requester_cannot_presign_against_foreign_ticket(requester_client, db):
    agent_id = _user_id(db, EMAIL)
    other = create_ticket_record(
        db, title="Agent only queue item", description="", priority="high", created_by=agent_id
    )

    response = requester_client.post(
        f"/api/tickets/{other.id}/attachments/presign",
        json={"filename": "notes.txt", "size": 4, "content_type": "text/plain"},
    )
    assert response.status_code == 404
