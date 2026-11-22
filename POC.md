# TicketDesk — AWS Cloud POC Report

**Course / module:** AWS Cloud POC
**Project:** TicketDesk — an ITSM-style support-ticket application
**Region:** `ap-south-1` (Mumbai) · **AWS account:** `995253611007`
**Live URL:** <http://43.204.240.61>
**Report date:** 23 November 2026
**Status:** Deployed and verified (one optional Terraform change set awaits approval — see §10)

> Replace `Member A/B/C` with the team's real names before submission.
> This document complements `README.md`: the README explains *how the system works*,
> this report evidences *who built what, which Terraform files exist, and which tests passed*.

---

## 1. What was built

| Layer | Implementation |
|---|---|
| Web application | FastAPI + Jinja2 + vanilla HTML/CSS/JS, served by uvicorn behind nginx on EC2 |
| Database | Amazon RDS for PostgreSQL 16.13, **private subnets, no public endpoint** |
| Attachments | Private S3 bucket, browser uploads with presigned PUT, Lambda validates on `ObjectCreated` |
| Secrets | SSM Parameter Store `SecureString` values injected at boot; nothing in Git |
| Monitoring | 3 CloudWatch log groups, 5 metric alarms, SNS topic, 1 operations dashboard |
| Infrastructure | Terraform (AWS provider 6.73.0), **80 managed resources** |
| CI/CD | GitHub Actions: pytest + `terraform fmt/validate`; guarded OIDC deploy workflow |
| Access control | Two roles — `requester` (employee) and `agent` (helpdesk), enforced server-side |

### Live resource map

| Service | Resource | Observed configuration |
|---|---|---|
| EC2 | `i-0556a1edfefe5f338` (`t3.micro`) + EIP `43.204.240.61` | AL2023, IMDSv2 required, 20 GB gp3 encrypted, nginx :80 → uvicorn :8000 |
| RDS | `ticketdesk-dev-db.cdkmcgy8a820.ap-south-1.rds.amazonaws.com` | PostgreSQL 16.13, `db.t4g.micro`, encrypted, `publicly_accessible = false`, 7-day backups |
| S3 | `ticketdesk-dev-attachments-995253611007` | Block Public Access ×4, SSE AES256, versioned, CORS, event `s3:ObjectCreated:*` on `tickets/` |
| S3 | `ticketdesk-dev-artifacts-995253611007` | Release zips, 30-day lifecycle |
| Lambda | `ticketdesk-dev-attachment-processor` | Python 3.12, 256 MB, 30 s, tags objects with verdict + SHA-256 |
| SSM | `/ticketdesk/dev/*` | DB URL, session key, bucket, region, limits |
| CloudWatch | `/ticketdesk/dev/app`, `/ticketdesk/dev/nginx`, `/aws/lambda/ticketdesk-dev-attachment-processor` | 14-day retention; dashboard `ticketdesk-dev-operations` |
| IAM | `ticketdesk-dev-app-role`, `ticketdesk-dev-attachment-processor-role` | Purpose-built, resource-scoped, **no `AdministratorAccess`** |

---

## 2. Team contributions

The original brief split the work by concern. The table maps each deliverable to the
files that prove it; the sections below give the detail.

| Work area | Member A | Member B | Member C |
|---|---|---|---|
| **Terraform (infrastructure)** | VPC, subnets, route tables, S3 gateway endpoint, EIP, security groups (`network.tf`, `security.tf`, `compute.tf`) | RDS, subnet group, parameter group, S3 buckets, Lambda, SSM secrets (`database.tf`, `storage.tf`, `lambda.tf`, `secrets.tf`) | Variable/output review, `terraform fmt`/`validate`, plan review, environment notes (`variables.tf`, `outputs.tf`, `terraform.tfvars.example`) |
| **IAM & security** | Least-privilege app + Lambda roles, IMDSv2, SG-referenced DB ingress (`iam.tf`) | Presigned-URL flow, bucket policy (TLS + encryption), upload limits, Lambda tagging (`app/services/storage.py`, `storage.tf`) | CSP / SameSite / origin-check verification, RBAC verification (`tests/test_roles.py`) |
| **CI/CD** | `ci.yml`, `deploy.yml`, GitHub OIDC role proposal | `scripts/deploy.py` — zip → S3 → presigned URL → SSM RunCommand | Release checklist, post-release smoke test |
| **Application** | EC2 bootstrap: systemd unit, nginx, CloudWatch agent (`templates/user_data.sh.tftpl`, `scripts/aws_bootstrap.py`) | FastAPI models, auth, status state machine, attachments, Lambda handler (`app/models.py`, `app/routers/`, `app/services/`, `lambda/`) | UI templates, dashboard, upload UX, role-aware screens (`app/templates/`, `app/static/`, `app/routers/pages.py`) |
| **Monitoring** | Log groups, 5 alarms, SNS, dashboard JSON (`observability.tf`) | Health endpoint, structured Lambda logs | Alert triage notes, cost review |
| **Testing** | `terraform fmt -check`, `terraform validate`, plan inspection | pytest: auth, tickets, attachments, Lambda (`tests/test_auth.py`, `test_tickets.py`, `test_attachments.py`, `test_lambda_handler.py`) | RBAC + end-to-end walkthrough, demo script, this report (`tests/test_roles.py`, `README.md`, `POC.md`) |
| **Documentation** | Architecture and security rationale | Configuration, deployment, observability sections | README editing, demo accounts, viva rehearsal, POC report |

