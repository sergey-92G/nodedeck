import csv
import io
import ipaddress
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, ValidationError, field_validator
from sqlalchemy import ForeignKey, String, Text, delete, select, text
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db
from app.models import ApiKey, Service, CredentialMcpAccess
from app.vault import decrypt_secret, encrypt_secret


MAX_MANUAL_LINKS = 1000


class CredentialDetails(Base):
    __tablename__ = "credential_details"
    key_id: Mapped[int] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default="token")
    passphrase_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)


class CredentialPublicKey(Base):
    __tablename__ = "credential_public_keys"
    key_id: Mapped[int] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class CredentialLink(Base):
    __tablename__ = "credential_links"
    key_id: Mapped[int] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"), primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)


class CredentialFields(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=128)
    kind: Literal["password", "token", "api_key", "ssh"] = "token"
    secret: str | None = Field(default=None, max_length=65536)
    public_key: str | None = Field(default=None, max_length=65536)
    passphrase: str | None = Field(default=None, max_length=4096)
    username: str | None = Field(default=None, max_length=128)
    url: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=10000)
    pinned: bool = False


    @field_validator("name")
    @classmethod
    def validate_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Укажите название")
        return value


class CredentialInput(CredentialFields):
    mcp_enabled: StrictBool = False
    service_ids: list[int] = Field(default_factory=list, max_length=MAX_MANUAL_LINKS)


class CredentialPatch(CredentialInput):
    expected_service_ids: list[int] | None = Field(default=None, max_length=MAX_MANUAL_LINKS)
    # Omitted name is allowed for PATCH; explicitly empty names still fail validation.
    name: str = Field(default="", min_length=1, max_length=128)


router = APIRouter(prefix="/api/keys", dependencies=[Depends(get_current_user)])


class ClearVaultRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation: Literal["ОЧИСТИТЬ"]


@router.post("/clear")
async def clear_vault(spec: ClearVaultRequest, db=Depends(get_db)):
    from app.mcp_access import McpClientCredentials
    for policy in (await db.scalars(select(McpClientCredentials))).all():
        policy.credential_ids = []
    for model in (CredentialMcpAccess, CredentialLink, CredentialPublicKey, CredentialDetails, ApiKey):
        await db.execute(delete(model))
    await db.commit()
    return {"ok": True}


async def validate_services(db, ids):
    ids = set(ids)
    found = set((await db.scalars(select(Service.id).where(Service.id.in_(ids)))).all())
    if found != ids:
        raise HTTPException(422, "Приложение не найдено")


def address_endpoint(value):
    value = (value or "").strip()
    try:
        parsed = urlsplit(value if "://" in value else "//" + value)
        if parsed.username or parsed.password or not parsed.hostname:
            return None
        host = str(ipaddress.ip_address(parsed.hostname))
        defaults = {"http": 80, "https": 443, "ssh": 22, "sftp": 22,
                    "ftp": 21, "smb": 445, "rdp": 3389}
        port = parsed.port if parsed.port is not None else defaults.get(parsed.scheme.lower())
        if port is None or not 1 <= port <= 65535:
            return None
        return host, port
    except ValueError:
        return None


async def key_output(db, key, services=None):
    details = await db.get(CredentialDetails, key.id)
    public_key = await db.get(CredentialPublicKey, key.id)
    ids = (await db.scalars(select(CredentialLink.service_id).join(Service).where(CredentialLink.key_id == key.id))).all()
    if services is None:
        services = (await db.scalars(select(Service))).all()
    address = address_endpoint(key.url)
    automatic = [service.id for service in services if address and address_endpoint(service.url) == address]
    return key_metadata(key, details, public_key, ids, automatic)


def key_metadata(key, details, public_key, ids, automatic):
    return dict(id=key.id, mcp_enabled=key.mcp_enabled, name=key.name, kind=details.kind if details else "token",
                username=key.username, url=key.url, notes=key.notes, pinned=key.pinned,
                service_ids=sorted(set(ids) | set(automatic)), manual_service_ids=list(ids),
                auto_service_ids=automatic, secret_masked="••••••••", secret_hint="",
                public_key=public_key.value if public_key else None,
                has_passphrase=bool(details and details.passphrase_encrypted))


