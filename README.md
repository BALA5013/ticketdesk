# TicketDesk

A small ITSM-style ticket tracker for the AWS cloud module. Users sign in, raise
tickets, move them through a strict status workflow, watch a summary dashboard and
attach evidence files. Attachments go straight to S3 with presigned URLs and are
validated by an S3-triggered Lambda.

The application is plain **FastAPI + Jinja2 + vanilla HTML/CSS/JS**; there is no
frontend framework and no API Gateway.

## Live deployment

| Item | Value |
|---|---|
| Web UI | <http://43.204.240.61> |
| Health check | <http://43.204.240.61/health> → `{"status":"ok","version":"1.0.0","env":"prod","database":"ok","storage":"s3"}` |
| Region / account | `ap-south-1` / `995253611007` |
| EC2 instance | `i-0556a1edfefe5f338` (`t3.micro`) with Elastic IP `43.204.240.61` |
| RDS | `ticketdesk-dev-db.cdkmcgy8a820.ap-south-1.rds.amazonaws.com` (private) |

Sign in with the demo accounts in §4. The instance security group allows port 80
only from the configured `admin_cidr`; widen it deliberately for a demo and narrow
it again afterwards.

---

## 1. What is implemented

| Requirement | Where it lives |
|---|---|
| Login | `app/routers/auth.py`, scrypt hashes in `app/security.py`, signed session cookie |
| Create / view tickets | `app/routers/pages.py`, `app/services/tickets.py` |
| Role separation (requester vs helpdesk agent) | `User.role` in `app/models.py`, gates in `app/routers/pages.py` |
| Status workflow Open → In Progress → Resolved → Closed | `ALLOWED_TRANSITIONS` state machine in `app/services/tickets.py` |
| Ticket summary dashboard | `dashboard_metrics()` + `app/templates/dashboard.html` |
| File attachments | `app/routers/attachments.py` (presigned S3), `lambda/process_attachment/handler.py` |
| EC2 for the application | `terraform/compute.tf`, nginx + systemd, managed through SSM |
| Private RDS | `terraform/database.tf` – `publicly_accessible = false`, private subnets |
| S3 for attachments | `terraform/storage.tf` – private, versioned, encrypted, CORS for browser PUT |
| Lambda on S3 ObjectCreated | `terraform/lambda.tf` + `aws_s3_bucket_notification` |
| IAM roles, least privilege | `terraform/iam.tf` – two purpose-built roles, no `*` resources |
| CloudWatch logs + monitoring | `terraform/observability.tf` – 3 log groups, 5 alarms, 1 dashboard |
| Terraform IaC | `terraform/` – 80 resources, validated, plan committed to review |
| CI/CD | `.github/workflows/ci.yml` (always), `deploy.yml` (guarded, OIDC) |

---

## 2. Architecture

```
                       ┌──────────────────────────────┐
   Browser  ──────────►│ Elastic IP :80  (nginx)      │
                       │  └─ uvicorn 127.0.0.1:8000   │  EC2 t3.micro, public subnet
                       │     FastAPI + Jinja2         │  SG: 80 from admin /32 only
                       └───────┬──────────────┬───────┘
                    5432 (SG-ref)│              │ presigned PUT / GET (no file bytes through EC2)
                       ┌────────▼───────┐   ┌──▼──────────────────┐
                       │ RDS PostgreSQL │   │ S3 attachments      │
                       │ private subnet │   │ private, SSE, CORS  │
                       │ no public IP   │   └──┬──────────────────┘
                       └────────────────┘      │ s3:ObjectCreated:*
                                               ▼
                                     ┌──────────────────────┐
                                     │ Lambda (Python 3.12) │
                                     │ magic bytes + sha256 │
                                     │ writes object tags   │
                                     └──────────────────────┘
```

* Only the EC2 instance is internet-facing, and only from `admin_cidr` (defaults to
  the public IP of whoever runs `terraform plan`, as a `/32`).
* RDS is never public: private subnets, no internet gateway route, and its security
  group accepts 5432 **only** from the application security group.
* No NAT gateway. Nothing in the private subnets needs outbound internet; S3 uses a
  free gateway VPC endpoint. This saves roughly **$32/month**.
* Secrets are `SecureString` parameters in SSM, read at boot by
  `scripts/aws_bootstrap.py`. Passwords never appear in the repository, user-data,
  or Terraform output.

---

## 3. Repository layout