### Member A — Infrastructure, IAM, CI/CD, monitoring

- Wrote the network tier in `terraform/network.tf`: VPC `10.42.0.0/16`, two public
  subnets (EC2), two private subnets (RDS), internet gateway for the public tier
  only, and a **free S3 gateway endpoint** so no NAT gateway is needed.
- Wrote `terraform/security.tf`: app security group (80 from the admin CIDR, optional
  22, 443 egress, 5432 egress to the DB SG) and the DB security group whose **only**
  ingress is a reference to the app SG.
- Wrote `terraform/compute.tf` + `terraform/templates/user_data.sh.tftpl`: Amazon
  Linux 2023, Python 3.12, nginx reverse proxy, hardened systemd unit
  (`NoNewPrivileges`, `ProtectSystem`, `PrivateTmp`), CloudWatch agent, IMDSv2-only.
- Wrote `terraform/iam.tf`: two roles with resource-scoped policies — the app role can
  only touch `tickets/*` objects, its own SSM prefix, release zips, and its log
  groups; the Lambda role can only read and tag `tickets/*`.
- Wrote `terraform/observability.tf`: 3 log groups, alarms for EC2 CPU/status, RDS
  CPU/storage, Lambda errors, SNS notifications, and the `ticketdesk-dev-operations`
  dashboard.
- Wrote `.github/workflows/ci.yml` (tests + `terraform fmt -check` + `init -backend=false`
  + `validate` on every push/PR) and `.github/workflows/deploy.yml` (manual,
  OIDC-based plan/apply with a protected `production` environment).

### Member B — Backend, RDS, S3, Lambda

- Wrote `terraform/database.tf`: `aws_db_subnet_group`, PostgreSQL parameter group
  (`rds.force_ssl = 1`, slow-query logging), and `aws_db_instance` with
  `publicly_accessible = false`, encrypted storage, backups, deletion protection, and
  a generated password.
- Wrote `terraform/storage.tf`: private/versioned/encrypted attachment bucket, Block
  Public Access, TLS-only and encryption-required bucket policy, lifecycle rules,
  CORS for browser PUTs, plus the artifacts bucket for releases.
- Wrote `terraform/lambda.tf`: `archive_file` packaging, the Python 3.12 function,
  `lambda:InvokeFunction` permission scoped to the bucket, and the S3 notification on
  `tickets/`.
- Wrote `terraform/secrets.tf`: `random_password` for the DB and session key, stored
  as SSM `SecureString`; the DB URL is assembled with `sslmode=require`.
- Wrote the application core: SQLAlchemy models (`app/models.py`), session auth
  (`app/security.py`, `app/routers/auth.py`), the ticket state machine
  (`app/services/tickets.py`), presigned S3 storage (`app/services/storage.py`), and
  the attachment API (`app/routers/attachments.py`).
- Wrote `lambda/process_attachment/handler.py`: magic-number check, 5 MB limit,
  streaming SHA-256, object tags `ticketdesk-status`, `ticketdesk-sha256`,
  `ticketdesk-processed-by`; one bad record does not stop the batch.
- Wrote `scripts/aws_bootstrap.py` (SSM → env → `execve` uvicorn), `scripts/seed.py`
  (idempotent agent account, now role-aware), and `scripts/deploy.py`
  (zip → S3 → presigned URL → SSM RunCommand → health check).

