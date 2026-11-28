import hashlib
import io
import secrets
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, delete, select
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db
from app.models import ApiKey, Service
from app.vault import decrypt_secret
from app.vault_records import CredentialDetails, key_output


class BrowserDevice(Base):
    __tablename__ = "browser_devices"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    service_ids: Mapped[list] = mapped_column(JSON)
    paired: Mapped[bool] = mapped_column(default=False)
    revoked: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    last_used: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class BrowserPolicy(Base):
    __tablename__ = "browser_policies"
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)
    config: Mapped[dict] = mapped_column(JSON)


class BrowserEvent(Base):
    __tablename__ = "browser_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("browser_devices.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[int] = mapped_column(Integer)
    service_name: Mapped[str] = mapped_column(String(512))
    action: Mapped[str] = mapped_column(String(24))
    occurred_at: Mapped[datetime] = mapped_column(DateTime, index=True)


async def remove_service_data(db, service_id):
    from app.mcp_access import McpClientCards
    for policy in (await db.scalars(select(McpClientCards))).all():
        if service_id in policy.service_ids:
            policy.service_ids = [item for item in policy.service_ids if item != service_id]
    from app.analytics import AvailabilitySpan, CredentialRequirement
    for model in (AvailabilitySpan, CredentialRequirement, BrowserPolicy):
        await db.execute(delete(model).where(model.service_id == service_id))
    for device in (await db.scalars(select(BrowserDevice))).all():
        if service_id in device.service_ids:
            device.service_ids = [item for item in device.service_ids if item != service_id]


def now():
    return datetime.now(timezone.utc)


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def origin(value):
    try:
        u = urlsplit(value)
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password:
            return None
        return u.scheme, u.hostname.lower(), u.port or (443 if u.scheme == "https" else 80)
    except ValueError:
        return None


def secure(request):
    if request.url.scheme != "https" and request.headers.get("x-forwarded-proto", "").lower() != "https":
        raise HTTPException(403, "Для подключения расширения откройте NodeDeck по HTTPS")


router = APIRouter(prefix="/api/browser")


class PairInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    service_ids: list[int] = Field(min_length=1, max_length=1000)


@router.get("/devices")
async def devices(user=Depends(get_current_user), db=Depends(get_db)):
    rows = (await db.scalars(select(BrowserDevice).where(BrowserDevice.user_id == user.id))).all()
    return [dict(id=r.id, name=r.name, service_ids=r.service_ids, paired=r.paired, revoked=r.revoked, expires_at=aware(r.expires_at), last_used=aware(r.last_used) if r.last_used else None) for r in rows]


@router.post("/devices")
async def create_device(spec: PairInput, response: Response, user=Depends(get_current_user), db=Depends(get_db)):
    ids = set((await db.scalars(select(Service.id))).all())
    if not set(spec.service_ids) <= ids:
        raise HTTPException(422, "Карточка удалена")
    code = secrets.token_urlsafe(32)
    row = BrowserDevice(name=spec.name, user_id=user.id, service_ids=list(set(spec.service_ids)), token_hash=digest(code), expires_at=now()+timedelta(minutes=5))
    db.add(row)
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return dict(code=code, expires_at=aware(row.expires_at))


class DeviceUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    service_ids: list[int] = Field(max_length=1000)


