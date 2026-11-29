from datetime import datetime, timedelta, timezone
from typing import Literal
from collections import defaultdict
from math import isfinite

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, ConfigDict, model_validator
from sqlalchemy import DateTime, ForeignKey, JSON, String, delete, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db
from app.models import ApiKey, AppSettings, Service, User
from app.vault_records import CredentialDetails, CredentialLink, address_endpoint


class AvailabilitySpan(Base):
    __tablename__ = "availability_spans"
    id: Mapped[int] = mapped_column(primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(512))
    state: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    observed_at: Mapped[datetime] = mapped_column(DateTime)
    valid_until: Mapped[datetime] = mapped_column(DateTime, index=True)


class CredentialRequirement(Base):
    __tablename__ = "credential_requirements"
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)
    required: Mapped[bool] = mapped_column(default=True)


class AnalyticsView(Base):
    __tablename__ = "analytics_views"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    filters: Mapped[dict] = mapped_column(JSON)


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


async def record_observation(db, service, online, now, *, interval=None, cleanup=True):
    # Продлеваем только непрерывно наблюдаемый интервал того же адреса.
    state = "unknown" if online is None else "online" if online else "offline"
    span = await db.scalar(select(AvailabilitySpan).where(AvailabilitySpan.service_id == service.id).order_by(AvailabilitySpan.id.desc()).limit(1))
    if interval is None:
        config = await db.scalar(select(AppSettings).limit(1))
        interval = (config.health_check_interval if config else 60) or 60
    interval = max(15, min(900, interval))
    expiry = now + timedelta(seconds=max(180, interval * 3))
    if span and span.state == state and span.endpoint == service.url and utc(span.valid_until) >= now:
        span.observed_at = now
        span.valid_until = expiry
    else:
        if span and utc(span.valid_until) > now:
            span.valid_until = now
        db.add(AvailabilitySpan(service_id=service.id, endpoint=service.url, state=state, started_at=now, observed_at=now, valid_until=expiry))
    # SQLite returns naive datetimes. Let SQL select deleted rows instead of
    # evaluating the UTC cutoff against loaded ORM instances in Python.
    if cleanup:
        await db.execute(delete(AvailabilitySpan).where(
            AvailabilitySpan.service_id == service.id,
            AvailabilitySpan.valid_until < now - timedelta(days=366),
        ).execution_options(synchronize_session="fetch"))


router = APIRouter(prefix="/api/analytics", dependencies=[Depends(get_current_user)])