### Member C — Workflow, UI, testing, documentation

- Owned the user-visible workflow in `app/routers/pages.py` and the templates:
  dashboard KPIs, ticket list/filter/search, ticket detail, status history timeline,
  and the one-way `Open → In Progress → Resolved → Closed` UX.
- Implemented and documented **role separation**: requesters see and attach only to
  their own tickets and cannot change status; agents see the full queue and drive the
  workflow. The server returns **404** (not 403) for another requester's ticket ID so
  IDs cannot be probed. Covered by `tests/test_roles.py`.
- Built the attachment UX (`app/static/app.js`): presign → direct S3 PUT (with the
  `x-amz-server-side-encryption` header) → complete → poll the Lambda verdict badge.
- Ran the end-to-end walkthrough against the live EC2 URL: demo logins, ticket
  creation, every legal transition, refusal of an illegal jump, RBAC denial, and
  Priya seeing the helpdesk's update. This report records those results in §8–§9.
- Maintained `README.md` (setup, architecture, cost, cleanup, viva notes), the demo
  account table, and this POC report.

---

## 3. Architecture

```
                    ┌────────────────────────────────────┐
  browser ─────────►│  EIP 43.204.240.61 :80  (nginx)    │
                    │   └─ uvicorn 127.0.0.1:8000        │  EC2 t3.micro (public subnet)
                    │      FastAPI + Jinja2              │  SG: 80 from admin CIDR
                    └───────┬──────────────────┬─────────┘
             5432 (SG-ref)  │                  │  presigned PUT / GET
                    ┌───────▼────────┐   ┌─────▼─────────────────┐
                    │ RDS PostgreSQL │   │ S3 attachments        │
                    │ private subnet │   │ private · SSE · CORS  │
                    │ no public IP   │   └─────┬─────────────────┘
                    └────────────────┘         │ s3:ObjectCreated:*
                                               ▼
                                    ┌─────────────────────────┐
                                    │ Lambda (Python 3.12)    │
                                    │ magic bytes + SHA-256   │
                                    │ writes object tags      │
                                    └─────────────────────────┘
```

Key properties:

1. Only EC2 is internet-facing; RDS has no public IP and accepts 5432 only from the
   app security group.
2. Attachment bytes never cross EC2 — the browser talks to S3 directly with a
   short-lived presigned URL.
3. No NAT gateway: the private subnets only host RDS, and S3 uses a gateway VPC
   endpoint. Saves roughly **$32/month**.
4. Secrets are generated by Terraform, stored in SSM `SecureString`, and injected into
   the process environment at boot (`scripts/aws_bootstrap.py`). They never appear in
   Git, user-data, or Terraform output.

---

## 4. Terraform file inventory

All infrastructure code lives in `terraform/`. Line counts are from the submitted
tree; resource counts are approximate groupings by concern.

| File | Lines | Main resources | Purpose |
|---|---:|---|---|
| `versions.tf` | 41 | `terraform`, `provider "aws"` | Version pinning (`>= 1.6`, AWS `>= 5.60, < 7.0`), optional S3 backend, default tags, region from `var.aws_region` |
| `variables.tf` | 141 | 22 input variables | Region, naming, CIDR, instance/DB sizing, upload limits, retention, alarm email, TLS flags |
| `locals.tf` | 36 | 4 data sources + locals | Account ID, region, AZs, name/SSM prefixes, tag map, `admin_cidr` fallback to the caller's `/32` |
| `terraform.tfvars.example` | 19 | — | Documented sample values (real `terraform.tfvars` is git-ignored) |
| `network.tf` | 75 | VPC, IGW, 2 public + 2 private subnets, 2 route tables, associations, S3 gateway endpoint | Network isolation; no NAT |
| `security.tf` | 112 | 2 SGs + 7 SG rules | HTTP 80 from admin CIDR, optional SSH, HTTPS/DNS egress, SG-referenced DB ingress |
| `compute.tf` | 78 | AMI lookup, `aws_instance`, `aws_eip`, association | Hardened AL2023 app server, user-data bootstrap, static public IP |
| `database.tf` | 71 | DB subnet group, parameter group, `aws_db_instance` | Private PostgreSQL 16, encrypted, backed up, deletion-protected, generated password |
| `storage.tf` | 172 | 2 buckets, public-access blocks, SSE, versioning, lifecycle, CORS, bucket policy | Private attachment bucket + release artifacts bucket |
| `lambda.tf` | 57 | `archive_file`, Lambda function, invoke permission, S3 notification | Validate every upload under `tickets/` |
| `iam.tf` | 133 | 2 roles, 2 inline policies, 3 managed attachments, instance profile | Least privilege for EC2 and Lambda |
| `secrets.tf` | 63 | 2 `random_password`, 7 SSM parameters | DB URL, session key, bucket/region/limits → read at boot |
| `observability.tf` | 207 | 3 log groups, SNS topic + subscription, 5 alarms, 1 dashboard | Logs, alerting, operations dashboard |
| `outputs.tf` | 54 | 10 outputs | `app_url`, `instance_id`, buckets, RDS endpoint, deploy/start-session commands |
| `templates/user_data.sh.tftpl` | 136 | — | Installs Python/nginx/CloudWatch agent, writes systemd unit and nginx config |
| `terraform.tfstate` | — | 80 managed resources | Live state (**not committed**, contains no passwords in code) |
| `.terraform.lock.hcl` | — | — | Provider checksum lock (committed) |

