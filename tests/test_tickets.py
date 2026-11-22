from __future__ import annotations

import pytest

from app.models import Ticket, TicketStatus
from app.services.tickets import ALLOWED_TRANSITIONS, InvalidTransition, change_status
from tests.conftest import create_ticket


def test_create_ticket_starts_open_with_reference(auth_client, db):
    ticket_id = create_ticket(auth_client)
    ticket = db.get(Ticket, ticket_id)
    assert ticket.status == TicketStatus.OPEN.value
    assert ticket.ref == f"TKT-{ticket_id:04d}"
    assert len(ticket.events) == 1


def test_create_ticket_rejects_short_title(auth_client):
    response = auth_client.post(
        "/tickets",
        data={"title": "ab", "description": "", "priority": "low", "assignee": ""},
        follow_redirects=False,
    )
    assert response.status_code == 400
    assert "at least 3 characters" in response.text


def test_happy_path_through_the_whole_workflow(auth_client, db):
    ticket_id = create_ticket(auth_client)
    for requested in ("in_progress", "resolved", "closed"):
        response = auth_client.post(
            f"/tickets/{ticket_id}/status", data={"status": requested, "note": "handled"}, follow_redirects=False
        )
        assert response.status_code == 303
        db.expire_all()
        assert db.get(Ticket, ticket_id).status == requested

    db.expire_all()
    assert len(db.get(Ticket, ticket_id).events) == 4  # created + 3 transitions


def test_illegal_transition_is_refused(auth_client, db):
    ticket_id = create_ticket(auth_client)
    response = auth_client.post(
        f"/tickets/{ticket_id}/status", data={"status": "closed"}, follow_redirects=False
    )
    assert response.status_code == 303
    db.expire_all()
    assert db.get(Ticket, ticket_id).status == TicketStatus.OPEN.value

    detail = auth_client.get(f"/tickets/{ticket_id}")
    assert "cannot move ticket from" in detail.text


def test_closed_ticket_has_no_next_status(db):
    assert ALLOWED_TRANSITIONS[TicketStatus.CLOSED.value] == set()


def test_service_rejects_unknown_status(db, auth_client):
    ticket_id = create_ticket(auth_client)
    ticket = db.get(Ticket, ticket_id)
    with pytest.raises(InvalidTransition):
        change_status(db, ticket, "archived", actor_id=ticket.created_by)


def test_dashboard_counts_tickets(auth_client):
    create_ticket(auth_client, title="One")
    ticket_id = create_ticket(auth_client, title="Two")
    auth_client.post(f"/tickets/{ticket_id}/status", data={"status": "in_progress", "note": ""}, follow_redirects=False)

    response = auth_client.get("/")
    assert response.status_code == 200
    assert "Dashboard" in response.text
    assert "In Progress" in response.text


def test_list_filters_by_status(auth_client):
    open_ticket = create_ticket(auth_client, title="Still open")
    closed_ticket = create_ticket(auth_client, title="Will close")
    for requested in ("in_progress", "resolved", "closed"):
        auth_client.post(f"/tickets/{closed_ticket}/status", data={"status": requested, "note": ""})

    response = auth_client.get("/tickets?status=closed")
    assert "Will close" in response.text
    assert "Still open" not in response.text


def test_search_matches_reference(auth_client):
    ticket_id = create_ticket(auth_client, title="Searchable ticket")
    response = auth_client.get(f"/tickets?q=TKT-{ticket_id:04d}")
    assert "Searchable ticket" in response.text
