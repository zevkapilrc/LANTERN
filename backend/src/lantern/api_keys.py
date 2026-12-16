import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lantern.db import get_session
from lantern.errors import ServiceError
from lantern.models import Project, ProjectAPIKey

BEARER = HTTPBearer(auto_error=False, scheme_name="ProjectAPIKey")
KEY_PREFIX_LENGTH = 16
CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)]
SessionDep = Annotated[Session, Depends(get_session)]


def hash_api_key(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_project_api_key(
    session: Session,
    project_id: UUID,
    name: str,
    *,
    expires_in_days: int | None = None,
) -> tuple[ProjectAPIKey, str]:
    if session.get(Project, project_id) is None:
        raise ValueError(f"Project does not exist: {project_id}")
    if not name.strip():
        raise ValueError("API key name cannot be empty.")
    if expires_in_days is not None and expires_in_days < 1:
        raise ValueError("Expiration must be at least one day.")

    token = f"lntr_{secrets.token_urlsafe(32)}"
    key = ProjectAPIKey(
        project_id=project_id,
        name=name.strip(),
        key_prefix=token[:KEY_PREFIX_LENGTH],
        key_hash=hash_api_key(token),
        expires_at=(
            datetime.now(UTC) + timedelta(days=expires_in_days)
            if expires_in_days is not None
            else None
        ),
    )
    session.add(key)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("API key could not be stored.") from exc
    return key, token


def revoke_project_api_key(session: Session, key_id: UUID) -> bool:
    key = session.get(ProjectAPIKey, key_id)
    if key is None:
        return False
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        session.commit()
    return True


def require_project_api_key(
    credentials: CredentialsDep,
    session: SessionDep,
) -> ProjectAPIKey:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise ServiceError(
            401,
            "api_key_required",
            "A valid project API key is required.",
        )

    token = credentials.credentials
    if not token.startswith("lntr_") or len(token) < KEY_PREFIX_LENGTH:
        raise ServiceError(401, "invalid_api_key", "The project API key is invalid.")

    key = session.scalar(
        select(ProjectAPIKey).where(
            ProjectAPIKey.key_prefix == token[:KEY_PREFIX_LENGTH],
        )
    )
    if key is None or not hmac.compare_digest(key.key_hash, hash_api_key(token)):
        raise ServiceError(401, "invalid_api_key", "The project API key is invalid.")
    if key.revoked_at is not None:
        raise ServiceError(401, "invalid_api_key", "The project API key is invalid.")
    if key.expires_at is not None and key.expires_at <= datetime.now(UTC):
        raise ServiceError(401, "expired_api_key", "The project API key has expired.")
    return key
