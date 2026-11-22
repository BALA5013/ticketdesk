"""Attachment storage.

Two interchangeable backends implement the same four operations:

* ``local`` - writes under LOCAL_STORAGE_DIR so the app runs with no AWS account.
* ``s3``    - presigned PUT/GET straight to the bucket, uploads never touch EC2.

The browser always uploads directly to the presigned URL, which keeps large
files off the application server in both modes.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Protocol

from ..config import Settings
from ..security import safe_filename


class StorageError(RuntimeError):
    pass


class Storage(Protocol):
    backend: str

    def presign_put(self, key: str, content_type: str, expires: int = 600) -> str: ...

    def presign_get(self, key: str, expires: int = 300) -> str: ...

    def stat(self, key: str) -> dict[str, Any]: ...


def build_object_key(ticket_id: int, filename: str) -> str:
    return f"tickets/{ticket_id}/{uuid.uuid4().hex}-{safe_filename(filename)}"


class LocalStorage:
    backend = "local"

    def __init__(self, base_dir: Path, app_prefix: str = "/local-storage") -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.app_prefix = app_prefix.rstrip("/")

    def resolve(self, key: str) -> Path:
        target = (self.base_dir / key).resolve()
        if target != self.base_dir and self.base_dir not in target.parents:
            raise StorageError("object key escapes the storage root")
        return target

    def presign_put(self, key: str, content_type: str, expires: int = 600) -> str:
        self.resolve(key)
        return f"{self.app_prefix}/{key}"

    def presign_get(self, key: str, expires: int = 300) -> str:
        self.resolve(key)
        return f"{self.app_prefix}/{key}"

    def write(self, key: str, data: bytes) -> None:
        target = self.resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def read(self, key: str) -> bytes:
        return self.resolve(key).read_bytes()

    def stat(self, key: str) -> dict[str, Any]:
        target = self.resolve(key)
        if not target.is_file():
            raise StorageError("object not found")
        return {"size": target.stat().st_size, "tags": {}, "exists": True}


class S3Storage:
    backend = "s3"

    def __init__(self, bucket: str, region: str, client: Any | None = None) -> None:
        if client is None:
            import boto3

            # Pin the regional endpoint: presigning against the global
            # s3.amazonaws.com endpoint yields URLs S3 rejects outside us-east-1.
            client = boto3.client(
                "s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com"
            )
        self.client = client
        self.bucket = bucket

    def presign_put(self, key: str, content_type: str, expires: int = 600) -> str:
        # The bucket policy denies uploads without an explicit SSE header, so
        # the signature must cover it and the browser must send it back.
        return self.client.generate_presigned_url(
            "put_object",
            Params={
                "Bucket": self.bucket,
                "Key": key,
                "ContentType": content_type,
                "ServerSideEncryption": "AES256",
            },
            ExpiresIn=expires,
        )

    def presign_get(self, key: str, expires: int = 300) -> str:
        return self.client.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": key},
            ExpiresIn=expires,
        )

    def stat(self, key: str) -> dict[str, Any]:
        head = self.client.head_object(Bucket=self.bucket, Key=key)
        tags: dict[str, str] = {}
        try:
            response = self.client.get_object_tagging(Bucket=self.bucket, Key=key)
            tags = {t["Key"]: t["Value"] for t in response.get("TagSet", [])}
        except Exception:  # tagging permission is optional for read-only consumers
            tags = {}
        return {
            "size": int(head.get("ContentLength", 0)),
            "content_type": head.get("ContentType"),
            "tags": tags,
            "exists": True,
        }


def build_storage(settings: Settings) -> Storage:
    if settings.storage_backend == "s3":
        return S3Storage(settings.s3_bucket, settings.s3_region)
    return LocalStorage(settings.local_storage_dir)
