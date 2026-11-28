"""Administration and opaque client credentials for the NodeDeck MCP endpoint."""

import hashlib
import secrets
import re
from typing import Annotated
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, Query, Path
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import Boolean, DateTime, Integer, JSON, String, select
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db
from app.models import Service, ApiKey
from app.models import ServiceMcpAccess as ServiceMcpAccess, CredentialMcpAccess as CredentialMcpAccess
from app.mcp_logging import McpAuditDetail, McpAdminRoute, add_event, emit, request_context
from app.mcp_urls import endpoint

from app.ip_analysis import NetworkPolicy, NetworkSettings, read_policy

SCOPES = {
    "network:analyze": "Анализ занятости IP без резервирования",
    "cards:read": "Просмотр доступных карточек и групп",
    "credentials:read": "Просмотр доступных записей хранилища",
    "secrets:read": "Получение секретов доступных записей",
    "cards:write": "Создание и изменение карточек",
    "cards:move": "Перемещение карточек между группами",
    "cards:delete": "Удаление доступных карточек (секреты сохраняются)",
    "credentials:write": "Сохранение и изменение доступов",
    "credentials:delete": "Удаление доступных записей хранилища и их секретов",
    "groups:write": "Создание, переименование и перенос групп любой вложенности",
    "groups:delete": "Удаление пустых групп",
}


class McpSettings(Base):
    __tablename__ = "mcp_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    public_url: Mapped[str] = mapped_column(String(512), default="")


class McpClient(Base):
    __tablename__ = "mcp_clients"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    scopes: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class McpAudit(Base):
    __tablename__ = "mcp_audit"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    client_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    operation: Mapped[str] = mapped_column(String(64))
    outcome: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class McpClientCards(Base):
    __tablename__ = "mcp_client_cards"
    client_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_ids: Mapped[list] = mapped_column(JSON)


async def client_card_ids(db, client_id):
    policy = await db.get(McpClientCards, client_id)
    if policy is not None:
        return policy.service_ids
    return []


async def migrate_client_cards(db):
    """Snapshot legacy grants once; never broaden an existing client policy."""
    legacy_ids = list((await db.scalars(select(ServiceMcpAccess.service_id).join(Service).where(
        ServiceMcpAccess.enabled.is_(True)))).all())
    for client in (await db.scalars(select(McpClient))).all():
        if await db.get(McpClientCards, client.id) is None:
            db.add(McpClientCards(client_id=client.id, service_ids=legacy_ids))


class McpClientCredentials(Base):
    __tablename__ = "mcp_client_credentials"
    client_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    credential_ids: Mapped[list] = mapped_column(JSON)


async def client_credential_ids(db, client_id):
    policy = await db.get(McpClientCredentials, client_id)
    if policy is not None:
        return policy.credential_ids
    return []


async def migrate_client_credentials(db):
    """Snapshot legacy grants once; never broaden an existing client policy."""
    legacy_ids = list((await db.scalars(select(CredentialMcpAccess.key_id).join(ApiKey).where(
        CredentialMcpAccess.enabled.is_(True)))).all())
    for client in (await db.scalars(select(McpClient))).all():
        if await db.get(McpClientCredentials, client.id) is None:
            db.add(McpClientCredentials(client_id=client.id, credential_ids=legacy_ids))


def token_hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def active(client):
    return bool(client and client.revoked_at is None and client.expires_at > datetime.utcnow())


async def authenticate(db, authorization):
    match = re.fullmatch(r"Bearer +(?P<token>ndmcp_[A-Za-z0-9_-]{43})", authorization or "", re.IGNORECASE)
    if not match:
        return None
    value = match["token"]
    client = await db.scalar(select(McpClient).where(McpClient.token_hash == token_hash(value)))
    return client if active(client) else None


def client_output(client):
    def stamp(value):
        return value.isoformat() + "Z" if value else None
    return {"id": client.id, "name": client.name, "scopes": client.scopes,
            "created_at": stamp(client.created_at), "expires_at": stamp(client.expires_at),
            "revoked_at": stamp(client.revoked_at), "last_used_at": stamp(client.last_used_at),
            "active": active(client)}


class ClientInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True, hide_input_in_errors=True)
    name: str = Field(min_length=1, max_length=128)
    scopes: list[str] = Field(min_length=1, max_length=len(SCOPES))
    expires_days: int = Field(default=90, ge=1, le=365)
    allow_existing_cards: bool = False


class ClientPermissionsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    scopes: list[str] = Field(max_length=len(SCOPES))


async def admin_actor(user=Depends(get_current_user)):
    context = request_context.get()
    if context is not None:
        context["actor_id"] = user.id
    return user


router = APIRouter(prefix="/api/mcp", dependencies=[Depends(admin_actor)], route_class=McpAdminRoute)


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    enabled: bool
    public_url: str = Field(max_length=512)


@router.get("/settings")
async def read_settings(db=Depends(get_db)):
    row = await db.get(McpSettings, 1)
    return {"enabled": bool(row and row.enabled), "public_url": row.public_url if row else ""}


@router.put("/settings")
async def write_settings(spec: SettingsInput, db=Depends(get_db)):
    value = spec.public_url.strip()
    try:
        if value or spec.enabled:
            value, _, _ = endpoint(value, public=True)
        valid = True
    except ValueError:
        valid = False
    if (value or spec.enabled) and not valid:
        raise HTTPException(422, "Укажите полный HTTP(S)-адрес с путём /mcp/ без параметров и учётных данных")
    row = await db.get(McpSettings, 1)
    if row is None:
        row = McpSettings(id=1)
        db.add(row)
    row.enabled, row.public_url = spec.enabled, value
    await add_event(db, "settings.update", "ok", category="admin")
    await db.commit()
    emit("settings.update", "ok", category="admin")
    return {"enabled": row.enabled, "public_url": row.public_url}


class CardAccessInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    enabled: bool


class ClientCardAccessInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    service_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(max_length=10000)


class ClientCredentialAccessInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    credential_ids: list[Annotated[int, Field(gt=0, le=2**63 - 1)]] = Field(max_length=10000)