```
app/                     FastAPI application (routers, services, models, templates, static)
lambda/process_attachment/  S3-triggered handler (no external dependencies)
scripts/                 run_local, seed, aws_bootstrap, deploy
tests/                   38 pytest tests (HTTP flows, roles, Lambda unit tests)
terraform/               VPC, EC2, RDS, S3, Lambda, IAM, CloudWatch, SSM
.github/workflows/       CI and guarded deploy
samples/                 demo attachment
README.md                Setup, architecture, cost, cleanup, viva notes
POC.md                   Submission report: contributions, Terraform inventory, test evidence
```

---

## 4. Run locally (Windows)

```cmd
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy .env.example .env
.venv\Scripts\python -m scripts.seed
.venv\Scripts\python -m uvicorn app.main:create_app --factory --port 8000
```

Or just `scripts\run_local.cmd` (creates the venv, .env and seed account, then serves).
Bash/macOS users: `./scripts/run_local.sh`.

Open <http://127.0.0.1:8000> and sign in with
`agent@ticketdesk.local` / `TicketDesk#2026` (change via `SEED_ADMIN_*` in `.env`).

### Demo accounts (dev deployment)

| Name | Email | Password | Role | Use |
|---|---|---|---|---|
| Demo Agent | `agent@ticketdesk.local` | `TicketDesk#2026` | agent | sees the whole queue, moves status, seeded by `scripts/seed.py` |
| Priya Raman | `priya@ticketdesk.local` | `Priya2026` | requester | raises tickets, tracks only her own |
| Arun Kumar | `arun@ticketdesk.local` | `Arun2026` | requester | raises tickets, tracks only his own |
| Meera Iyer | `meera@ticketdesk.local` | `Meera2026` | requester | raises tickets, tracks only her own |

The three employee rows are demo data for the POC (scrypt-hashed in RDS, same
`users` table). In a real deployment accounts come from the company IdP or an
admin screen; there is deliberately no public sign-up route.

### Roles

Two roles are stored on `users.role` and enforced server-side (the templates only
hide controls — they are not the security boundary):

| Capability | requester (employee) | agent (helpdesk) |
|---|---|---|
| Sign in, create a ticket | yes | yes |
| See the ticket list / dashboard | **own tickets only** | full queue |
| Open a ticket page | own tickets; others return **404** | any ticket |
| Move Open → In Progress → Resolved → Closed | **no** — POST is refused with a flash message | yes |
| Attach / download files | own tickets only | any ticket |

Requesters get a 404 rather than a 403 for other people's ticket IDs, so they cannot
probe which IDs exist. `tests/test_roles.py` covers each row of this table.
Databases created before roles existed are upgraded in place by
`_add_missing_user_role()` in `app/db.py` (adds the column with default
`requester`); `scripts/seed.py` promotes the seeded agent account to `agent`.

Local mode uses SQLite and a filesystem storage backend, so no AWS account is
required. In local mode an attachment stops at status **uploaded** — there is no
buckets and no Lambda. Against real S3 it reaches **processed** or **rejected**.

### Tests

```cmd
.venv\Scripts\python -m pytest
```

