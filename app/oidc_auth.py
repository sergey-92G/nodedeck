"""Optional Access Portal login; local accounts remain the authority."""
from __future__ import annotations

import hashlib
import logging
import secrets
import time
from urllib.parse import urlsplit

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column
from starlette.middleware.sessions import SessionMiddleware

from app.auth import (AUTH_COOKIE_NAME, create_access_token, login_client_key,
                      login_lockout_seconds, register_failed_login, reset_login_attempts,
                      set_auth_cookie, verify_password)
from app.config import settings
from app.database import Base, get_db
from app.models import User
from app.vault import decrypt_secret, encrypt_secret

try:
    from access_portal_sso_fastapi import OidcClient, OidcConfig, OidcError
except ModuleNotFoundError as exc:
    if exc.name != "access_portal_sso_fastapi":
        raise
    OidcClient = OidcConfig = None

    class OidcError(Exception):
        pass


PREFIX = "/api/auth/oidc"
COOKIE = "netdash_oidc"
router = APIRouter(prefix=PREFIX, tags=["login"])


class PortalConfig(Base):
    __tablename__ = "access_portal_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    issuer: Mapped[str] = mapped_column(String(2048), default="")
    client_id: Mapped[str] = mapped_column(String(255), default="")
    secret: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[str] = mapped_column(String(64), default=lambda: secrets.token_hex(16))


class PortalBinding(Base):
    __tablename__ = "access_portal_bindings"
    __table_args__ = (UniqueConstraint("issuer", "subject"),)
    user_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_stamp: Mapped[str] = mapped_column(String(64))
    issuer: Mapped[str] = mapped_column(String(2048))
    subject: Mapped[str] = mapped_column(String(255))


class PortalFlow(Base):
    __tablename__ = "access_portal_flows"
    nonce: Mapped[str] = mapped_column(String(64), primary_key=True)
    revision: Mapped[str] = mapped_column(String(64))
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    expires: Mapped[int] = mapped_column(Integer)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    session_hash: Mapped[str] = mapped_column(String(64), default="")
    password_hash: Mapped[str] = mapped_column(String(255), default="")


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(max_length=1024)


class Configuration(Confirmation):
    enabled: bool
    issuer: str = Field(max_length=2048)
    client_id: str = Field(max_length=255)
    client_secret: SecretStr | None = Field(default=None, max_length=8192)
    revision: str = Field(max_length=64)
    reset_bindings: bool = False


def https_origin(value: str, *, origin_only=False) -> str:
    parsed = urlsplit(value)
    if (not value or any(c.isspace() or ord(c) < 32 for c in value) or "\\" in value
            or "?" in value or "#" in value or parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or (origin_only and parsed.path not in ("", "/"))):
        raise ValueError("Требуется доверенный HTTPS-адрес")
    port = parsed.port
    host = parsed.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    return f"https://{host}" + (f":{port}" if port and port != 443 else "")


def trusted_callback() -> str:
    return https_origin(settings.public_origin, origin_only=True) + PREFIX + "/callback"


def validate_issuer(issuer: str) -> None:
    if https_origin(issuer) != https_origin(settings.access_portal_origin, origin_only=True):
        raise ValueError("Адрес поставщика входа не принадлежит разрешённому Access Portal")


def sdk_config(config: PortalConfig) -> OidcConfig:
    if OidcConfig is None:
        raise ValueError("SDK Access Portal не установлен")
    validate_issuer(config.issuer)
    return OidcConfig(config.issuer, config.client_id, decrypt_secret(config.secret),
                      trusted_callback(), revision=config.revision)


def guard_post(request: Request) -> None:
    try:
        expected = https_origin(settings.public_origin, origin_only=True)
        actual = https_origin(request.headers.get("origin", ""), origin_only=True)
        if expected != actual or request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise ValueError()
    except ValueError:
        raise HTTPException(403, "Запрос должен исходить из доверенного интерфейса NodeDeck") from None


async def cookie_user(request: Request, db: AsyncSession) -> User:
    try:
        claims = jwt.decode(request.cookies.get(AUTH_COOKIE_NAME, ""), settings.secret_key,
                            algorithms=[settings.algorithm])
        user = await db.scalar(select(User).where(User.username == claims.get("sub")))
        if user is not None:
            return user
    except jwt.PyJWTError:
        pass
    raise HTTPException(401, "Войдите в локальную учётную запись NodeDeck")


async def confirm(request: Request, body: Confirmation, db: AsyncSession) -> User:
    guard_post(request)
    user = await cookie_user(request, db)
    key = login_client_key(request, user.username)
    if login_lockout_seconds(key):
        raise HTTPException(429, "Слишком много попыток. Повторите позже")
    if not verify_password(body.password.get_secret_value(), user.password_hash):
        register_failed_login(key)
        raise HTTPException(403, "Неверный локальный пароль")
    reset_login_attempts(key)
    return user