@router.put("/devices/{device_id}")
async def update_device(device_id: int, spec: DeviceUpdate, user=Depends(get_current_user), db=Depends(get_db)):
    row = await db.get(BrowserDevice, device_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Подключение не найдено")
    if row.revoked:
        raise HTTPException(409, "Подключение отозвано")
    ids = set((await db.scalars(select(Service.id))).all())
    if not set(spec.service_ids) <= ids or not spec.name.strip():
        raise HTTPException(422, "Проверьте название и выбранные карточки")
    row.name = spec.name.strip()
    row.service_ids = sorted(set(spec.service_ids))
    await db.commit()
    return {"ok": True}


@router.delete("/devices/{device_id}")
async def revoke(device_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    row = await db.get(BrowserDevice, device_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Подключение не найдено")
    row.revoked = True
    await db.commit()
    return {"ok": True}


class PairCode(BaseModel):
    code: str = Field(min_length=40, max_length=100)


@router.post("/pair")
async def pair(spec: PairCode, request: Request, response: Response, db=Depends(get_db)):
    secure(request)
    # Одноразовый код заменяется токеном атомарно, включая одновременные запросы.
    from sqlalchemy import update
    token = secrets.token_urlsafe(48)
    result = await db.execute(update(BrowserDevice).where(BrowserDevice.token_hash == digest(spec.code), BrowserDevice.paired.is_(False), BrowserDevice.revoked.is_(False), BrowserDevice.expires_at > now()).values(token_hash=digest(token), paired=True, expires_at=now()+timedelta(days=30)))
    if result.rowcount != 1:
        raise HTTPException(401, "Код недействителен или истёк")
    await db.commit()
    response.headers["Cache-Control"] = "no-store"
    return {"token": token}


async def authorized_device(request: Request, db=Depends(get_db)):
    secure(request)
    token = request.headers.get("authorization", "")
    if not token.startswith("Bearer ") or len(token) > 150:
        raise HTTPException(401, "Подключите расширение")
    row = await db.scalar(select(BrowserDevice).where(BrowserDevice.token_hash == digest(token[7:])))
    if not row or not row.paired or row.revoked or aware(row.expires_at) <= now():
        raise HTTPException(401, "Доступ расширения отозван или истёк")
    return row


@router.post("/catalogue")
async def catalogue(response: Response, device=Depends(authorized_device), db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    services = (await db.scalars(select(Service).where(Service.id.in_(device.service_ids)))).all()
    policies = {r.service_id: r.config for r in (await db.scalars(select(BrowserPolicy))).all()}
    counts = {s.id: 0 for s in services}
    for key in (await db.scalars(select(ApiKey))).all():
        metadata = await key_output(db, key, services)
        for sid in metadata["service_ids"]:
            if sid in counts:
                counts[sid] += 1
    return [dict(id=s.id, name=s.name, url=policies.get(s.id, {}).get("login_url") or s.url,
                 credential_count=counts[s.id]) for s in services]


@router.post("/disconnect")
async def disconnect(device=Depends(authorized_device), db=Depends(get_db)):
    device.revoked = True
    await db.commit()
    return {"ok": True}


class PolicyInput(BaseModel):
    login_url: str = Field(default="", max_length=512)
    path_prefix: str = Field(default="", max_length=256)
    additional_origins: list[str] = Field(default_factory=list, max_length=10)
    username_selector: str = Field(default="", max_length=256)
    password_selector: str = Field(default="", max_length=256)
    submit_selector: str = Field(default="", max_length=256)
    mode: str = Field(default="manual", pattern="^(manual|fill|submit)$")
    default_key_id: int | None = None


@router.get("/policies")
async def policies(user=Depends(get_current_user), db=Depends(get_db)):
    return {r.service_id: r.config for r in (await db.scalars(select(BrowserPolicy))).all()}


@router.put("/policies/{service_id}")
async def save_policy(service_id: int, spec: PolicyInput, user=Depends(get_current_user), db=Depends(get_db)):
    if not await db.get(Service, service_id):
        raise HTTPException(404, "Карточка удалена")
    if (spec.login_url and not origin(spec.login_url)) or any(not origin(u) or urlsplit(u).path not in ("", "/") for u in spec.additional_origins):
        raise HTTPException(422, "Укажите полный HTTP(S)-адрес")
    if spec.path_prefix and not spec.path_prefix.startswith("/"):
        raise HTTPException(422, "Путь должен начинаться с /")
    if spec.default_key_id is not None:
        key = await db.get(ApiKey, spec.default_key_id)
        metadata = await key_output(db, key) if key else None
        if not metadata or metadata["kind"] != "password" or service_id not in metadata["service_ids"]:
            raise HTTPException(422, "Выберите связанную запись с логином и паролем")
    row = await db.get(BrowserPolicy, service_id)
    if row:
        row.config = spec.model_dump()
    else:
        db.add(BrowserPolicy(service_id=service_id, config=spec.model_dump()))
    await db.commit()
    return {"ok": True}


def matches(service, config, url):
    current = origin(url)
    if not current:
        return False
    allowed = [service.url, config.get("login_url", "")] + config.get("additional_origins", [])
    prefix = config.get("path_prefix", "")
    path = urlsplit(url).path or "/"
    return bool(current and any(origin(u) == current for u in allowed) and (not prefix or path == prefix or path.startswith(prefix.rstrip("/")+"/")))


class MatchInput(BaseModel):
    url: str = Field(max_length=2048)


@router.post("/matches")
async def get_matches(spec: MatchInput, response: Response, device=Depends(authorized_device), db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    services = (await db.scalars(select(Service).where(Service.id.in_(device.service_ids)))).all()
    configs = {r.service_id: r.config for r in (await db.scalars(select(BrowserPolicy))).all()}
    found = [s for s in services if matches(s, configs.get(s.id, {}), spec.url)]
    result = []
    for key in (await db.scalars(select(ApiKey))).all():
        metadata = await key_output(db, key, services)
        for service in found:
            if service.id in metadata["service_ids"]:
                result.append(dict(service_id=service.id, service_name=service.name, key_id=key.id, name=key.name, username=key.username,
                                   kind=metadata["kind"], has_public_key=bool(metadata["public_key"]), has_passphrase=metadata["has_passphrase"], policy=configs.get(service.id, {})))
    return result


class RevealInput(MatchInput):
    service_id: int
    key_id: int
    action: str = Field(pattern="^(fill|username|secret|public_key|private_key|passphrase)$")


@router.post("/reveal")
async def reveal(spec: RevealInput, response: Response, device=Depends(authorized_device), db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    service = await db.get(Service, spec.service_id)
    config = await db.get(BrowserPolicy, spec.service_id)
    key = await db.get(ApiKey, spec.key_id)
    if not service or not key or service.id not in device.service_ids or not matches(service, config.config if config else {}, spec.url):
        raise HTTPException(403, "Нет доступа к этому адресу")
    metadata = await key_output(db, key, [service])
    if service.id not in metadata["service_ids"]:
        raise HTTPException(403, "Запись не связана с карточкой")
    if spec.action == "fill" and metadata["kind"] != "password":
        raise HTTPException(422, "Эта запись не предназначена для входа")
    if spec.action in ("public_key", "private_key", "passphrase") and metadata["kind"] != "ssh":
        raise HTTPException(422, "Это не SSH-ключ")
    value = metadata["public_key"] if spec.action == "public_key" else key.username if spec.action == "username" else decrypt_secret(key.secret_encrypted)
    if spec.action == "passphrase":
        details = await db.get(CredentialDetails, key.id)
        value = decrypt_secret(details.passphrase_encrypted) if details and details.passphrase_encrypted else ""
    device.last_used = now()
    db.add(BrowserEvent(device_id=device.id, service_id=service.id, service_name=service.name, action=spec.action, occurred_at=now()))
    from sqlalchemy import delete
    await db.execute(delete(BrowserEvent).where(BrowserEvent.occurred_at < now()-timedelta(days=366)))
    await db.commit()
    return dict(value=value or "", username=key.username or "")


@router.get("/events")
async def events(user=Depends(get_current_user), db=Depends(get_db)):
    rows = (await db.execute(select(BrowserEvent, BrowserDevice.name).join(BrowserDevice).where(BrowserDevice.user_id == user.id).order_by(BrowserEvent.id.desc()).limit(100))).all()
    return [dict(device=name, service_id=e.service_id, service_name=e.service_name, action=e.action, occurred_at=aware(e.occurred_at)) for e, name in rows]


@router.get("/extension.zip")
async def extension(user=Depends(get_current_user)):
    buffer = io.BytesIO()
    root = Path(__file__).resolve().parent.parent / "chrome-extension"
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(root.iterdir()):
            if file.is_file() and file.suffix in (".json", ".js", ".html", ".css", ".svg"):
                archive.write(file, file.name)
    return Response(buffer.getvalue(), media_type="application/zip", headers={"Content-Disposition": 'attachment; filename="nodedeck-chrome.zip"', "Cache-Control": "no-store"})
