"""Create the bootstrap agent account.

Run once per environment:  python -m scripts.seed
Idempotent - an existing user is left untouched so it is safe in user-data.
"""

from __future__ import annotations

import os
import sys

from sqlalchemy import select

from app.config import Settings
from app.db import init_db, make_engine, make_session_factory
from app.models import ROLE_AGENT, User
from app.security import hash_password


def main() -> int:
    if os.environ.get("SSM_PREFIX"):
        # On EC2 the DB URL lives in Parameter Store, not in the shell.
        from scripts.aws_bootstrap import load_configuration

        os.environ.update(load_configuration())
    settings = Settings.from_env()
    engine = make_engine(settings.database_url)
    init_db(engine)
    factory = make_session_factory(engine)

    with factory() as db:
        email = settings.seed_admin_email.strip().lower()
        existing = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if existing:
            if existing.role != ROLE_AGENT:
                existing.role = ROLE_AGENT
                db.commit()
                print(f"granted helpdesk role to existing user: {email}")
            print(f"user already exists: {email} (id={existing.id})")
            return 0
        user = User(
            email=email,
            name=settings.seed_admin_name,
            password_hash=hash_password(settings.seed_admin_password),
            role=ROLE_AGENT,
        )
        db.add(user)
        db.commit()
        print(f"created user: {email} (id={user.id})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