async def configuration(db: AsyncSession) -> PortalConfig:
    row = await db.get(PortalConfig, 1)
    if row is None:
        # Read-only requests never insert configuration.
        return PortalConfig(id=1, enabled=False, issuer="", client_id="", secret="", revision="initial")
    return row


@router.get("/status")
async def public_status(db: AsyncSession = Depends(get_db)):
    row = await configuration(db)
    try:
        visible = bool(row.enabled and sdk_config(row))
    except ValueError:
        visible = False
    return {"visible": visible}


@router.get("/settings")
async def get_settings(request: Request, db: AsyncSession = Depends(get_db)):
    user = await cookie_user(request, db)
    row = await configuration(db)
    try:
        callback = trusted_callback()
        https_origin(settings.access_portal_origin, origin_only=True)
        ready = OidcConfig is not None
    except ValueError:
        callback, ready = "", False
    binding = await db.get(PortalBinding, user.id)
    return {"enabled": row.enabled, "issuer": row.issuer, "client_id": row.client_id,
            "has_secret": bool(row.secret), "revision": row.revision,
            "bound": binding is not None,
            "binding_valid": binding is not None and binding.user_stamp == user_stamp(user),
            "callback": callback, "trusted_origins_configured": ready}


@router.put("/settings")
async def save_settings(body: Configuration, request: Request, db: AsyncSession = Depends(get_db)):
    await confirm(request, body, db)
    row = await configuration(db)
    if row.revision != body.revision:
        raise HTTPException(409, "Настройки изменились. Обновите страницу")
    changed_identity = row.issuer != body.issuer or row.client_id != body.client_id
    if changed_identity and await db.scalar(select(PortalBinding.user_id).limit(1)) is not None and not body.reset_bindings:
        raise HTTPException(409, "Подтвердите сброс привязок при смене адреса поставщика входа или идентификатора клиента")
    try:
        if body.issuer:
            validate_issuer(body.issuer)
        secret = body.client_secret.get_secret_value() if body.client_secret else ""
        encrypted = encrypt_secret(secret) if secret else ("" if changed_identity else row.secret)
        candidate = PortalConfig(issuer=body.issuer, client_id=body.client_id, secret=encrypted,
                                 revision=secrets.token_hex(16), enabled=body.enabled)
        if body.enabled:
            if not body.client_id.strip() or not encrypted:
                raise ValueError("Укажите идентификатор и секрет клиента")
            sdk_config(candidate)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
    values = {k: getattr(candidate, k) for k in ("enabled", "issuer", "client_id", "secret", "revision")}
    if row.revision == "initial":
        db.add(PortalConfig(id=1, **values))
    else:
        result = await db.execute(update(PortalConfig).where(PortalConfig.id == 1,
                                  PortalConfig.revision == body.revision).values(**values))
        if not result.rowcount:
            raise HTTPException(409, "Настройки изменились. Обновите страницу")
    if changed_identity:
        await db.execute(delete(PortalBinding))
    await db.execute(delete(PortalFlow))
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Настройки изменились. Обновите страницу") from None
    return await get_settings(request, db)


def user_stamp(user: User) -> str:
    # Prevent a deleted account ID being reused to inherit an old binding.
    return hashlib.sha256(f"{user.username}:{user.created_at}:{user.password_hash}".encode()).hexdigest()


def session_digest(request: Request) -> str:
    return hashlib.sha256(request.cookies.get(AUTH_COOKIE_NAME, "").encode()).hexdigest()


async def begin(request: Request, db: AsyncSession, user: User | None):
    row = await configuration(db)
    if not row.enabled:
        raise HTTPException(409, "Вход через Access Portal выключен")
    nonce = secrets.token_hex(32)
    flow = PortalFlow(nonce=nonce, revision=row.revision, expires=int(time.time()) + 300,
                      user_id=user.id if user else None,
                      session_hash=session_digest(request) if user else "",
                      password_hash=user.password_hash if user else "")
    try:
        config = sdk_config(row)
        await db.rollback()
        response = await OidcClient(config).begin(request, context=nonce)
    except (OidcError, ValueError):
        request.session.clear()
        raise HTTPException(503, "Access Portal недоступен. Используйте локальный вход") from None
    await db.execute(delete(PortalFlow).where(PortalFlow.expires < int(time.time())))
    previous = request.session.get("netdash_flow")
    if previous:
        await db.execute(delete(PortalFlow).where(PortalFlow.nonce == previous))
    db.add(flow)
    await db.commit()
    request.session["netdash_flow"] = nonce
    return {"authorization_url": response.headers["location"]}


@router.post("/login")
async def login(request: Request, db: AsyncSession = Depends(get_db)):
    guard_post(request)
    key = login_client_key(request, "__access_portal_start__")
    if login_lockout_seconds(key):
        raise HTTPException(429, "Слишком много переходов. Используйте локальный вход или повторите позже")
    register_failed_login(key)
    return await begin(request, db, None)


