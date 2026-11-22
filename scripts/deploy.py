"""Release the current working tree to the TicketDesk EC2 instance.

Flow:
  1. zip app/ + scripts/ + requirements.txt
  2. upload to the artifacts bucket
  3. presign a short-lived GET URL
  4. run an SSM RunCommand on the instance: fetch, unpack, install, seed, restart

No SSH, no keys on the instance, no long-lived URLs.

Usage (values come from `terraform output`):
  python scripts/deploy.py --bucket <artifacts-bucket> --instance-id i-xxxx --region ap-south-1
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parent.parent
INCLUDE = ["app", "scripts", "requirements.txt"]
EXCLUDE_DIRS = {"__pycache__", ".pytest_cache", ".venv", ".data"}
EXCLUDE_SUFFIX = {".pyc", ".pyo", ".db", ".sqlite3"}


def build_archive(destination: Path) -> Path:
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for entry in INCLUDE:
            path = ROOT / entry
            if path.is_file():
                archive.write(path, entry)
                continue
            for file in path.rglob("*"):
                if not file.is_file():
                    continue
                if EXCLUDE_DIRS & set(file.parts):
                    continue
                if file.suffix in EXCLUDE_SUFFIX:
                    continue
                archive.write(file, file.relative_to(ROOT).as_posix())
    return destination


def wait_for_ssm(ssm, instance_id: str, timeout: int = 240) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        page = ssm.describe_instance_information(
            Filters=[{"Key": "InstanceIds", "Values": [instance_id]}]
        )["InstanceInformationList"]
        if page and page[0]["PingStatus"] == "Online":
            print(f"[ssm] {instance_id} is online")
            return
        print("[ssm] waiting for the instance to register...")
        time.sleep(10)
    raise SystemExit("instance did not register with SSM in time")


def run_command(ssm, instance_id: str, commands: list[str], timeout: int = 300) -> None:
    command_id = ssm.send_command(
        InstanceIds=[instance_id],
        DocumentName="AWS-RunShellScript",
        Comment="TicketDesk release",
        Parameters={"commands": commands, "executionTimeout": [str(timeout)]},
        TimeoutSeconds=timeout,
    )["Command"]["CommandId"]

    print(f"[ssm] command {command_id} running")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            invocation = ssm.get_command_invocation(CommandId=command_id, InstanceId=instance_id)
        except ClientError as exc:
            if exc.response["Error"]["Code"] != "InvocationDoesNotExist":
                raise
            time.sleep(5)
            continue

        status = invocation["Status"]
        if status in {"Pending", "InProgress", "Delayed"}:
            time.sleep(5)
            continue

        output = invocation.get("StandardOutputContent", "").strip()
        error = invocation.get("StandardErrorContent", "").strip()
        if output:
            print("---- stdout ----")
            print(output)
        if error:
            print("---- stderr ----")
            print(error)
        if status != "Success":
            raise SystemExit(f"release failed: {status}")
        print(f"[ssm] release finished: {status}")
        return
    raise SystemExit("timed out waiting for the SSM command")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deploy TicketDesk over SSM")
    parser.add_argument("--bucket", required=True, help="artifacts bucket name")
    parser.add_argument("--instance-id", required=True, help="EC2 instance id")
    parser.add_argument("--region", default="ap-south-1")
    parser.add_argument("--ssm-prefix", default="/ticketdesk/dev", help="SSM parameter prefix")
    parser.add_argument("--profile", default=None)
    args = parser.parse_args()

    session = boto3.Session(profile_name=args.profile, region_name=args.region)
    s3 = session.client("s3", endpoint_url=f"https://s3.{args.region}.amazonaws.com")
    ssm = session.client("ssm")

    identity = session.client("sts").get_caller_identity()
    print(f"[aws] acting as {identity['Arn']} in {args.region}")

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    key = f"releases/ticketdesk-{stamp}.zip"

    with tempfile.TemporaryDirectory() as tmp:
        archive = build_archive(Path(tmp) / "ticketdesk.zip")
        size = archive.stat().st_size
        print(f"[pack] {size / 1024:.1f} KB -> s3://{args.bucket}/{key}")
        s3.upload_file(str(archive), args.bucket, key, ExtraArgs={"ServerSideEncryption": "AES256"})

    url = s3.generate_presigned_url(
        "get_object", Params={"Bucket": args.bucket, "Key": key}, ExpiresIn=900
    )

    wait_for_ssm(ssm, args.instance_id)

    commands = [
        "set -euo pipefail",
        "mkdir -p /opt/ticketdesk",
        f'curl -fsSL "{url}" -o /tmp/ticketdesk-release.zip',
        "rm -rf /opt/ticketdesk/app.new && mkdir -p /opt/ticketdesk/app.new",
        "unzip -oq /tmp/ticketdesk-release.zip -d /opt/ticketdesk/app.new",
        "rm -rf /opt/ticketdesk/app && mv /opt/ticketdesk/app.new /opt/ticketdesk/app",
        "chown -R ticketdesk:ticketdesk /opt/ticketdesk/app",
        "/opt/ticketdesk/venv/bin/pip install -q -r /opt/ticketdesk/app/requirements.txt",
        f"cd /opt/ticketdesk/app && SSM_PREFIX={args.ssm_prefix} AWS_REGION={args.region} "
        "/opt/ticketdesk/venv/bin/python -m scripts.seed",
        "systemctl restart ticketdesk",
        "sleep 2",
        "systemctl is-active ticketdesk",
        "curl -fsS http://127.0.0.1:8000/health",
    ]
    run_command(ssm, args.instance_id, commands)
    print(f"[done] release {stamp} is live")
    return 0


if __name__ == "__main__":
    sys.exit(main())