@router.get("/clients")
async def clients(response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = (await db.scalars(select(McpClient).order_by(McpClient.id.desc()))).all()
    return {"endpoint_path": "/mcp/", "scopes": SCOPES, "clients": [client_output(c) for c in rows]}


@router.get("/clients/{client_id}/card-access")
async def read_client_card_access(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                                 response: Response, db=Depends(get_db)):
    if await db.get(McpClient, client_id) is None:
        raise HTTPException(404, "Клиент не найден")
    cards = (await db.scalars(select(Service).order_by(Service.name, Service.id))).all()
    ids = {card.id for card in cards}
    allowed = ids.intersection(await client_card_ids(db, client_id))
    response.headers["Cache-Control"] = "no-store"
    return {"total": len(ids), "enabled": len(allowed), "service_ids": sorted(allowed),
            "cards": [{"id": card.id, "name": card.name, "host": card.host, "port": card.port} for card in cards]}


@router.put("/clients/{client_id}/card-access")
async def write_client_card_access(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                                  spec: CardAccessInput | ClientCardAccessInput, response: Response, db=Depends(get_db)):
    client = await db.get(McpClient, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    if not active(client):
        raise HTTPException(409, "Токен отозван или истёк")
    existing = set((await db.scalars(select(Service.id))).all())
    ids = sorted(existing if spec.enabled else []) if isinstance(spec, CardAccessInput) else sorted(set(spec.service_ids))
    if not set(ids) <= existing:
        raise HTTPException(422, "Список карточек изменился. Обновите его и повторите выбор")
    await db.execute(sqlite_insert(McpClientCards).values(client_id=client_id, service_ids=ids)
                     .on_conflict_do_update(index_elements=["client_id"], set_={"service_ids": ids}))
    await add_event(db, "client.cards.update", "ok", client_id, category="admin")
    await db.commit()
    emit("client.cards.update", "ok", client_id, category="admin")
    return await read_client_card_access(client_id, response, db)


@router.get("/clients/{client_id}/credential-access")
async def read_client_credential_access(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                                 response: Response, db=Depends(get_db)):
    client = await db.get(McpClient, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    settings = await db.get(McpSettings, 1)
    server_enabled = bool(settings and settings.enabled)
    client_active = active(client)
    scopes = set(client.scopes)
    rows = (await db.execute(
        select(ApiKey.id, ApiKey.name, CredentialMcpAccess.enabled)
        .outerjoin(CredentialMcpAccess, CredentialMcpAccess.key_id == ApiKey.id)
        .order_by(ApiKey.name, ApiKey.id)
    )).all()
    allowed = {row.id for row in rows}.intersection(await client_credential_ids(db, client_id))
    credentials = []
    for key_id, name, mcp_enabled in rows:
        blockers = [
            reason for permitted, reason in (
                (server_enabled, "server_disabled"),
                (client_active, "client_inactive"),
                (key_id in allowed, "not_selected"),
                (mcp_enabled, "record_disabled"),
            ) if not permitted
        ]
        credentials.append({
            "id": key_id, "name": name, "mcp_enabled": bool(mcp_enabled),
            "metadata_blocked_by": blockers + ([] if "credentials:read" in scopes else ["scope_missing"]),
            "secret_blocked_by": blockers + ([] if "secrets:read" in scopes else ["scope_missing"]),
        })
    response.headers["Cache-Control"] = "no-store"
    return {"total": len(rows), "enabled": len(allowed), "credential_ids": sorted(allowed),
            "effective_metadata": sum(not row["metadata_blocked_by"] for row in credentials),
            "effective_secrets": sum(not row["secret_blocked_by"] for row in credentials),
            "credentials": credentials}


@router.put("/clients/{client_id}/credential-access")
async def write_client_credential_access(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                                  spec: CardAccessInput | ClientCredentialAccessInput, response: Response, db=Depends(get_db)):
    client = await db.get(McpClient, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    if not active(client):
        raise HTTPException(409, "Токен отозван или истёк")
    existing = set((await db.scalars(select(ApiKey.id))).all())
    ids = sorted(existing if spec.enabled else []) if isinstance(spec, CardAccessInput) else sorted(set(spec.credential_ids))
    if not set(ids) <= existing:
        raise HTTPException(422, "Список записей хранилища изменился. Обновите его и повторите выбор")
    await db.execute(sqlite_insert(McpClientCredentials).values(client_id=client_id, credential_ids=ids)
                     .on_conflict_do_update(index_elements=["client_id"], set_={"credential_ids": ids}))
    await add_event(db, "client.credentials.update", "ok", client_id, category="admin")
    await db.commit()
    emit("client.credentials.update", "ok", client_id, category="admin")
    return await read_client_credential_access(client_id, response, db)


@router.post("/clients")
async def create_client(spec: ClientInput, response: Response, db=Depends(get_db)):
    if not set(spec.scopes) <= SCOPES.keys():
        raise HTTPException(422, "Неизвестное право MCP")
    raw = "ndmcp_" + secrets.token_urlsafe(32)
    client = McpClient(name=spec.name, token_hash=token_hash(raw), scopes=sorted(set(spec.scopes)),
                       expires_at=datetime.utcnow() + timedelta(days=spec.expires_days))
    db.add(client)
    await db.flush()
    ids = list((await db.scalars(select(Service.id))).all()) if spec.allow_existing_cards else []
    db.add(McpClientCards(client_id=client.id, service_ids=ids))
    db.add(McpClientCredentials(client_id=client.id, credential_ids=[]))
    await add_event(db, "client.create", "ok", client.id, category="admin")
    await db.commit()
    emit("client.create", "ok", client.id, category="admin")
    response.headers["Cache-Control"] = "no-store"
    return {"client": client_output(client), "token": raw}


@router.patch("/clients/{client_id}")
async def update_client_permissions(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)],
                                    spec: ClientPermissionsInput, response: Response, db=Depends(get_db)):
    if not set(spec.scopes) <= SCOPES.keys():
        raise HTTPException(422, "Неизвестное право MCP")
    client = await db.get(McpClient, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    if not active(client):
        raise HTTPException(409, "Нельзя изменить права отозванного или истёкшего токена")
    client.scopes = sorted(set(spec.scopes))
    await add_event(db, "client.permissions.update", "ok", client.id, category="admin")
    await db.commit()
    emit("client.permissions.update", "ok", client.id, category="admin")
    response.headers["Cache-Control"] = "no-store"
    return client_output(client)


@router.delete("/clients/{client_id}")
async def revoke_client(client_id: Annotated[int, Path(gt=0, le=2**63 - 1)], db=Depends(get_db)):
    client = await db.get(McpClient, client_id)
    if client is None:
        raise HTTPException(404, "Клиент не найден")
    if client.revoked_at is not None:
        return {"ok": True}
    client.revoked_at = datetime.utcnow()
    await add_event(db, "client.revoke", "ok", client.id, category="admin")
    await db.commit()
    emit("client.revoke", "ok", client.id, category="admin")
    return {"ok": True}


@router.get("/logs")
async def logs(response: Response, before: int | None = Query(None, gt=0, le=2**63 - 1),
               limit: int = Query(50, ge=1, le=100), client_id: int | None = Query(None, gt=0, le=2**63 - 1),
               outcome: str | None = Query(None, pattern="^(ok|denied|error)$"),
               operation: str | None = Query(None, max_length=64),
               request_id: str | None = Query(None, max_length=36),
               since: datetime | None = None, until: datetime | None = None, db=Depends(get_db)):
    from datetime import timezone
    def utc(value):
        return value.astimezone(timezone.utc).replace(tzinfo=None) if value and value.tzinfo else value
    try:
        since, until = utc(since), utc(until)
    except (ValueError, OverflowError):
        raise HTTPException(422, "Период выходит за допустимый диапазон дат") from None
    if since and until and since > until:
        raise HTTPException(422, "Начало периода позже окончания")
    response.headers["Cache-Control"] = "no-store"
    query = select(McpAudit, McpAuditDetail.details).outerjoin(McpAuditDetail, McpAuditDetail.audit_id == McpAudit.id)
    for condition in (McpAudit.id < before if before else None,
                      McpAudit.client_id == client_id if client_id else None,
                      McpAudit.outcome == outcome if outcome else None,
                      McpAudit.operation == operation if operation else None,
                      McpAudit.created_at >= since if since else None,
                      McpAudit.created_at <= until if until else None,
                      McpAuditDetail.details["request_id"].as_string() == request_id if request_id else None):
        if condition is not None:
            query = query.where(condition)
    rows = (await db.execute(query.order_by(McpAudit.id.desc()).limit(limit + 1))).all()
    return {"items": [{"id": row.id, "client_id": row.client_id, "operation": row.operation,
                       "outcome": row.outcome, "created_at": row.created_at.isoformat() + "Z",
                       "details": details or {}} for row, details in rows[:limit]],
            "next_before": rows[limit - 1][0].id if len(rows) > limit else None}


@router.get("/network-settings")
async def read_network_settings(response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return (await read_policy(db)).model_dump()


@router.put("/network-settings")
async def write_network_settings(spec: NetworkPolicy, db=Depends(get_db)):
    await db.execute(sqlite_insert(NetworkSettings).values(id=1, policy=spec.model_dump()).on_conflict_do_update(
        index_elements=[NetworkSettings.id], set_={"policy": spec.model_dump()}))
    await add_event(db, "network.settings.update", "ok", category="admin")
    await db.commit()
    emit("network.settings.update", "ok", category="admin")
    return spec.model_dump()


async def remove_credential_grants(db, key_id):
    """Prevent a deleted record ID from granting access to a later record."""
    for policy in (await db.scalars(select(McpClientCredentials))).all():
        if key_id in policy.credential_ids:
            policy.credential_ids = [ident for ident in policy.credential_ids if ident != key_id]
