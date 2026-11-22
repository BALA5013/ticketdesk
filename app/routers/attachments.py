from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..deps import ensure_same_origin, get_db, require_user
from ..models import ROLE_AGENT, Attachment, Ticket, User
from ..security import extension_of, safe_filename
from ..services.storage import LocalStorage, StorageError, build_object_key

router = APIRouter()
log = logging.getLogger("ticketdesk.attachments")

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".txt": "text/plain",
    ".csv": "text/csv",
    ".log": "text/plain",
}


class PresignRequest(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)
    content_type: str = "application/octet-stream"


def _attachment_or_404(db: Session, attachment_id: int, user: User) -> Attachment:
    attachment = db.get(Attachment, attachment_id)
    if attachment is None or (user.role != ROLE_AGENT and attachment.ticket.created_by != user.id):
        # Same 404 for missing and not-yours so IDs cannot be probed.
        raise HTTPException(status_code=404, detail="attachment not found")
    return attachment


@router.post("/api/tickets/{ticket_id}/attachments/presign")
def presign_upload(
    ticket_id: int,
    payload: PresignRequest,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    ensure_same_origin(request)
    ticket = db.get(Ticket, ticket_id)
    if ticket is None or (user.role != ROLE_AGENT and ticket.created_by != user.id):
        raise HTTPException(status_code=404, detail="ticket not found")

    settings = request.app.state.settings
    filename = safe_filename(payload.filename)
    ext = extension_of(filename)
    if ext not in settings.allowed_extensions:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"file type '{ext or 'unknown'}' is not allowed",
        )
    if payload.size > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"file exceeds the {settings.max_upload_bytes // (1024 * 1024)} MB limit",
        )

    content_type = CONTENT_TYPES.get(ext, "application/octet-stream")
    key = build_object_key(ticket_id, filename)
    attachment = Attachment(
        ticket_id=ticket_id,
        object_key=key,
        filename=filename,
        content_type=content_type,
        size_bytes=payload.size,
        status="pending_upload",
        uploaded_by=user.id,
    )
    db.add(attachment)
    db.commit()
    db.refresh(attachment)

    upload_url = request.app.state.storage.presign_put(key, content_type)
    log.info("attachment presigned id=%s ticket=%s size=%s", attachment.id, ticket_id, payload.size)
    return {
        "attachment_id": attachment.id,
        "upload_url": upload_url,
        "method": "PUT",
        "headers": {"Content-Type": content_type, "x-amz-server-side-encryption": "AES256"},
        "expires_in": 600,
    }


def _apply_object_state(attachment: Attachment, info: dict) -> None:
    tags = info.get("tags") or {}
    verdict = tags.get("ticketdesk-status")
    attachment.size_bytes = int(info.get("size") or attachment.size_bytes)
    if tags.get("ticketdesk-sha256"):
        attachment.sha256 = tags["ticketdesk-sha256"][:64]
    if verdict == "clean":
        attachment.status = "processed"
    elif verdict == "rejected":
        attachment.status = "rejected"
    else:
        attachment.status = "uploaded"


@router.post("/api/attachments/{attachment_id}/complete")
def complete_upload(
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    ensure_same_origin(request)
    attachment = _attachment_or_404(db, attachment_id, user)
    try:
        info = request.app.state.storage.stat(attachment.object_key)
    except StorageError as exc:
        raise HTTPException(status_code=409, detail=f"upload not visible yet: {exc}") from exc

    if attachment.size_bytes and int(info.get("size") or 0) != attachment.size_bytes:
        log.warning("size mismatch attachment=%s expected=%s actual=%s", attachment.id, attachment.size_bytes, info.get("size"))
        raise HTTPException(status_code=400, detail="uploaded size does not match the declared size")

    _apply_object_state(attachment, info)
    db.commit()
    return {"attachment_id": attachment.id, "status": attachment.status, "size": attachment.size_bytes}


@router.get("/api/attachments/{attachment_id}/status")
def attachment_status(
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    attachment = _attachment_or_404(db, attachment_id, user)
    if attachment.status in {"pending_upload", "uploaded"}:
        try:
            _apply_object_state(attachment, request.app.state.storage.stat(attachment.object_key))
            db.commit()
        except StorageError:
            pass
    return {
        "attachment_id": attachment.id,
        "filename": attachment.filename,
        "status": attachment.status,
        "sha256": attachment.sha256,
        "size": attachment.size_bytes,
    }


@router.get("/attachments/{attachment_id}/download")
def download(
    attachment_id: int,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    attachment = _attachment_or_404(db, attachment_id, user)
    storage = request.app.state.storage
    if isinstance(storage, LocalStorage):
        path = storage.resolve(attachment.object_key)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="file is not in storage")
        return FileResponse(path, media_type=attachment.content_type, filename=attachment.filename)
    url = storage.client.generate_presigned_url(
        "get_object",
        Params={
            "Bucket": storage.bucket,
            "Key": attachment.object_key,
            "ResponseContentDisposition": f'attachment; filename="{attachment.filename}"',
            "ResponseContentType": attachment.content_type,
        },
        ExpiresIn=120,
    )
    return RedirectResponse(url, status_code=307)


@router.put("/local-storage/{key:path}")
async def local_upload(
    key: str,
    request: Request,
    db: Session = Depends(get_db),
    user: User = Depends(require_user),
):
    settings = request.app.state.settings
    if settings.storage_backend != "local":
        raise HTTPException(status_code=404)
    if not key.startswith("tickets/"):
        raise HTTPException(status_code=400, detail="invalid object key")

    storage = request.app.state.storage
    buffer = bytearray()
    async for chunk in request.stream():
        buffer.extend(chunk)
        if len(buffer) > settings.max_upload_bytes:
            raise HTTPException(status_code=413, detail="file exceeds the upload limit")
    storage.write(key, bytes(buffer))  # type: ignore[attr-defined]
    return {"ok": True, "size": len(buffer)}