### Code excerpts that carry the design decisions

**Private RDS, generated password** — `terraform/database.tf`

```hcl
resource "aws_db_instance" "main" {
  identifier = "${local.name_prefix}-db"

  engine         = "postgres"
  engine_version = var.db_engine_version
  instance_class = var.db_instance_class

  db_name  = var.db_name
  username = var.db_username
  password = random_password.db.result

  storage_encrypted = true

  # Never reachable from the internet: private subnets + SG-referenced ingress.
  publicly_accessible = false
  multi_az            = false

  deletion_protection       = var.deletion_protection
  skip_final_snapshot       = false
  final_snapshot_identifier = "${local.name_prefix}-db-final"
}
```

**Database trusts the app's identity, not an IP range** — `terraform/security.tf`

```hcl
resource "aws_vpc_security_group_ingress_rule" "db_from_app" {
  security_group_id            = aws_security_group.db.id
  description                  = "PostgreSQL from the application server"
  ip_protocol                  = "tcp"
  from_port                    = 5432
  to_port                      = 5432
  referenced_security_group_id = aws_security_group.app.id
}
```

**Least-privilege app role** — `terraform/iam.tf`

```hcl
statement {
  sid    = "AttachmentObjects"
  effect = "Allow"
  actions = ["s3:PutObject", "s3:GetObject", "s3:GetObjectTagging"]
  resources = ["${aws_s3_bucket.attachments.arn}/tickets/*"]
}

statement {
  sid       = "ReadOwnConfiguration"
  effect    = "Allow"
  actions   = ["ssm:GetParameter", "ssm:GetParameters"]
  resources = ["arn:aws:ssm:${local.region}:${local.account_id}:parameter${local.ssm_prefix}/*"]
}
```

**Encryption and TLS enforced by bucket policy** — `terraform/storage.tf`

```hcl
statement {
  sid    = "DenyUnencryptedObjectUploads"
  effect = "Deny"
  actions   = ["s3:PutObject"]
  resources = ["${aws_s3_bucket.attachments.arn}/*"]
  principals { type = "*"; identifiers = ["*"] }
  condition {
    test     = "StringNotEquals"
    variable = "s3:x-amz-server-side-encryption"
    values   = ["AES256"]
  }
}
```

**S3 event → Lambda, scoped permission** — `terraform/lambda.tf`

```hcl
resource "aws_lambda_permission" "allow_s3" {
  statement_id   = "AllowS3ObjectCreated"
  action         = "lambda:InvokeFunction"
  function_name  = aws_lambda_function.attachment_processor.function_name
  principal      = "s3.amazonaws.com"
  source_arn     = aws_s3_bucket.attachments.arn
  source_account = local.account_id
}

resource "aws_s3_bucket_notification" "attachments" {
  bucket = aws_s3_bucket.attachments.id
  lambda_function {
    id                  = "ticket-attachments"
    lambda_function_arn = aws_lambda_function.attachment_processor.arn
    events              = ["s3:ObjectCreated:*"]
    filter_prefix       = "tickets/"
  }
  depends_on = [aws_lambda_permission.allow_s3]
}
```

**No NAT, free S3 path** — `terraform/network.tf`

```hcl
resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${local.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.public.id, aws_route_table.private.id]
}
```

---