@router.get("")
async def list_keys(response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    keys = (await db.scalars(select(ApiKey).order_by(ApiKey.pinned.desc(), ApiKey.name))).all()
    services = (await db.scalars(select(Service))).all()
    details = {row.key_id: row for row in (await db.scalars(select(CredentialDetails))).all()}
    public_keys = {row.key_id: row for row in (await db.scalars(select(CredentialPublicKey))).all()}
    links = {}
    for key_id, service_id in (await db.execute(
        select(CredentialLink.key_id, CredentialLink.service_id).join(Service)
    )).all():
        links.setdefault(key_id, []).append(service_id)
    endpoints = {}
    for service in services:
        address = address_endpoint(service.url)
        if address:
            endpoints.setdefault(address, []).append(service.id)
    return [key_metadata(key, details.get(key.id), public_keys.get(key.id),
                         links.get(key.id, []), endpoints.get(address_endpoint(key.url), []))
            for key in keys]


async def card_credential_metadata(db, services):
    """Only linkage metadata; never decrypt or serialize credential values."""
    counts = {s.id: {"secret": 0, "username": 0} for s in services}
    references = {s.id: [] for s in services}
    endpoints = {}
    for service in services:
        endpoint = address_endpoint(service.url)
        if endpoint:
            endpoints.setdefault(endpoint, set()).add(service.id)
    links = {}
    for key_id, service_id in (await db.execute(select(CredentialLink.key_id, CredentialLink.service_id))).all():
        links.setdefault(key_id, set()).add(service_id)
    for key_id, url, username, name in (await db.execute(select(ApiKey.id, ApiKey.url, ApiKey.username, ApiKey.name).order_by(ApiKey.name, ApiKey.id))).all():
        automatic = endpoints.get(address_endpoint(url), set())
        for service_id in links.get(key_id, set()) | automatic:
            if service_id in counts:
                counts[service_id]["secret"] += 1
                counts[service_id]["username"] += bool(username)
                references[service_id].append(dict(id=key_id, name=name, automatic=service_id in automatic))
    return counts, references


@router.get("/for-service/{service_id}")
async def card_credentials(service_id: int, response: Response, db=Depends(get_db)):
    if await db.get(Service, service_id) is None:
        raise HTTPException(404, "Карточка не найдена")
    return [row for row in await list_keys(response, db) if service_id in row["service_ids"]]


@router.get("/{key_id}/card-action")
async def card_credential_value(key_id: int, service_id: int,
                                action: Literal["username", "secret", "public_key"],
                                response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    key = await db.get(ApiKey, key_id)
    service = await db.get(Service, service_id)
    if key is None or service is None:
        raise HTTPException(404, "Связанные учётные данные не найдены")
    metadata = await key_output(db, key, [service])
    if service_id not in metadata["service_ids"]:
        raise HTTPException(404, "Связанные учётные данные не найдены")
    value = decrypt_secret(key.secret_encrypted) if action == "secret" else metadata[action]
    if not value:
        raise HTTPException(404, "Значение отсутствует")
    return {"value": value}


async def manual_service_ids(db, key_id):
    return set((await db.scalars(select(CredentialLink.service_id).where(
        CredentialLink.key_id == key_id))).all())


async def replace_links(db, key_id, ids):
    await db.execute(delete(CredentialLink).where(CredentialLink.key_id == key_id))
    db.add_all([CredentialLink(key_id=key_id, service_id=sid) for sid in set(ids)])


async def check_link_snapshot(db, key_id, expected):
    if expected is not None and set(expected) != await manual_service_ids(db, key_id):
        raise HTTPException(409, "Связи изменились. Откройте запись заново и повторите изменения")


async def save_key(db, spec, key=None, *, replace_service_links=True):
    if replace_service_links:
        await validate_services(db, spec.service_ids)
    if not spec.name.strip():
        raise HTTPException(422, "Укажите название")
    if key is None:
        if not spec.secret:
            raise HTTPException(422, "Укажите секрет")
        key = ApiKey(name=spec.name.strip(), secret_encrypted=encrypt_secret(spec.secret), secret_hint="")
        db.add(key)
        await db.flush()
    details = await db.get(CredentialDetails, key.id)
    if details is None:
        details = CredentialDetails(key_id=key.id)
        db.add(details)
    details.kind = spec.kind
    if spec.secret is not None:
        if not spec.secret:
            raise HTTPException(422, "Секрет не может быть пустым")
        key.secret_encrypted = encrypt_secret(spec.secret)
        key.secret_hint = ""
    if spec.passphrase is not None:
        details.passphrase_encrypted = encrypt_secret(spec.passphrase) if spec.passphrase else None
    if spec.kind != "ssh":
        details.passphrase_encrypted = None
    public_key = await db.get(CredentialPublicKey, key.id)
    if spec.kind != "ssh" or spec.public_key == "":
        if public_key is not None:
            await db.delete(public_key)
    elif spec.public_key is not None:
        if public_key is None:
            db.add(CredentialPublicKey(key_id=key.id, value=spec.public_key))
        else:
            public_key.value = spec.public_key
    for field in ("name", "username", "url", "notes", "pinned"):
        setattr(key, field, getattr(spec, field))
    if "mcp_enabled" in spec.model_fields_set:
        key.mcp_enabled = spec.mcp_enabled
    key.name = spec.name.strip()
    if replace_service_links:
        await replace_links(db, key.id, spec.service_ids)
    await db.flush()
    return key


@router.post("")
async def create_key(spec: CredentialInput, db=Depends(get_db)):
    key = await save_key(db, spec)
    await db.commit()
    return await key_output(db, key)


@router.patch("/{key_id}")
async def update_key(key_id: int, spec: CredentialPatch, db=Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    key = await db.get(ApiKey, key_id)
    if key is None:
        raise HTTPException(404, "Запись не найдена")
    details = await db.get(CredentialDetails, key.id)
    current = {field: getattr(key, field) for field in ("name", "username", "url", "notes", "pinned")}
    current["kind"] = details.kind if details else "token"
    changes = spec.model_dump(exclude_unset=True, exclude={"expected_service_ids"})
    replace_service_links = "service_ids" in changes
    if replace_service_links:
        await check_link_snapshot(db, key_id, spec.expected_service_ids)
    merged = CredentialInput.model_validate({**current, **changes})
    await save_key(db, merged, key, replace_service_links=replace_service_links)
    await db.commit()
    return await key_output(db, key)


@router.get("/{key_id}/reveal")
async def reveal_key(key_id: int, response: Response, db=Depends(get_db)):
    key = await db.get(ApiKey, key_id)
    if key is None:
        raise HTTPException(404, "Запись не найдена")
    details = await db.get(CredentialDetails, key_id)
    response.headers["Cache-Control"] = "no-store"
    return {"secret": decrypt_secret(key.secret_encrypted),
            "passphrase": decrypt_secret(details.passphrase_encrypted) if details and details.passphrase_encrypted else None}


@router.delete("/{key_id}")
async def delete_key(key_id: int, db=Depends(get_db)):
    key = await db.get(ApiKey, key_id)
    if key is None:
        raise HTTPException(404, "Запись не найдена")
    await db.execute(delete(CredentialLink).where(CredentialLink.key_id == key_id))
    await db.execute(delete(CredentialPublicKey).where(CredentialPublicKey.key_id == key_id))
    await db.execute(delete(CredentialDetails).where(CredentialDetails.key_id == key_id))
    from app.mcp_access import remove_credential_grants
    await remove_credential_grants(db, key_id)
    await db.delete(key)
    await db.commit()
    return {"ok": True}


class LinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    service_ids: list[int] = Field(max_length=MAX_MANUAL_LINKS)
    expected_service_ids: list[int] | None = Field(default=None, max_length=MAX_MANUAL_LINKS)


@router.put("/{key_id}/links")
async def set_links(key_id: int, spec: LinkInput, db=Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    if await db.get(ApiKey, key_id) is None:
        raise HTTPException(404, "Запись не найдена")
    await check_link_snapshot(db, key_id, spec.expected_service_ids)
    await validate_services(db, spec.service_ids)
    await replace_links(db, key_id, spec.service_ids)
    await db.commit()
    return {"ok": True}


@router.put("/{key_id}/links/{service_id}")
async def add_link(key_id: int, service_id: int, db=Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    if await db.get(ApiKey, key_id) is None or await db.get(Service, service_id) is None:
        raise HTTPException(404, "Запись или карточка не найдена")
    ids = await manual_service_ids(db, key_id)
    if service_id not in ids:
        if len(ids) >= MAX_MANUAL_LINKS:
            raise HTTPException(422, "Достигнут предел ручных связей записи")
        db.add(CredentialLink(key_id=key_id, service_id=service_id))
    await db.commit()
    return {"ok": True}


@router.delete("/{key_id}/links/{service_id}")
async def remove_link(key_id: int, service_id: int, db=Depends(get_db)):
    await db.execute(delete(CredentialLink).where(
        CredentialLink.key_id == key_id, CredentialLink.service_id == service_id))
    await db.commit()
    return {"ok": True}


def origin(value):
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password:
            return None
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme.lower() == "https" else 80)
        if not 1 <= port <= 65535:
            return None
        return (parsed.scheme.lower(), parsed.hostname.lower().rstrip("."), port)
    except ValueError:
        return None


class CsvInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(max_length=2_000_000)


def csv_rows(text):
    """Parse a bounded, unambiguous table before inspecting stored credentials."""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    try:
        fields = reader.fieldnames or []
        if not {"url", "username", "password"}.issubset(fields):
            raise HTTPException(422, "CSV должен содержать url, username, password")
        if len(fields) != len(set(fields)) or any(not field.strip() for field in fields):
            raise HTTPException(422, "CSV содержит пустые или повторяющиеся заголовки")
        rows = []
        for row in reader:
            if len(rows) >= 1000:
                raise HTTPException(422, "Не более 1000 записей за импорт")
            if None in row or any(value is None for value in row.values()):
                raise HTTPException(422, "Количество значений CSV не соответствует заголовкам")
            rows.append(row)
        return rows
    except csv.Error:
        raise HTTPException(422, "Некорректный CSV")


@router.post("/import/preview")
async def preview_csv(spec: CsvInput, response: Response, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    rows = csv_rows(spec.text)
    services = (await db.scalars(select(Service))).all()
    keys = (await db.scalars(select(ApiKey).join(CredentialDetails).where(CredentialDetails.kind == "password"))).all()
    services_by_origin = {}
    for service in services:
        address = origin(service.url)
        if address:
            services_by_origin.setdefault(address, []).append(service.id)
    keys_by_identity = {}
    for key in keys:
        address = origin(key.url or "")
        if address:
            keys_by_identity.setdefault((address, key.username or ""), []).append(key)
    result = []
    seen = set()
    for index, row in enumerate(rows):
        address = origin(row.get("url") or "")
        matches = services_by_origin.get(address, [])
        existing = keys_by_identity.get((address, row.get("username") or ""), [])
        status = "duplicate" if any(decrypt_secret(k.secret_encrypted) == row.get("password") for k in existing) else "conflict" if existing else "matched" if matches else "unmatched"
        identity = (address, row.get("username") or "")
        valid = True
        try:
            CredentialInput(name=row.get("name") or row.get("url") or "Учётная запись", kind="password", secret=row.get("password"), username=row.get("username"), url=row.get("url"))
        except ValidationError:
            valid = False
        if not valid or not address or not row.get("password"):
            status = "invalid"
        elif identity in seen:
            status = "conflict"
        if status != "invalid":
            seen.add(identity)
        result.append(dict(index=index, name=row.get("name") or row.get("url") or "Учётная запись", url=row.get("url"), username=row.get("username"), service_ids=matches, status=status))
    return result


class CsvApply(CsvInput):
    selections: dict[int, list[int]]


@router.post("/import/apply")
async def apply_csv(spec: CsvApply, db=Depends(get_db)):
    preview = await preview_csv(CsvInput(text=spec.text), Response(), db)
    rows = csv_rows(spec.text)
    prepared = []
    for index, ids in spec.selections.items():
        if index < 0 or index >= len(rows):
            raise HTTPException(422, "Некорректная строка")
        if preview[index]["status"] in ("duplicate", "conflict", "invalid"):
            raise HTTPException(409, "Дубликат или конфликт: измените запись вручную")
        row = rows[index]
        try:
            record = CredentialInput(name=preview[index]["name"], kind="password", secret=row["password"], username=row["username"], url=row["url"], service_ids=ids)
        except ValidationError:
            raise HTTPException(422, "Некорректные данные записи")
        await validate_services(db, ids)
        prepared.append(record)
    for record in prepared:
        await save_key(db, record)
    await db.commit()
    return {"created": len(prepared)}
