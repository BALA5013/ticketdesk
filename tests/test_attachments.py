from __future__ import annotations

import io

from app.models import Attachment
from app.services.storage import S3Storage
from tests.conftest import create_ticket


class FakeS3:
    """Minimal stand-in for the boto3 S3 client (no moto dependency)."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.tags: dict[str, dict[str, str]] = {}
        self.presigned: list[tuple[str, dict]] = []

    def generate_presigned_url(self, operation, Params, ExpiresIn=300):
        self.presigned.append((operation, Params))
        return f"https://s3.test/{Params['Bucket']}/{Params['Key']}?X-Amz-Signature=fake"

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self.objects[Key]), "ContentType": "text/plain"}

    def get_object_tagging(self, Bucket, Key):
        return {"TagSet": [{"Key": k, "Value": v} for k, v in self.tags.get(Key, {}).items()]}

    def get_object(self, Bucket, Key, Range=None):
        data = self.objects[Key]
        return {"Body": io.BytesIO(data[:16] if Range else data)}


def test_presign_rejects_disallowed_extension(auth_client):
    ticket_id = create_ticket(auth_client)
    response = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "payload.exe", "size": 10, "content_type": "application/octet-stream"},
    )
    assert response.status_code == 415
    assert "not allowed" in response.json()["detail"]


def test_presign_rejects_oversized_file(auth_client):
    ticket_id = create_ticket(auth_client)
    response = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "big.txt", "size": 5 * 1024 * 1024, "content_type": "text/plain"},
    )
    assert response.status_code == 413


def test_presign_requires_login(client):
    response = client.post(
        "/api/tickets/1/attachments/presign",
        json={"filename": "notes.txt", "size": 4, "content_type": "text/plain"},
    )
    assert response.status_code == 401


def test_local_upload_roundtrip(auth_client, db):
    ticket_id = create_ticket(auth_client)
    payload = b"hello ticketdesk"

    presign = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "../../etc/passwd.txt", "size": len(payload), "content_type": "text/plain"},
    )
    assert presign.status_code == 200
    slot = presign.json()
    assert slot["method"] == "PUT"

    attachment = db.get(Attachment, slot["attachment_id"])
    assert attachment.filename == "passwd.txt"  # path components stripped
    assert attachment.object_key.startswith(f"tickets/{ticket_id}/")

    put = auth_client.put(slot["upload_url"], content=payload)
    assert put.status_code == 200
    assert put.json()["size"] == len(payload)

    complete = auth_client.post(f"/api/attachments/{slot['attachment_id']}/complete")
    assert complete.status_code == 200
    assert complete.json()["status"] == "uploaded"

    status = auth_client.get(f"/api/attachments/{slot['attachment_id']}/status")
    assert status.json()["status"] == "uploaded"

    download = auth_client.get(f"/attachments/{slot['attachment_id']}/download")
    assert download.status_code == 200
    assert download.content == payload


def test_complete_without_object_is_conflict(auth_client):
    ticket_id = create_ticket(auth_client)
    slot = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "missing.txt", "size": 5, "content_type": "text/plain"},
    ).json()
    response = auth_client.post(f"/api/attachments/{slot['attachment_id']}/complete")
    assert response.status_code == 409


def test_local_upload_enforces_size_limit(auth_client):
    ticket_id = create_ticket(auth_client)
    slot = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "notes.txt", "size": 4, "content_type": "text/plain"},
    ).json()
    response = auth_client.put(slot["upload_url"], content=b"x" * (1024 * 1024 + 1))
    assert response.status_code == 413


def test_s3_mode_uses_presigned_urls_and_lambda_verdict(app, auth_client, db):
    ticket_id = create_ticket(auth_client)
    fake = FakeS3()
    app.state.storage = S3Storage("ticketdesk-test-bucket", "ap-south-1", client=fake)

    slot = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "evidence.pdf", "size": 8, "content_type": "application/pdf"},
    ).json()
    assert slot["upload_url"].startswith("https://s3.test/")
    assert fake.presigned[0][1]["ContentType"] == "application/pdf"

    attachment = db.get(Attachment, slot["attachment_id"])
    fake.objects[attachment.object_key] = b"%PDF-1.7"
    fake.tags[attachment.object_key] = {"ticketdesk-status": "clean", "ticketdesk-sha256": "a" * 64}

    complete = auth_client.post(f"/api/attachments/{slot['attachment_id']}/complete")
    assert complete.status_code == 200
    assert complete.json()["status"] == "processed"

    db.expire_all()
    assert db.get(Attachment, slot["attachment_id"]).sha256 == "a" * 64

    download = auth_client.get(f"/attachments/{slot['attachment_id']}/download", follow_redirects=False)
    assert download.status_code == 307
    assert "s3.test" in download.headers["location"]


def test_s3_mode_rejected_verdict(app, auth_client, db):
    ticket_id = create_ticket(auth_client)
    fake = FakeS3()
    app.state.storage = S3Storage("ticketdesk-test-bucket", "ap-south-1", client=fake)

    slot = auth_client.post(
        f"/api/tickets/{ticket_id}/attachments/presign",
        json={"filename": "scan.png", "size": 9, "content_type": "image/png"},
    ).json()
    attachment = db.get(Attachment, slot["attachment_id"])
    fake.objects[attachment.object_key] = b"not-a-png"
    fake.tags[attachment.object_key] = {"ticketdesk-status": "rejected"}

    complete = auth_client.post(f"/api/attachments/{slot['attachment_id']}/complete")
    assert complete.json()["status"] == "rejected"


def test_security_headers_present(client):
    response = client.get("/login")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]