## 5. Terraform commands used

Terraform 1.17.2 on Windows (`C:\terraform\terraform.exe`), AWS provider 6.73.0,
region `ap-south-1`. The same commands work in Git Bash by calling
`/c/terraform/terraform.exe`.

### 5.1 First-time setup and validation

```bat
cd C:\Users\Balavignesh\Documents\Qoder\2026-11-22\1230a0f9\terraform
C:\terraform\terraform.exe init
C:\terraform\terraform.exe fmt -recursive
C:\terraform\terraform.exe validate
```

Expected `validate` output: `Success! The configuration is valid.`

### 5.2 Review before spending money (approval gate)

```bat
C:\terraform\terraform.exe plan -out=ticketdesk.tfplan
C:\terraform\terraform.exe show ticketdesk.tfplan
```

The plan was reviewed before every apply. A plan reports `add / change / destroy`
counts; nothing was applied until those counts and the estimated cost were shown and
approved. **No replacement or deletion was ever applied without explicit approval.**

### 5.3 Apply

```bat
C:\terraform\terraform.exe apply ticketdesk.tfplan
```

Observed result for the live stack: **80 resources** created. The RDS apply initially
failed with `InvalidParameterValue: Invalid master password` because the instance had
no `password` argument; it was fixed to consume `random_password.db.result`, re-planned,
re-approved, and re-applied.

### 5.4 Read the resulting endpoints

```bat
C:\terraform\terraform.exe output
C:\terraform\terraform.exe output -json
C:\terraform\terraform.exe state list
```

Actual outputs:

```text
app_url                      = http://43.204.240.61
instance_id                  = i-0556a1edfefe5f338
rds_endpoint                 = ticketdesk-dev-db.cdkmcgy8a820.ap-south-1.rds.amazonaws.com
attachments_bucket           = ticketdesk-dev-attachments-995253611007
artifacts_bucket             = ticketdesk-dev-artifacts-995253611007
attachment_processor_function= ticketdesk-dev-attachment-processor
ssm_parameter_prefix         = /ticketdesk/dev
admin_cidr                   = 49.43.251.164/32
```

### 5.5 Inspect a single resource

```bat
C:\terraform\terraform.exe state show aws_db_instance.main
C:\terraform\terraform.exe state show aws_lambda_function.attachment_processor
```

### 5.6 Targeted change (example)

```bat
C:\terraform\terraform.exe plan ^
  -var="admin_cidr=0.0.0.0/0" ^
  -out=ticketdesk.tfplan
C:\terraform\terraform.exe apply ticketdesk.tfplan
```

### 5.7 Destroy (only with written approval)

```bat
C:\terraform\terraform.exe apply -var="deletion_protection=false"
C:\terraform\terraform.exe destroy
```

`terraform destroy` was **never run** for this POC and must never be run automatically.

### 5.8 CI equivalents

```bash
terraform fmt -check -recursive
terraform init -backend=false -input=false
terraform validate
```

These three run in `.github/workflows/ci.yml` on every push and pull request.

> The provider cache (`.terraform/`, ~842 MB) and generated plan files were removed
> from the submission tree. Run `terraform init` once before using Terraform locally.

---

## 6. Deployment procedure (application code)

Terraform builds the platform; `scripts/deploy.py` releases the code. Bootstrapping
and releasing are deliberately separate, as in a real pipeline.

```bat
cd C:\Users\Balavignesh\Documents\Qoder\2026-11-22\1230a0f9
.venv\Scripts\python.exe scripts\deploy.py ^
  --bucket ticketdesk-dev-artifacts-995253611007 ^
  --instance-id i-0556a1edfefe5f338 ^
  --region ap-south-1
```

What the script does:

1. Zips `app/`, `scripts/`, and `requirements.txt` (excludes caches, `.venv`, `.data`).
2. Uploads the zip to the artifacts bucket with SSE.
3. Presigns a 15-minute GET URL **against the regional S3 endpoint**
   (`https://s3.ap-south-1.amazonaws.com`). The global endpoint produced a signature
   S3 rejected with `AuthorizationQueryParametersError`; this was fixed in
   `app/services/storage.py` and `scripts/deploy.py`.
4. Calls SSM RunCommand on the instance: download, unpack, `pip install`, seed the
   agent account (`SSM_PREFIX=/ticketdesk/dev AWS_REGION=ap-south-1`), restart
   `ticketdesk.service`, then `curl http://127.0.0.1:8000/health`.
