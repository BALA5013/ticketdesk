"""TicketDesk attachment processor.

Invoked by the S3 bucket notification for every ObjectCreated event under
tickets/. It is deliberately outside the VPC: it only needs S3, so it avoids a
NAT gateway (~$32/month) and RDS exposure. Results are written back as object
tags, which the application reads on its next status poll.

Verdicts:
  ticketdesk-status=clean     -> magic bytes and limits look right
  ticketdesk-status=rejected  -> wrong type, empty or over the size limit
Tags also carry ticketdesk-sha256 for integrity checks.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import urllib.parse

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)

MAX_BYTES = int(os.environ.get("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
ALLOWED_EXTENSIONS = {
    part.strip().lower()
    for part in os.environ.get("ALLOWED_EXTENSIONS", ".pdf,.png,.jpg,.jpeg,.txt,.csv,.log").split(",")
    if part.strip()
}

MAGIC = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}

_s3 = None


def s3_client():
    global _s3
    if _s3 is None:
        _s3 = boto3.client("s3")
    return _s3


def _extension(key: str) -> str:
    name = key.rsplit("/", 1)[-1]
    _, dot, ext = name.rpartition(".")
    return f".{ext.lower()}" if dot else ""


def _verdict(ext: str, size: int, head: bytes) -> tuple[str, str]:
    if ext not in ALLOWED_EXTENSIONS:
        return "rejected", f"extension {ext or 'unknown'} not allowed"
    if size == 0:
        return "rejected", "empty object"
    if size > MAX_BYTES:
        return "rejected", f"object exceeds {MAX_BYTES} bytes"
    expected = MAGIC.get(ext)
    if expected and not any(head.startswith(sig) for sig in expected):
        return "rejected", f"content does not match {ext} signature"
    return "clean", "ok"


def process_record(record: dict, client=None) -> dict:
    client = client or s3_client()
    bucket = record["s3"]["bucket"]["name"]
    key = urllib.parse.unquote_plus(record["s3"]["object"]["key"])

    head = client.head_object(Bucket=bucket, Key=key)
    size = int(head["ContentLength"])
    body = client.get_object(Bucket=bucket, Key=key, Range="bytes=0-15")["Body"].read(16)

    digest = hashlib.sha256()
    stream = client.get_object(Bucket=bucket, Key=key)["Body"]
    for chunk in iter(lambda: stream.read(65536), b""):
        digest.update(chunk)

    ext = _extension(key)
    status, reason = _verdict(ext, size, body)

    client.put_object_tagging(
        Bucket=bucket,
        Key=key,
        Tagging={
            "TagSet": [
                {"Key": "ticketdesk-status", "Value": status},
                {"Key": "ticketdesk-sha256", "Value": digest.hexdigest()},
                {"Key": "ticketdesk-processed-by", "Value": "process-attachment"},
            ]
        },
    )
    result = {
        "bucket": bucket,
        "key": key,
        "size": size,
        "extension": ext,
        "status": status,
        "reason": reason,
        "sha256": digest.hexdigest(),
    }
    logger.info(json.dumps({"event": "attachment_processed", **result}))
    return result


def handler(event, context=None):
    results = []
    failures = []
    for record in event.get("Records", []):
        try:
            results.append(process_record(record))
        except Exception as exc:  # keep other records moving, report the bad one
            key = record.get("s3", {}).get("object", {}).get("key", "unknown")
            logger.exception("attachment processing failed key=%s", key)
            failures.append({"itemIdentifier": key, "error": str(exc)})
    return {"processed": results, "failures": failures}