@router.get("")
async def overview(response: Response, start: datetime, end: datetime, summary: bool = False, detail_id: int | None = None, db=Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    start, end = utc(start), min(utc(end), datetime.now(timezone.utc))
    if start >= end or end - start > timedelta(days=366):
        raise HTTPException(422, "Выберите период до 366 дней")
    services = (await db.scalars(select(Service))).all()
    services_by_endpoint = defaultdict(set)
    for service in services:
        endpoint = address_endpoint(service.url)
        if endpoint:
            services_by_endpoint[endpoint].add(service.id)
    manual_links = defaultdict(set)
    for key_id, service_id in await db.execute(select(CredentialLink.key_id, CredentialLink.service_id)):
        manual_links[key_id].add(service_id)
    credentials = defaultdict(list)
    metadata = select(ApiKey.id, ApiKey.url, CredentialDetails.kind).outerjoin(
        CredentialDetails, CredentialDetails.key_id == ApiKey.id
    ).where(ApiKey.secret_encrypted != "")
    for key_id, url, kind in await db.execute(metadata):
        automatic = services_by_endpoint.get(address_endpoint(url), set())
        manual = manual_links[key_id]
        for service_id in automatic | manual:
            credentials[service_id].append(dict(id=key_id, kind=kind or "token",
                                                manual=service_id in manual, automatic=service_id in automatic))
    requirements = {r.service_id: r.required for r in (await db.scalars(select(CredentialRequirement))).all()}
    spans = (await db.scalars(select(AvailabilitySpan).where(AvailabilitySpan.valid_until > start, AvailabilitySpan.started_at < end).order_by(AvailabilitySpan.started_at))).all()
    by_service = {}
    for span in spans:
        by_service.setdefault(span.service_id, []).append(span)
    rows = []
    config = await db.scalar(select(AppSettings).limit(1))
    interval = max(15, min(900, (config.health_check_interval if config else 60) or 60))
    from app.health import availability
    for service in services:
        include_history = not summary or service.id == detail_id
        timeline, seconds = [], {"online": 0, "offline": 0, "unknown": 0}
        outages, longest = 0, 0
        cursor = start
        for span in by_service.get(service.id, []):
            if span.endpoint != service.url:
                continue
            left, right = max(start, cursor, utc(span.started_at)), min(end, utc(span.valid_until))
            if right <= left:
                continue
            if include_history and left > cursor:
                timeline.append(dict(start=cursor.isoformat(), end=left.isoformat(), state="unknown"))
            duration = max(0, (right - left).total_seconds())
            seconds[span.state] += duration
            if span.state == "offline":
                outages += 1
                longest = max(longest, duration)
            if include_history:
                timeline.append(dict(start=left.isoformat(), end=right.isoformat(), state=span.state))
            cursor = max(cursor, right)
        if include_history and cursor < end:
            timeline.append(dict(start=cursor.isoformat(), end=end.isoformat(), state="unknown"))
        observed = seconds["online"] + seconds["offline"]
        total = (end - start).total_seconds()
        rows.append(dict(id=service.id, name=service.name, host=service.host, port=service.port, protocol=service.protocol,
                         status=availability(service, interval)["status"],
                         uptime=round(seconds["online"] / observed * 100, 3) if observed else None,
                         coverage=round(observed / total * 100, 2), downtime=seconds["offline"], unknown=total-observed,
                         outages=outages, longest_outage=longest, last_checked=utc(service.last_checked) if service.last_checked else None,
                         credentials_required=requirements.get(service.id, True), credentials=credentials[service.id], timeline=timeline))
    return dict(start=start, end=end, rows=rows)


class RequirementInput(BaseModel):
    required: bool


@router.put("/requirements/{service_id}")
async def requirement(service_id: int, spec: RequirementInput, db=Depends(get_db)):
    if not await db.get(Service, service_id):
        raise HTTPException(404, "Карточка удалена")
    statement = insert(CredentialRequirement).values(service_id=service_id, required=spec.required)
    await db.execute(statement.on_conflict_do_update(index_elements=["service_id"], set_={"required": spec.required}))
    await db.commit()
    return {"ok": True}


class FilterRule(BaseModel):
    field: Literal['host', 'port', 'protocol', 'status', 'group', 'uptime', 'coverage', 'outages', 'downtime', 'longest_outage', 'credentials', 'kind', 'link', 'required']
    op: Literal['eq', 'ne', 'contains', 'gte', 'lte', 'empty']
    value: str = Field(default='', max_length=512)


    @model_validator(mode="after")
    def validate_comparison(self):
        numeric = self.field in {"port", "uptime", "coverage", "outages", "downtime", "longest_outage", "credentials"}
        if self.op in {"gte", "lte"} and not numeric:
            raise ValueError("Для сравнения границ выберите числовое поле")
        if self.op == "contains" and self.field not in {"host", "protocol"}:
            raise ValueError("Поиск подстроки доступен только для адреса и протокола")
        if self.op != "empty" and not self.value.strip():
            raise ValueError("Укажите значение условия")
        if numeric and self.op != "empty":
            try:
                number = float(self.value.replace(",", "."))
            except ValueError:
                raise ValueError("Введите число")
            if not isfinite(number):
                raise ValueError("Введите конечное число")
        if self.field == "group" and self.op != "empty":
            if not self.value.isdecimal() or int(self.value) < 1:
                raise ValueError("Выберите группу")
        options = {
            "status": {"online", "offline", "warning", "unknown"},
            "kind": {"password", "token", "api_key", "ssh"},
            "link": {"manual", "automatic"}, "required": {"true", "false"},
        }
        if self.field in options and self.op != "empty" and self.value not in options[self.field]:
            raise ValueError("Выберите значение из справочника")
        return self


class ViewFilters(BaseModel):
    period: Literal['1', '7', '30', '90', '365', 'custom'] = '7'
    start: str = Field(default='', max_length=40)
    end: str = Field(default='', max_length=40)
    query: str = Field(default='', max_length=512)
    logic: Literal['all', 'any'] = 'all'
    rules: list[FilterRule] = Field(default_factory=list, max_length=50)
    sort: Literal['name', 'host', 'port', 'protocol', 'status', 'uptime', 'coverage', 'outages', 'downtime', 'longest_outage', 'credentials'] = 'name'
    direction: Literal['asc', 'desc'] = 'asc'
    view: Literal['table', 'cards'] = 'table'


    @model_validator(mode="after")
    def validate_period(self):
        if self.period == "custom":
            start, end = utc(datetime.fromisoformat(self.start)), utc(datetime.fromisoformat(self.end))
            if not timedelta(0) < end - start <= timedelta(days=366):
                raise ValueError("Выберите период до 366 дней")
        return self


class ViewInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    filters: ViewFilters


@router.get("/views")
async def views(user=Depends(get_current_user), db=Depends(get_db)):
    return [dict(id=v.id, name=v.name, filters=v.filters) for v in (await db.scalars(select(AnalyticsView).where(AnalyticsView.user_id == user.id))).all()]


@router.post("/views")
async def save_view(spec: ViewInput, user=Depends(get_current_user), db=Depends(get_db)):
    import json
    filters = spec.filters.model_dump()
    if len(json.dumps(filters)) > 16000:
        raise HTTPException(422, "Слишком много условий")
    # Резервируем запись SQLite до чтения квоты и поиска имени.
    await db.execute(update(User).where(User.id == user.id).values(id=User.id))
    existing = (await db.scalars(select(AnalyticsView).where(AnalyticsView.user_id == user.id))).all()
    row = next((v for v in existing if v.name == spec.name), None)
    if not row and len(existing) >= 50:
        raise HTTPException(422, "Можно сохранить до 50 представлений")
    if row:
        row.filters = filters
    else:
        db.add(AnalyticsView(user_id=user.id, name=spec.name, filters=filters))
    await db.commit()
    return {"ok": True}


@router.delete("/views/{view_id}")
async def remove_view(view_id: int, user=Depends(get_current_user), db=Depends(get_db)):
    await db.execute(delete(AnalyticsView).where(AnalyticsView.id == view_id, AnalyticsView.user_id == user.id))
    await db.commit()
    return {"ok": True}
