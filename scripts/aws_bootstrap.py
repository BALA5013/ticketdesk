"""Start TicketDesk in production.

Runs as the systemd ExecStart. Pulls configuration from SSM Parameter Store,
builds the environment, then execs uvicorn so the process is the server itself
(clean signal handling, no wrapper left behind). Secrets never touch disk.
"""

from __future__ import annotations

import os
import sys

import boto3

PARAMETERS = {
    "database_url": ("DATABASE_URL", True),
    "secret_key": ("SECRET_KEY", True),
    "s3_bucket": ("S3_BUCKET", False),
    "s3_region": ("S3_REGION", False),
    "allowed_extensions": ("ALLOWED_EXTENSIONS", False),
    "max_upload_bytes": ("MAX_UPLOAD_BYTES", False),
    "session_https_only": ("SESSION_HTTPS_ONLY", False),
}


def load_configuration() -> dict[str, str]:
    prefix = os.environ.get("SSM_PREFIX", "").rstrip("/")
    region = os.environ.get("AWS_REGION")
    if not prefix:
        raise SystemExit("SSM_PREFIX is not set; check the systemd unit")
    if not region:
        raise SystemExit("AWS_REGION is not set; check the systemd unit")

    client = boto3.client("ssm", region_name=region)
    environment = {
        "APP_ENV": "prod",
        "STORAGE_BACKEND": "s3",
        "PYTHONUNBUFFERED": "1",
    }
    for name, (variable, decrypt) in PARAMETERS.items():
        response = client.get_parameter(Name=f"{prefix}/{name}", WithDecryption=decrypt)
        environment[variable] = response["Parameter"]["Value"]
    return environment


def main() -> None:
    environment = {**os.environ, **load_configuration()}
    argv = [
        sys.executable,
        "-m",
        "uvicorn",
        "app.main:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        "8000",
        "--proxy-headers",
        "--forwarded-allow-ips",
        "127.0.0.1",
    ]
    os.execve(sys.executable, argv, environment)


if __name__ == "__main__":
    main()