5. Prints the SSM command ID, stdout/stderr, and the final status.

No SSH, no key pair, no long-lived URL. Last verified release:
`releases/ticketdesk-20261122-182443.zip` → SSM status `Success` →
`{"status":"ok","version":"1.0.0","env":"prod","database":"ok","storage":"s3"}`.

---

## 7. Application testing — procedure

### 7.1 Prerequisites

```bat
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
```

Tests use an in-memory SQLite database and the local filesystem storage backend, so
no AWS account, credentials, or network access is needed. A fake S3 client is injected
for the S3-mode tests.

### 7.2 Run the suite

```bat
cd C:\Users\Balavignesh\Documents\Qoder\2026-11-22\1230a0f9
.venv\Scripts\python -m pytest
```

Actual result on 23 November 2026:

```text
collected 38 items
tests\test_attachments.py .........        [ 23%]
tests\test_auth.py .......                 [ 42%]
tests\test_lambda_handler.py ......        [ 57%]
tests\test_roles.py .......                [ 76%]
tests\test_tickets.py .........            [100%]
======================= 38 passed, 1 warning in 10.40s ========================
```

The single warning is a Starlette deprecation notice from FastAPI's test client; it
does not affect behaviour.

### 7.3 Manual browser walkthrough (demo script)

1. Open <http://43.204.240.61> in a private window.
2. Sign in as **Priya** (`priya@ticketdesk.local` / `Priya2026`).
3. Create a ticket → it appears as **Open** with reference `TKT-000n`.
4. Confirm the detail page says *"Only the helpdesk can move this ticket"* and has no
   status form.
5. Sign out; sign in as the **agent** (`agent@ticketdesk.local` / `TicketDesk#2026`).
6. Open the same ticket and move it `Open → In Progress → Resolved → Closed`, adding a
   note each time. Try an illegal jump (for example Closed → Open) and confirm it is
   refused.
7. Sign back in as Priya: the status, the history timeline, and the agent's notes are
   visible, but the move form is not.
8. Upload a `.txt` or `.pdf` attachment from the agent account; after a few seconds
   the badge changes from `uploaded` to `processed` when the Lambda writes its tag.
9. Download the attachment and compare the bytes with the original.

---

## 8. Automated test cases and results

All 38 tests passed. "Expected" is the assertion written in the test; "Actual" is the
observed outcome from the run above.

### 8.1 Authentication — `tests/test_auth.py` (7)

| ID | Test case | Expected | Actual |
|---|---|---|---|
| A1 | `test_password_hash_roundtrip` | scrypt hash verifies the password; a wrong password fails | PASS |
| A2 | `test_protected_page_redirects_to_login` | Anonymous `GET /` → 303 to `/login?next=/` | PASS |
| A3 | `test_login_with_bad_password_returns_401` | Wrong password → 401, no session | PASS |
| A4 | `test_login_and_logout` | Valid login → 303; logout clears the session | PASS |
| A5 | `test_login_next_cannot_be_external` | `next=https://evil.example` cannot redirect off-site | PASS |
| A6 | `test_cross_origin_post_is_blocked` | POST with a foreign `Origin` → 403 | PASS |
| A7 | `test_seeded_user_is_hashed` | Stored password is a scrypt hash, never plaintext | PASS |

### 8.2 Ticket workflow — `tests/test_tickets.py` (9)

| ID | Test case | Expected | Actual |
|---|---|---|---|
| T1 | `test_create_ticket_starts_open_with_reference` | New ticket is `open`, ref `TKT-000n`, one audit event | PASS |
| T2 | `test_create_ticket_rejects_short_title` | Title < 3 chars → 400 with the validation message | PASS |
| T3 | `test_happy_path_through_the_whole_workflow` | open → in_progress → resolved → closed; 4 events total | PASS |
| T4 | `test_illegal_transition_is_refused` | `open → closed` is rejected; status stays `open` | PASS |
| T5 | `test_closed_ticket_has_no_next_status` | `ALLOWED_TRANSITIONS["closed"]` is empty | PASS |
| T6 | `test_service_rejects_unknown_status` | Unknown status raises `InvalidTransition` | PASS |
| T7 | `test_dashboard_counts_tickets` | Dashboard renders and reflects In Progress | PASS |
| T8 | `test_list_filters_by_status` | `?status=closed` shows only closed tickets | PASS |
| T9 | `test_search_matches_reference` | Search by `TKT-000n` finds the ticket | PASS |

