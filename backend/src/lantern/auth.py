import base64
import hashlib
import hmac
import html
import re
import secrets
import threading
import time
from collections import OrderedDict, deque
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response, Security
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from lantern.config import get_settings
from lantern.db import get_session
from lantern.errors import ServiceError
from lantern.models import Conversation, OAuthAuthorizationRequest, Project, User, UserToken
from lantern.schemas import AuthTokenRead, AuthTokenRequest, AuthUserRead, ProjectRead

CLIENT_ID = "lantern-browser-extension"
BEARER = HTTPBearer(auto_error=False, scheme_name="LANTERNUserAccessToken")
SessionDep = Annotated[Session, Depends(get_session)]
CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Security(BEARER)]

_CODE_VERIFIER = re.compile(r"^[A-Za-z0-9._~-]{43,128}$")
_CODE_CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
_STATE = re.compile(r"^[A-Za-z0-9._~-]{16,128}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}$")


class OAuthLoginForm(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    csrf_token: str = Field(min_length=32, max_length=128)
    email: str = Field(min_length=4, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class AuthRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._attempts: OrderedDict[str, deque[float]] = OrderedDict()

    def check(self, key: str) -> None:
        settings = get_settings()
        now = time.monotonic()
        cutoff = now - settings.auth_rate_limit_window_seconds
        with self._lock:
            attempts = self._attempts.setdefault(key, deque())
            while attempts and attempts[0] <= cutoff:
                attempts.popleft()
            if len(attempts) >= settings.auth_rate_limit_attempts:
                raise ServiceError(
                    429,
                    "authentication_rate_limited",
                    "Too many authentication attempts. Try again later.",
                )
            attempts.append(now)
            self._attempts.move_to_end(key)
            while len(self._attempts) > 10_000:
                self._attempts.popitem(last=False)

    def reset(self) -> None:
        with self._lock:
            self._attempts.clear()


_rate_limiter = AuthRateLimiter()


def _b64url(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_password(password: str) -> str:
    encoded = password.encode("utf-8")
    if len(encoded) < 12:
        raise ValueError("Password must contain at least 12 UTF-8 bytes.")
    if len(encoded) > 1024:
        raise ValueError("Password cannot exceed 1024 UTF-8 bytes.")
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(encoded, salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${_b64url(salt)}${_b64url(digest)}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    if stored_hash is None or len(password.encode("utf-8")) > 1024:
        return False
    try:
        algorithm, n_text, r_text, p_text, salt_text, digest_text = stored_hash.split("$")
        if (algorithm, n_text, r_text, p_text) != ("scrypt", "16384", "8", "1"):
            return False
        salt = base64.urlsafe_b64decode(salt_text + "=" * (-len(salt_text) % 4))
        expected = base64.urlsafe_b64decode(digest_text + "=" * (-len(digest_text) % 4))
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=int(n_text),
            r=int(r_text),
            p=int(p_text),
            dklen=len(expected),
        )
    except (ValueError, TypeError, UnicodeEncodeError):
        return False
    return hmac.compare_digest(actual, expected)


def create_local_user(
    session: Session,
    email: str,
    display_name: str,
    password: str,
) -> User:
    normalized_email = email.strip().casefold()
    normalized_name = display_name.strip()
    if not _EMAIL.fullmatch(normalized_email):
        raise ValueError("A valid email address is required.")
    if not normalized_name or len(normalized_name) > 120:
        raise ValueError("Display name must contain 1 to 120 characters.")
    user = User(
        email=normalized_email,
        display_name=normalized_name,
        password_hash=hash_password(password),
    )
    session.add(user)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise ValueError("A user with that email already exists.") from exc
    return user


def associate_project_owner(session: Session, project_id: UUID, email: str) -> Project:
    user = session.scalar(select(User).where(User.email == email.strip().casefold()))
    project = session.get(Project, project_id)
    if user is None:
        raise ValueError("User not found.")
    if project is None:
        raise ValueError("Project not found.")
    if project.owner_id not in (None, user.id):
        raise ValueError("Project already belongs to another user.")
    project.owner_id = user.id
    session.execute(
        update(Conversation)
        .where(
            Conversation.project_id == project.id,
            Conversation.owner_user_id.is_(None),
        )
        .values(owner_user_id=user.id)
    )
    session.commit()
    return project


def require_owned_project(session: Session, user_id: UUID, project_id: UUID) -> Project:
    project = session.scalar(
        select(Project).where(Project.id == project_id, Project.owner_id == user_id)
    )
    if project is None:
        raise ServiceError(404, "project_not_found", "Project not found.")
    return project


def _request_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


def _redirect_is_allowed(redirect_uri: str) -> bool:
    try:
        parsed = urlsplit(redirect_uri)
    except ValueError:
        return False
    return (
        redirect_uri in get_settings().oauth_redirect_uris
        and parsed.scheme == "https"
        and parsed.hostname is not None
        and re.fullmatch(r"[a-p]{32}\.chromiumapp\.org", parsed.hostname) is not None
        and parsed.path == "/"
        and not parsed.query
        and not parsed.fragment
    )


def _invalid_oauth_request() -> ServiceError:
    return ServiceError(400, "invalid_oauth_request", "The authorization request is invalid.")


def _issue_token(session: Session, user_id: UUID, family_id: UUID, token_type: str) -> str:
    raw_token = f"lnt_{token_type}_{secrets.token_urlsafe(32)}"
    ttl = (
        get_settings().auth_access_token_ttl_seconds
        if token_type == "access"
        else get_settings().auth_refresh_token_ttl_seconds
    )
    session.add(
        UserToken(
            user_id=user_id,
            family_id=family_id,
            token_hash=_sha256(raw_token),
            token_type=token_type,
            expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
        )
    )
    return raw_token


def _token_response(
    session: Session,
    user: User,
    family_id: UUID | None = None,
) -> AuthTokenRead:
    family = family_id or uuid4()
    access_token = _issue_token(session, user.id, family, "access")
    refresh_token = _issue_token(session, user.id, family, "refresh")
    session.commit()
    return AuthTokenRead(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=get_settings().auth_access_token_ttl_seconds,
        user=AuthUserRead(id=user.id, email=user.email, display_name=user.display_name),
    )


def require_current_user(
    credentials: CredentialsDep,
    session: SessionDep,
) -> User:
    if credentials is None or credentials.scheme.casefold() != "bearer":
        raise ServiceError(401, "user_auth_required", "A valid user access token is required.")
    token = credentials.credentials
    if not token.startswith("lnt_access_"):
        raise ServiceError(401, "invalid_user_token", "The user access token is invalid.")
    stored = session.scalar(
        select(UserToken).where(
            UserToken.token_hash == _sha256(token),
            UserToken.token_type == "access",
        )
    )
    now = datetime.now(UTC)
    if stored is None or stored.revoked_at is not None or stored.expires_at <= now:
        raise ServiceError(401, "invalid_user_token", "The user access token is invalid.")
    user = session.get(User, stored.user_id)
    if user is None:
        raise ServiceError(401, "invalid_user_token", "The user access token is invalid.")
    return user


CurrentUserDep = Annotated[User, Depends(require_current_user)]

auth_router = APIRouter(prefix="/auth", tags=["authentication"])


@auth_router.get("/authorize", response_class=HTMLResponse)
def authorize(
    request: Request,
    session: SessionDep,
    client_id: str = Query(min_length=1, max_length=80),
    redirect_uri: str = Query(min_length=1, max_length=512),
    response_type: Literal["code"] = Query(...),
    code_challenge: str = Query(min_length=43, max_length=43),
    code_challenge_method: Literal["S256"] = Query(...),
    state: str = Query(min_length=16, max_length=128),
) -> HTMLResponse:
    del response_type, code_challenge_method
    _rate_limiter.check(f"authorize:{_request_ip(request)}")
    if (
        client_id != CLIENT_ID
        or not _redirect_is_allowed(redirect_uri)
        or not _CODE_CHALLENGE.fullmatch(code_challenge)
        or not _STATE.fullmatch(state)
    ):
        raise _invalid_oauth_request()
    csrf_token = secrets.token_urlsafe(32)
    oauth_request = OAuthAuthorizationRequest(
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        state=state,
        csrf_token_hash=_sha256(csrf_token),
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    session.add(oauth_request)
    session.commit()
    form_action = f"{get_settings().api_prefix}/auth/authorize/complete"
    body = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="color-scheme" content="light dark"><title>Sign in to LANTERN</title>
<meta http-equiv="Content-Security-Policy"
content="default-src 'none'; form-action 'self'; style-src 'unsafe-inline';">
<style>
body{{font:16px system-ui;max-width:28rem;margin:4rem auto;padding:1rem}}
label,input,button{{display:block;width:100%;margin:.7rem 0}}
input,button{{box-sizing:border-box;padding:.7rem}}
button{{cursor:pointer}}
</style>
</head><body><main><h1>Sign in to LANTERN</h1>
<form method="post" action="{html.escape(form_action, quote=True)}">
<input type="hidden" name="request_id" value="{oauth_request.id}">
<input type="hidden" name="csrf_token" value="{html.escape(csrf_token, quote=True)}">
<label for="email">Email</label>
<input id="email" name="email" type="email" autocomplete="username" required maxlength="320">
<label for="password">Password</label>
<input id="password" name="password" type="password" autocomplete="current-password"
required maxlength="1024">
<button type="submit">Continue to LANTERN</button></form></main></body></html>"""
    return HTMLResponse(
        body,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
        },
    )


@auth_router.post("/authorize/complete")
async def complete_authorization(request: Request, session: SessionDep) -> RedirectResponse:
    content_length = request.headers.get("content-length")
    if content_length and (not content_length.isdigit() or int(content_length) > 4096):
        raise ServiceError(413, "login_form_too_large", "The sign-in form is too large.")
    body = await request.body()
    if len(body) > 4096:
        raise ServiceError(413, "login_form_too_large", "The sign-in form is too large.")
    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, strict_parsing=True)
        if any(len(values) != 1 for values in parsed.values()):
            raise ValueError("duplicate form field")
        form = OAuthLoginForm.model_validate({key: values[0] for key, values in parsed.items()})
    except (UnicodeDecodeError, ValueError):
        raise ServiceError(400, "invalid_login_form", "The sign-in form is invalid.") from None

    _rate_limiter.check(f"login:{_request_ip(request)}")
    oauth_request = session.get(OAuthAuthorizationRequest, form.request_id)
    now = datetime.now(UTC)
    if (
        oauth_request is None
        or oauth_request.expires_at <= now
        or oauth_request.authorized_at is not None
        or not hmac.compare_digest(oauth_request.csrf_token_hash, _sha256(form.csrf_token))
    ):
        raise _invalid_oauth_request()
    user = session.scalar(select(User).where(User.email == form.email.strip().casefold()))
    if user is None or not verify_password(form.password, user.password_hash):
        raise ServiceError(401, "invalid_credentials", "Email or password is incorrect.")

    code = secrets.token_urlsafe(32)
    oauth_request.code_hash = _sha256(code)
    oauth_request.user_id = user.id
    oauth_request.authorized_at = now
    session.commit()
    query = urlencode({"code": code, "state": oauth_request.state})
    separator = "&" if "?" in oauth_request.redirect_uri else "?"
    return RedirectResponse(
        f"{oauth_request.redirect_uri}{separator}{query}",
        status_code=303,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@auth_router.post("/token", response_model=AuthTokenRead)
def exchange_token(
    payload: AuthTokenRequest,
    request: Request,
    session: SessionDep,
    response: Response,
) -> AuthTokenRead:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    _rate_limiter.check(f"token:{_request_ip(request)}")
    if payload.client_id != CLIENT_ID:
        raise _invalid_oauth_request()
    now = datetime.now(UTC)

    if payload.grant_type == "authorization_code":
        if (
            payload.code is None
            or payload.redirect_uri is None
            or payload.code_verifier is None
            or not _CODE_VERIFIER.fullmatch(payload.code_verifier)
            or not _redirect_is_allowed(payload.redirect_uri)
        ):
            raise _invalid_oauth_request()
        oauth_request = session.scalar(
            select(OAuthAuthorizationRequest).where(
                OAuthAuthorizationRequest.code_hash == _sha256(payload.code)
            )
        )
        if (
            oauth_request is None
            or oauth_request.client_id != payload.client_id
            or oauth_request.redirect_uri != payload.redirect_uri
            or oauth_request.authorized_at is None
            or oauth_request.consumed_at is not None
            or oauth_request.expires_at <= now
            or oauth_request.user_id is None
        ):
            raise _invalid_oauth_request()
        challenge = _b64url(hashlib.sha256(payload.code_verifier.encode("ascii")).digest())
        if not hmac.compare_digest(challenge, oauth_request.code_challenge):
            raise _invalid_oauth_request()
        consumed = session.execute(
            update(OAuthAuthorizationRequest)
            .where(
                OAuthAuthorizationRequest.id == oauth_request.id,
                OAuthAuthorizationRequest.consumed_at.is_(None),
                OAuthAuthorizationRequest.expires_at > now,
            )
            .values(consumed_at=now)
        )
        if consumed.rowcount != 1:
            session.rollback()
            raise _invalid_oauth_request()
        user = session.get(User, oauth_request.user_id)
        if user is None:
            raise _invalid_oauth_request()
        return _token_response(session, user)

    if payload.refresh_token is None or not payload.refresh_token.startswith("lnt_refresh_"):
        raise ServiceError(401, "invalid_refresh_token", "The refresh token is invalid.")
    stored = session.scalar(
        select(UserToken).where(
            UserToken.token_hash == _sha256(payload.refresh_token),
            UserToken.token_type == "refresh",
        )
    )
    if stored is None:
        raise ServiceError(401, "invalid_refresh_token", "The refresh token is invalid.")
    if stored.revoked_at is not None:
        session.execute(
            update(UserToken)
            .where(UserToken.family_id == stored.family_id, UserToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session.commit()
        raise ServiceError(401, "invalid_refresh_token", "The refresh token is invalid.")
    if stored.expires_at <= now:
        raise ServiceError(401, "expired_refresh_token", "The refresh token has expired.")
    user = session.get(User, stored.user_id)
    if user is None:
        raise ServiceError(401, "invalid_refresh_token", "The refresh token is invalid.")
    rotated = session.execute(
        update(UserToken)
        .where(
            UserToken.id == stored.id,
            UserToken.revoked_at.is_(None),
            UserToken.expires_at > now,
        )
        .values(revoked_at=now)
    )
    if rotated.rowcount != 1:
        session.execute(
            update(UserToken)
            .where(UserToken.family_id == stored.family_id, UserToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session.commit()
        raise ServiceError(401, "invalid_refresh_token", "The refresh token is invalid.")
    return _token_response(session, user, stored.family_id)


@auth_router.get("/me", response_model=AuthUserRead)
def who_am_i(user: CurrentUserDep) -> AuthUserRead:
    return AuthUserRead(id=user.id, email=user.email, display_name=user.display_name)


@auth_router.get("/me/projects", response_model=list[ProjectRead])
def my_projects(user: CurrentUserDep, session: SessionDep) -> list[ProjectRead]:
    projects = list(
        session.scalars(
            select(Project).where(Project.owner_id == user.id).order_by(Project.name, Project.id)
        )
    )
    return [ProjectRead.model_validate(project) for project in projects]


@auth_router.post("/logout", status_code=204)
def logout(
    credentials: CredentialsDep,
    session: SessionDep,
    user: CurrentUserDep,
) -> None:
    if credentials is None:
        return
    token = session.scalar(
        select(UserToken).where(
            UserToken.token_hash == _sha256(credentials.credentials),
            UserToken.user_id == user.id,
            UserToken.token_type == "access",
            UserToken.revoked_at.is_(None),
        )
    )
    if token is not None:
        now = datetime.now(UTC)
        session.execute(
            update(UserToken)
            .where(UserToken.family_id == token.family_id, UserToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        session.commit()