38 tests cover: password hashing, login/logout, protected routes, open-redirect
guard, cross-origin POST rejection, ticket creation validation, every legal status
transition, refusal of illegal jumps (`open → closed`), dashboard metrics, list
filters and search, role separation (requester cannot move status, cannot read
another user's ticket, sees only own dashboard/list/attachments), presign
validation (type, size, path traversal), local upload round-trip, S3 mode with a
fake client, Lambda verdicts (clean / rejected / spoofed magic bytes / empty /
partial batch failure) and security headers.

---

## 5. Configuration

All settings are environment variables; `.env` is only a local convenience and is
git-ignored. Real environment variables always win.

| Variable | Purpose |
|---|---|
| `APP_ENV` | `dev` or `prod` (prod refuses to start without `SECRET_KEY`) |
| `SECRET_KEY` | signs the session cookie |
| `DATABASE_URL` | SQLite locally, `postgresql+psycopg://…` in production |
| `STORAGE_BACKEND` | `local` or `s3` |
| `S3_BUCKET`, `S3_REGION` | attachment bucket |
| `MAX_UPLOAD_BYTES`, `ALLOWED_EXTENSIONS` | enforced by the app **and** the Lambda |
| `SESSION_HTTPS_ONLY` | set `true` once TLS is terminated in front of the app |

---

## 6. Infrastructure

```cmd
cd terraform
C:\terraform\terraform.exe init
C:\terraform\terraform.exe plan -out ticketdesk.tfplan
C:\terraform\terraform.exe apply ticketdesk.tfplan
```

`admin_cidr` defaults to your current public IP as a `/32`. To widen or change it:

```hcl
admin_cidr = "203.0.113.0/24"
```

### Security decisions worth defending

| Decision | Reason |
|---|---|
| SG-referenced ingress on RDS, no CIDR | The database trusts the app's identity, not an IP range |
| No NAT gateway | Private subnets only hold RDS; S3 uses a free gateway endpoint |
| Presigned uploads | EC2 never buffers file bytes, so a 5 MB upload costs the instance nothing |
| IMDSv2 required | Blocks SSRF-style credential theft against the instance |
| Session Manager instead of SSH | No port 22 by default, no key pair to leak |
| Two narrow IAM roles | App: `s3:*` on `tickets/*` + `ssm:GetParameter` on its prefix. Lambda: read + tag only |
| Encryption everywhere | EBS, RDS, S3 (SSE), TLS-only bucket policy |
| Strict CSP + SameSite=Lax + Origin check | XSS/CSRF defence in depth |
| Bucket policy denies non-TLS and unencrypted PUTs | Prevents silent downgrade |

### Estimated cost (ap-south-1, on-demand, 730 h/month)

| Item | Monthly (USD) |
|---|---|
| EC2 t3.micro | ~8.50 |
| EBS 20 GB gp3 + 20 GB RDS gp3 | ~3.90 |
| RDS db.t4g.micro | ~13.10 |
| S3 (<1 GB) | <0.50 |
| Lambda (free tier) | 0.00 |
| CloudWatch logs/alarms/dashboard | ~1.00 |
| SSM, SNS, Elastic IP (attached) | 0.00 |
| **Total** | **≈ $27–30 (₹2,300–2,600)** |

Destroying the stack removes the cost. RDS has `deletion_protection = true`, so a
destroy requires flipping that variable deliberately.

---

## 7. Deploy the application

`terraform apply` builds the platform but **not** the code — bootstrapping and
releasing are separate steps, which is what a real pipeline does.

```cmd
python scripts\deploy.py ^
  --bucket ticketdesk-dev-artifacts-<account-id> ^
  --instance-id i-0123456789abcdef0 ^
  --region ap-south-1
```

`terraform output deploy_command` prints the exact line.

What it does: zips `app/` + `scripts/` → uploads to the artifacts bucket →
presigns a 15-minute URL → SSM RunCommand on the instance (download, unpack,
`pip install`, seed the account, `systemctl restart ticketdesk`, call `/health`).
No SSH and no long-lived URLs.

First sign-in after deploy uses `SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` from the
instance environment (defaults in `terraform/variables.tf` and `.env.example`).
Change the password before any shared demo.

---

## 8. CI/CD

* **`ci.yml`** runs on every push and PR: pytest on Python 3.12, `terraform fmt -check`,
  `terraform init -backend=false`, `terraform validate`. No AWS credentials needed.
* **`deploy.yml`** is manual (`workflow_dispatch`). It assumes an IAM role through
  GitHub OIDC, that role is *not* created by this stack on purpose — creating it would
  be an IAM change. To enable it: configure the S3 backend, create a role that trusts
  `token.actions.githubusercontent.com` for this repository, allow
  `s3:PutObject`/`ssm:SendCommand`/`ssm:GetCommandInvocation` on this stack's
  resources, then set the repository variable `AWS_DEPLOY_ROLE_ARN` and protect the
  `production` environment with required reviewers.

Recommended branch rule: `main` protected, PR requires CI, deploy only from `main`.

---

## 9. Observability

| Signal | Where |
|---|---|
| Application logs | `/ticketdesk/dev/app` (CloudWatch agent tails `/var/log/ticketdesk/app.log`) |
| nginx access/error | `/ticketdesk/dev/nginx` |
| Lambda logs | `/aws/lambda/ticketdesk-dev-attachment-processor` |
| Dashboard | CloudWatch → `ticketdesk-dev-operations` |
| Alarms | EC2 CPU > 80 % (10 min), EC2 status check, RDS CPU > 80 % (10 min), RDS free storage < 2 GB, Lambda errors ≥ 1 |

Set `alarm_email` to receive SNS notifications. SQL statements slower than 1 s are
logged by the parameter group (`log_min_duration_statement = 1000`).

Useful query for the viva:

```
fields @timestamp, @message
| filter @logStream like /attachment/
| filter @message like /attachment_processed/
| sort @timestamp desc
| limit 20
```

Every Lambda run logs one JSON line with `bucket`, `key`, `size`, `status`,
`reason` and `sha256`.

---

## 10. Contribution table

| Area | Member A(BALAVIGNESH K) | Member B(SRINATH RAGHAV S)| Member C(ANISHKUMAR S) |
|---|---|---|---|
| Infrastructure & Terraform | VPC, subnets, route tables, S3 gateway endpoint, EIP | RDS instance, subnet group, parameter group, S3 bucket + CORS | Terraform variable review, output documentation |
| IAM & security | Least-privilege roles, IMDSv2, SG-referenced ingress | Presigned URL policy, bucket policy, upload validation | Security-header and CSRF verification |
| CI/CD | `ci.yml`, `deploy.yml`, OIDC role proposal | Release packaging (`deploy.py`), SSM rollout | Release checklist, smoke test on staging |
| Application | Bootstrap script, systemd unit, nginx | FastAPI routes, models, status state machine, S3/Lambda integration | UI templates, dashboard, attachment UX |
| Monitoring | Log groups, alarms, dashboard JSON | Lambda structured logging, health endpoint | Alert triage runbook, cost review |
| Testing | Terrform validate/fmt in CI | pytest suites for tickets + attachments | End-to-end browser walkthrough, demo script |
| Documentation | Architecture + security rationale | API/config/deployment sections | README editing, demo screenshots, viva rehearsal |

(Replace names with the team's real names before submission.)

---

## 11. Viva-ready explanations

**"How does an attachment get validated?"**
The browser asks the app for a presigned PUT, uploads 5 MB or less directly to S3,
then calls `/complete`. S3 raises `ObjectCreated`, which invokes the Lambda. The
Lambda reads the first 16 bytes for a magic-number check, enforces the size limit,
computes SHA-256 by streaming the object, and writes tags
`ticketdesk-status=clean|rejected`. The page polls `/api/attachments/{id}/status`,
which re-reads those tags, so what the UI shows is the Lambda's real verdict — and
the same run is visible in CloudWatch.

**"Why not put the upload through EC2?"**
Bytes would cross the instance twice and need extra disk, and a large file could
starve the single worker. Presigned URLs keep the instance CPU and bandwidth free and
let the bucket enforce encryption server-side.

**"How is the database protected?"**
Private subnets with no NAT, `publicly_accessible = false`, and a security group
whose only ingress rule is a reference to the application security group. Reaching it
requires code running on that instance. The password is generated by Terraform, stored
as an SSM SecureString, and injected at process start — never in git or user-data.

**"What stops an illegal status change?"**
`ALLOWED_TRANSITIONS` is a server-side map. `POST /tickets/{id}/status` validates
against it and raises `InvalidTransition` for anything else, returning a 303 with an
error flash; the test `test_illegal_transition_is_refused` proves `open → closed` is
refused even though the button is not rendered.

**"Why no NAT gateway?"**
The private subnets only hold RDS, which initiates no outbound traffic (egress rules
are empty). S3 traffic uses a free gateway endpoint. That single decision removes about
$32/month without weakening the threat model.

---

## 12. Known limitations / next steps

* Schema bootstrap uses SQLAlchemy `create_all` (idempotent). A production system
  should introduce Alembic migrations.
* Sessions are signed cookies; there is no server-side revocation list, so password
  changes do not invalidate existing sessions. Adding a `session_version` column
  would fix that.
* No TLS listener: the instance serves HTTP to the admin CIDR. For real use, attach an
  ACM certificate to an ALB (needs a domain) and set `session_https_only = true`.
* Login has no rate limiting/lockout. Add API Gateway/ALB WAF or a Redis counter before
  exposing to a wider audience.
* Single AZ for RDS (`multi_az = false`) to keep the coursework cost down.
* Failed logins are logged without the password, but there is no SIEM forwarding.

---

## 13. Cleanup

```cmd
cd terraform
C:\terraform\terraform.exe destroy
```

If Terraform refuses because of deletion protection:

```cmd
C:\terraform\terraform.exe apply -var="deletion_protection=false"
C:\terraform\terraform.exe destroy
```

`terraform destroy` is never run automatically — not by CI, not by `deploy.py`.

---

## 14. Windows note

On a machine with Application Control enabled, `sqlalchemy>=2.1` fails to import its
compiled `_collections_cy` extension (the DLL is blocked). `requirements.txt` pins
`sqlalchemy~=2.0.58`, which has a pure-Python fallback and is what this project was
developed and tested with.