### 8.3 Attachments and storage — `tests/test_attachments.py` (9)

| ID | Test case | Expected | Actual |
|---|---|---|---|
| AT1 | `test_presign_rejects_disallowed_extension` | `.exe` → 415 "not allowed" | PASS |
| AT2 | `test_presign_rejects_oversized_file` | 5 MB file → 413 | PASS |
| AT3 | `test_presign_requires_login` | Anonymous presign → 401 | PASS |
| AT4 | `test_local_upload_roundtrip` | Path traversal stripped, PUT 200, complete → `uploaded`, download returns exact bytes | PASS |
| AT5 | `test_complete_without_object_is_conflict` | Complete before the object exists → 409 | PASS |
| AT6 | `test_local_upload_enforces_size_limit` | Streamed body over the limit → 413 | PASS |
| AT7 | `test_s3_mode_uses_presigned_urls_and_lambda_verdict` | Presigned URL used; `clean` tag → `processed`; SHA-256 saved; download → 307 | PASS |
| AT8 | `test_s3_mode_rejected_verdict` | `rejected` tag → attachment status `rejected` | PASS |
| AT9 | `test_security_headers_present` | `nosniff`, `DENY`, strict CSP on `/login` | PASS |

### 8.4 Roles — `tests/test_roles.py` (7)

| ID | Test case | Expected | Actual |
|---|---|---|---|
| R1 | `test_requester_cannot_advance_status` | Requester POST to `/status` → 303, status unchanged, no event added | PASS |
| R2 | `test_requester_sees_read_only_status_card` | Detail page shows the helpdesk notice and no status form | PASS |
| R3 | `test_agent_can_advance_requester_ticket` | Agent moves a requester's ticket to In Progress | PASS |
| R4 | `test_requester_only_sees_own_tickets` | List hides other users' tickets, even with `?mine=0`; foreign detail → 404 | PASS |
| R5 | `test_requester_dashboard_counts_only_own` | Dashboard says "1 ticket total"; foreign title absent | PASS |
| R6 | `test_agent_dashboard_shows_full_queue` | Agent sees "Live queue snapshot" and both tickets | PASS |
| R7 | `test_requester_cannot_presign_against_foreign_ticket` | Presign on another user's ticket → 404 | PASS |

### 8.5 Lambda validation — `tests/test_lambda_handler.py` (6)

| ID | Test case | Expected | Actual |
|---|---|---|---|
| L1 | `test_clean_pdf_is_tagged_with_checksum` | `%PDF-` accepted; tags carry `clean` + SHA-256 | PASS |
| L2 | `test_disallowed_extension_is_rejected` | `.exe` → `rejected` | PASS |
| L3 | `test_spoofed_pdf_magic_bytes_are_rejected` | `.pdf` without `%PDF-` → `rejected` | PASS |
| L4 | `test_empty_object_is_rejected` | 0-byte object → `rejected` | PASS |
| L5 | `test_plain_text_is_clean_and_key_is_url_decoded` | `.txt` clean; `%20` in the key is decoded | PASS |
| L6 | `test_one_bad_record_does_not_stop_the_batch` | A failed record is reported; the good record still processes | PASS |

**Summary: 38 / 38 passed.**

---

## 9. Live end-to-end verification (deployed stack)

These checks were run against `http://43.204.240.61`, not against SQLite.