@router.post("/link")
async def link(body: Confirmation, request: Request, db: AsyncSession = Depends(get_db)):
    user = await confirm(request, body, db)
    if await db.get(PortalBinding, user.id):
        raise HTTPException(409, "Сначала отвяжите текущую учётную запись Access Portal")
    return await begin(request, db, user)


@router.post("/unlink")
async def unlink(body: Confirmation, request: Request, db: AsyncSession = Depends(get_db)):
    user = await confirm(request, body, db)
    # Serialize against callback/config changes before touching bindings.
    await db.execute(update(PortalConfig).where(PortalConfig.id == 1).values(revision=secrets.token_hex(16)))
    await db.execute(delete(PortalBinding).where(PortalBinding.user_id == user.id))
    await db.execute(delete(PortalFlow))
    await db.commit()
    request.session.clear()
    return {"bound": False}


@router.get("/callback")
async def callback(request: Request, db: AsyncSession = Depends(get_db)):
    response = RedirectResponse("/?access_portal=error", status_code=303,
                                headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    flow = None
    nonce = request.session.get("netdash_flow", "")
    try:
        # Atomic claim rejects replay, while the row remains cancellable during exchange.
        flow = (await db.execute(update(PortalFlow).where(PortalFlow.nonce == nonce,
                                 PortalFlow.consumed.is_(False)).values(consumed=True)
                                 .returning(PortalFlow))).scalar_one_or_none()
        await db.commit()
        row = await configuration(db)
        if not flow or flow.expires < time.time() or not row.enabled or flow.revision != row.revision:
            return response
        if flow.user_id is not None:
            user = await cookie_user(request, db)
            if user.id != flow.user_id or session_digest(request) != flow.session_hash or user.password_hash != flow.password_hash:
                return response
        flow_user_id, flow_password = flow.user_id, flow.password_hash
        config = sdk_config(row)
        await db.rollback()  # No database transaction held while contacting the provider.
        identity = await OidcClient(config).complete(request)
        if identity.context != nonce or identity.issuer != config.issuer:
            return response
        # Write lock + revision condition close disable/unlink races during token exchange.
        result = await db.execute(update(PortalConfig).where(PortalConfig.id == 1,
                                  PortalConfig.enabled.is_(True), PortalConfig.revision == config.revision)
                                  .values(revision=config.revision))
        if not result.rowcount:
            return response
        if await db.get(PortalFlow, nonce, populate_existing=True) is None:
            return response
        await db.execute(delete(PortalFlow).where(PortalFlow.nonce == nonce))
        if flow_user_id is not None:
            user = await cookie_user(request, db)
            await db.refresh(user)
            if user.id != flow_user_id or user.password_hash != flow_password:
                return response
            db.add(PortalBinding(user_id=user.id, user_stamp=user_stamp(user), issuer=identity.issuer, subject=identity.subject))
            await db.commit()
            response.headers["location"] = "/?access_portal=linked"
        else:
            binding = await db.scalar(select(PortalBinding).where(PortalBinding.issuer == identity.issuer,
                                                                 PortalBinding.subject == identity.subject))
            user = await db.get(User, binding.user_id) if binding else None
            if user is None or binding.user_stamp != user_stamp(user):
                return response
            token = create_access_token(user.username)
            await db.commit()
            set_auth_cookie(response, request, token, username=user.username)
            response.headers["location"] = "/"
    except (OidcError, ValueError, HTTPException, IntegrityError):
        await db.rollback()
    finally:
        request.session.clear()
        await db.rollback()
        if flow is not None:
            await db.execute(delete(PortalFlow).where(PortalFlow.nonce == nonce))
            await db.commit()
    return response


async def cancel_user_flows(request: Request, db: AsyncSession):
    try:
        user = await cookie_user(request, db)
    except HTTPException:
        return
    await db.execute(delete(PortalFlow).where(PortalFlow.user_id == user.id))
    await db.commit()


class PortalSessionMiddleware:
    """Independent short-lived cookie, scoped to OIDC routes only."""
    def __init__(self, app):
        self.app = app
        # Independent deployment secret; never share the local JWT signing key.
        self.sessions = SessionMiddleware(app, secret_key=settings.access_portal_cookie_key or secrets.token_urlsafe(48),
                                         session_cookie=COOKIE, max_age=300, path=PREFIX,
                                         same_site="lax", https_only=True)

    async def __call__(self, scope, receive, send):
        target = self.sessions if scope["type"] == "http" and scope["path"].startswith(PREFIX + "/") else self.app
        async def secure_send(message):
            if target is self.sessions and message["type"] == "http.response.start":
                message["headers"] = [(k, v) for k, v in message.get("headers", [])
                                      if k.lower() not in (b"cache-control", b"referrer-policy")]
                message["headers"] += [(b"cache-control", b"no-store"), (b"referrer-policy", b"no-referrer")]
            await send(message)
        await target(scope, receive, secure_send)


class RedactCallback(logging.Filter):
    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            args = list(record.args)
            if str(args[2]).split("?", 1)[0] == PREFIX + "/callback":
                args[2] = PREFIX + "/callback"
                record.args = tuple(args)
        return True
