"""Unit tests for the S3-triggered attachment Lambda.

The boto3 client is replaced by a fake, so the tests run offline and stay fast.
"""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path

HANDLER_PATH = Path(__file__).resolve().parents[1] / "lambda" / "process_attachment" / "handler.py"
_spec = importlib.util.spec_from_file_location("attachment_handler", HANDLER_PATH)
handler_module = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(handler_module)


class FakeS3:
    def __init__(self, objects: dict[str, bytes]) -> None:
        self.objects = objects
        self.tags: dict[str, dict[str, str]] = {}

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self.objects[Key])}

    def get_object(self, Bucket, Key, Range=None):
        data = self.objects[Key]
        return {"Body": io.BytesIO(data[:16] if Range else data)}

    def put_object_tagging(self, Bucket, Key, Tagging):
        self.tags[Key] = {item["Key"]: item["Value"] for item in Tagging["TagSet"]}


def event_for(key: str) -> dict:
    return {
        "Records": [
            {"s3": {"bucket": {"name": "ticketdesk-test"}, "object": {"key": key.replace(" ", "+")}}}
        ]
    }


def test_clean_pdf_is_tagged_with_checksum(monkeypatch):
    fake = FakeS3({"tickets/1/abc-report.pdf": b"%PDF-1.7\nbody"})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    result = handler_module.handler(event_for("tickets/1/abc-report.pdf"))

    assert result["failures"] == []
    assert result["processed"][0]["status"] == "clean"
    tags = fake.tags["tickets/1/abc-report.pdf"]
    assert tags["ticketdesk-status"] == "clean"
    assert len(tags["ticketdesk-sha256"]) == 64


def test_disallowed_extension_is_rejected(monkeypatch):
    fake = FakeS3({"tickets/2/evil.exe": b"MZ\x90\x00"})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    result = handler_module.handler(event_for("tickets/2/evil.exe"))

    assert result["processed"][0]["status"] == "rejected"
    assert "not allowed" in result["processed"][0]["reason"]


def test_spoofed_pdf_magic_bytes_are_rejected(monkeypatch):
    fake = FakeS3({"tickets/3/fake.pdf": b"<html>not a pdf</html>"})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    result = handler_module.handler(event_for("tickets/3/fake.pdf"))

    assert result["processed"][0]["status"] == "rejected"
    assert "signature" in result["processed"][0]["reason"]


def test_empty_object_is_rejected(monkeypatch):
    fake = FakeS3({"tickets/4/empty.txt": b""})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    result = handler_module.handler(event_for("tickets/4/empty.txt"))

    assert result["processed"][0]["status"] == "rejected"


def test_plain_text_is_clean_and_key_is_url_decoded(monkeypatch):
    fake = FakeS3({"tickets/5/my notes.txt": b"hello"})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    result = handler_module.handler(event_for("tickets/5/my notes.txt"))

    assert result["processed"][0]["key"] == "tickets/5/my notes.txt"
    assert result["processed"][0]["status"] == "clean"


def test_one_bad_record_does_not_stop_the_batch(monkeypatch):
    fake = FakeS3({"tickets/6/good.txt": b"ok"})
    monkeypatch.setattr(handler_module, "s3_client", lambda: fake)

    event = {"Records": event_for("tickets/6/missing.txt")["Records"] + event_for("tickets/6/good.txt")["Records"]}
    result = handler_module.handler(event)

    assert len(result["processed"]) == 1
    assert len(result["failures"]) == 1