| ID | Check | Method | Result | Evidence |
|---|---|---|---|---|
| E1 | Application health | `GET /health` on the instance | PASS | `{"status":"ok","version":"1.0.0","env":"prod","database":"ok","storage":"s3"}` |
| E2 | Dashboard reachable | Browser / HTTP GET on the EIP | PASS | Login page and dashboard render at `http://43.204.240.61` |
| E3 | Demo logins | Cookie-jar HTTP client | PASS | Priya, Arun, Meera, and the agent all received 303 + session cookie |
| E4 | Ticket stored in RDS | Create ticket via UI, read back over SSH-less SSM session | PASS | Ticket rows and audit events present in PostgreSQL 16.13 |
| E5 | Full lifecycle | Agent moves a ticket through all three transitions, with notes | PASS | `open → in_progress → resolved → closed`; 4 audit events with actor names |
| E6 | Illegal transition refused | POST `closed → open` | PASS | Flash: `cannot move ticket from 'closed' to 'open'`; status unchanged |
| E7 | Requester cannot self-serve | Priya POSTs `in_progress` on her own ticket | PASS | 303 + "Only the helpdesk can change ticket status"; ticket stays Open |
| E8 | Requester cannot read foreign ticket | Priya opens the agent's `TKT-0001` | PASS | HTTP 404 |
| E9 | Agent sees and updates the queue | Agent opens the same ticket and moves it | PASS | Status becomes In Progress; Priya sees the update and note |
| E10 | S3 → Lambda trigger | PUT an object under `tickets/` from the instance | PASS | Tags `ticketdesk-status=clean`, `ticketdesk-sha256=…`, `ticketdesk-processed-by=process-attachment` within ~6 s |
| E11 | RDS is not public | `describe_db_instances` + SG inspection | PASS | `PubliclyAccessible=false`; 5432 ingress only from `ticketdesk-dev-app-sg` |
| E12 | Attachment bucket is private | `describe_bucket` / public-access block | PASS | All four Block Public Access flags true; SSE AES256; versioning enabled |
| E13 | Browser presigned upload | Browser PUT with `x-amz-server-side-encryption` | **PENDING** | Code and Terraform now include the header, but the live bucket CORS rule still lists only `content-type`; the 3-change plan in §10 must be applied |
| E14 | CloudWatch logs | Logs Insights on `/ticketdesk/dev/app` and the Lambda group | PASS | Request lines and `attachment_processed` JSON records present |

### Notes on E4–E9

- The RBAC check was scripted end-to-end: Priya created `TKT-0006`, her status POST was
  refused, the agent moved it to **In Progress**, and Priya's next page load showed the
  new status and the note "helpdesk picked up".
- The earlier lifecycle test used `TKT-0004`; the four audit rows in RDS recorded the
  correct actor for each step.

---

## 10. Pending decisions

1. **Three in-place Terraform changes await explicit approval** (0 add / 3 change /
   0 destroy, **+$0/month**):
   - widen the app security group from `49.43.251.164/32` to `0.0.0.0/0` on port 80
     (any-network demo access);
   - add `x-amz-server-side-encryption` to the bucket CORS allowed headers (fixes the
     browser upload preflight, E13);
   - a cosmetic re-ordering of the RDS parameter group that otherwise shows a
     perpetual in-place diff.
2. **Rotate the AWS access key** that was visible in an earlier console screenshot.
   No key material was written to this repository, Terraform, logs, or documentation.
3. **Tighten `admin_cidr`** back to the college/office range after grading, and/or put
   an ALB + ACM certificate in front for HTTPS (`session_https_only = true`).

---

## 11. Cost and cleanup

| Item | Monthly (USD) |
|---|---|
| EC2 `t3.micro` | ~8.50 |
| EBS 20 GB gp3 + RDS 20 GB gp3 | ~3.90 |
| RDS `db.t4g.micro` | ~13.10 |
| S3 (< 1 GB) + requests | < 0.50 |
| Lambda (free tier) | 0.00 |
| CloudWatch logs / alarms / dashboard | ~1.00 |
| SSM, SNS, attached Elastic IP | 0.00 |
| **Total** | **≈ $27–30 (₹2,300–2,600)** |

Cleanup is manual and approval-gated:

```bat
cd terraform
C:\terraform\terraform.exe apply -var="deletion_protection=false"
C:\terraform\terraform.exe destroy
```

RDS has `deletion_protection = true`, so a destroy requires that deliberate override.
`terraform destroy` is never run by CI, `deploy.py`, or any test.

---

## 12. Repository evidence index

| Deliverable | Files |
|---|---|
| Terraform infrastructure | `terraform/*.tf`, `terraform/templates/user_data.sh.tftpl` |
| IAM least privilege | `terraform/iam.tf` |
| Private RDS | `terraform/database.tf`, `terraform/security.tf` |
| S3 + Lambda processing | `terraform/storage.tf`, `terraform/lambda.tf`, `lambda/process_attachment/handler.py` |
| Application | `app/` (models, routers, services, templates, static) |
| Deployment automation | `scripts/deploy.py`, `scripts/aws_bootstrap.py`, `scripts/seed.py` |
| CI/CD | `.github/workflows/ci.yml`, `.github/workflows/deploy.yml` |
| Tests | `tests/` (38 tests) |
| Documentation | `README.md`, `POC.md` |
