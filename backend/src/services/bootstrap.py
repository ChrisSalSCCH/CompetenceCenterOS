"""First-run setup for real installations.

When the database has no organization yet and `BOOTSTRAP_ADMIN_EMAIL` plus a password are configured, the
application creates an empty organization with one administrator and a root circle instead of the
demonstration data. It runs at startup after the migrations, writes only while no organization exists, and
never overwrites the password of an account that already exists.

Environment variables (names only, values come from the deployment):
  BOOTSTRAP_ADMIN_EMAIL          required to enable the setup
  BOOTSTRAP_ADMIN_PASSWORD       or BOOTSTRAP_ADMIN_PASSWORD_FILE (path of a mounted secret)
  BOOTSTRAP_ADMIN_NAME           display name, default "Administrator"
  BOOTSTRAP_ORG_NAME             default "My organization"
  BOOTSTRAP_GOVERNANCE_MODE      direct | approval | consent | holacracy, default "consent"
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from database import async_session
from services.auth import hash_password
from services.ctx import GOVERNANCE_MODES, Ctx
from services.dbx import q1, x
from services.governance import circle_snapshot, record_change

logger = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
ADVISORY_LOCK_KEY = 727_001


class BootstrapConfigError(RuntimeError):
    """The first-run configuration is incomplete or invalid. Startup must stop instead of guessing."""


@dataclass(frozen=True)
class BootstrapConfig:
    email: str
    password: str
    admin_name: str
    org_name: str
    governance_mode: str


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return (slug or "organization")[:60].strip("-") or "organization"


def _read_password(env: Mapping[str, str]) -> str:
    path = (env.get("BOOTSTRAP_ADMIN_PASSWORD_FILE") or "").strip()
    if path:
        try:
            return Path(path).read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise BootstrapConfigError(f"BOOTSTRAP_ADMIN_PASSWORD_FILE cannot be read: {exc.strerror}") from exc
    return env.get("BOOTSTRAP_ADMIN_PASSWORD") or ""


def read_config(env: Mapping[str, str] | None = None) -> BootstrapConfig | None:
    """Return the validated setup, or None when no bootstrap variable is set at all.

    A partial or invalid configuration raises BootstrapConfigError: silently falling back to demonstration
    data on a production system would be worse than refusing to start.
    """
    env = os.environ if env is None else env
    email = (env.get("BOOTSTRAP_ADMIN_EMAIL") or "").strip().lower()
    password = _read_password(env)
    if not email and not password:
        return None
    if not email:
        raise BootstrapConfigError("BOOTSTRAP_ADMIN_EMAIL is required when a bootstrap password is set.")
    if not EMAIL_PATTERN.match(email) or len(email) > 254:
        raise BootstrapConfigError("BOOTSTRAP_ADMIN_EMAIL is not a valid email address.")
    if not password:
        raise BootstrapConfigError("BOOTSTRAP_ADMIN_PASSWORD (or BOOTSTRAP_ADMIN_PASSWORD_FILE) is required.")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise BootstrapConfigError(f"The bootstrap password needs at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise BootstrapConfigError(f"The bootstrap password may have at most {MAX_PASSWORD_LENGTH} characters.")
    mode = (env.get("BOOTSTRAP_GOVERNANCE_MODE") or "consent").strip().lower()
    if mode not in GOVERNANCE_MODES:
        raise BootstrapConfigError(f"BOOTSTRAP_GOVERNANCE_MODE must be one of: {', '.join(GOVERNANCE_MODES)}.")
    org_name = (env.get("BOOTSTRAP_ORG_NAME") or "My organization").strip()
    admin_name = (env.get("BOOTSTRAP_ADMIN_NAME") or "Administrator").strip()
    if not 1 <= len(org_name) <= 120:
        raise BootstrapConfigError("BOOTSTRAP_ORG_NAME must have 1 to 120 characters.")
    if not 1 <= len(admin_name) <= 120:
        raise BootstrapConfigError("BOOTSTRAP_ADMIN_NAME must have 1 to 120 characters.")
    return BootstrapConfig(email=email, password=password, admin_name=admin_name, org_name=org_name, governance_mode=mode)


async def _create(db, cfg: BootstrapConfig) -> UUID:
    existing = await q1(db, "SELECT id FROM users WHERE lower(email) = :e", e=cfg.email)
    if existing:
        user_id: UUID = existing["id"]
        logger.info("Bootstrap administrator account already exists; its password is left unchanged")
    else:
        row = await q1(
            db,
            "INSERT INTO users (email, password_hash, display_name) VALUES (:e, :p, :n) RETURNING id",
            e=cfg.email, p=hash_password(cfg.password), n=cfg.admin_name,
        )
        user_id = row["id"]  # type: ignore[index]
    org = await q1(
        db,
        """INSERT INTO organizations (name, slug, default_governance_mode, is_demo, created_by)
           VALUES (:n, :s, :m, FALSE, :u) RETURNING id""",
        n=cfg.org_name, s=slugify(cfg.org_name), m=cfg.governance_mode, u=user_id,
    )
    org_id: UUID = org["id"]  # type: ignore[index]
    await x(
        db,
        """INSERT INTO memberships (organization_id, user_id, access_level, job_title, created_by)
           VALUES (:o, :u, 'org_admin', 'Administrator', :u)""",
        o=org_id, u=user_id,
    )
    circle = await q1(
        db,
        """INSERT INTO circles (organization_id, name, purpose, description, position, created_by, updated_by)
           VALUES (:o, :n, '', '', 0, :u, :u) RETURNING id""",
        o=org_id, n=cfg.org_name[:120], u=user_id,
    )
    circle_id: UUID = circle["id"]  # type: ignore[index]
    ctx = Ctx(user_id=user_id, org_id=org_id, level="org_admin", name=cfg.admin_name, email=cfg.email)
    await record_change(
        db, ctx, proposal_id=None, circle_id=circle_id, entity_type="circle", entity_id=circle_id, op="create",
        before=None, after=await circle_snapshot(db, org_id, circle_id), source="seed",
        summary=f"Created circle “{cfg.org_name}”",
    )
    return org_id


async def bootstrap_if_empty() -> bool:
    """Create the first organization from the environment.

    Returns True when a bootstrap configuration is present (the demonstration data must then not be created,
    whether or not anything had to be written), False when none is configured.
    """
    cfg = read_config()
    if cfg is None:
        return False
    async with async_session() as db:
        # Serialises concurrent starts of several instances; released with the transaction.
        await q1(db, "SELECT pg_advisory_xact_lock(:k)", k=ADVISORY_LOCK_KEY)
        row = await q1(db, "SELECT COUNT(*) AS n FROM organizations")
        if row and row["n"] == 0:
            await _create(db, cfg)
            await db.commit()
            logger.info("Initial organization and administrator created from the bootstrap configuration")
        else:
            await db.rollback()
            logger.info("Bootstrap configuration ignored: an organization already exists")
    return True
