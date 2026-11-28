"""User-owned service collections, independent of discovery."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import ForeignKey, String, JSON, delete, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db
from app.group_hierarchy import has_group_cycle
from app.models import Service


class ServiceGroup(Base):
    __tablename__ = "service_groups"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)


class GroupParent(Base):
    __tablename__ = "service_group_parents"
    group_id: Mapped[int] = mapped_column(ForeignKey("service_groups.id", ondelete="CASCADE"), primary_key=True)
    parent_id: Mapped[int] = mapped_column(ForeignKey("service_groups.id", ondelete="CASCADE"), index=True)


class GroupMember(Base):
    __tablename__ = "service_group_members"
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("service_groups.id", ondelete="CASCADE"), index=True)


class GroupSpec(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    service_ids: list[int] = Field(default_factory=list, max_length=10000)
    parent_id: int | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Введите название группы")
        return value


class CreateGroupSpec(GroupSpec):
    ungrouped_only: bool = False
    from_parent_only: bool = False


router = APIRouter(prefix="/api/service-groups", dependencies=[Depends(get_current_user)])


@router.get("")
async def list_groups(db: AsyncSession = Depends(get_db)):
    groups = (await db.scalars(select(ServiceGroup).order_by(ServiceGroup.name))).all()
    members = (await db.execute(select(GroupMember.group_id, GroupMember.service_id).join(Service, Service.id == GroupMember.service_id))).all()
    parents = dict((await db.execute(select(GroupParent.group_id, GroupParent.parent_id))).all())
    return [{"parent_id": parents.get(group.id), "id": group.id, "name": group.name, "service_ids": [sid for gid, sid in members if gid == group.id]} for group in groups]



async def save_group(data, db, group=None):
    saved_parent_id = None if group is None else await db.scalar(select(GroupParent.parent_id).where(GroupParent.group_id == group.id))
    parent_id = data.parent_id if group is None or "parent_id" in data.model_fields_set else saved_parent_id
    if parent_id is not None:
        if not await db.get(ServiceGroup, parent_id):
            raise HTTPException(404, "Родительская группа не найдена")
        parents = dict((await db.execute(select(GroupParent.group_id, GroupParent.parent_id))).all())
        if group is not None:
            parents[group.id] = parent_id
        if has_group_cycle(parents):
            raise HTTPException(422, "Нельзя создать цикл групп")
    from_parent_only = getattr(data, "from_parent_only", False)
    if from_parent_only and parent_id is None:
        raise HTTPException(422, "Укажите родительскую группу")
    ids = set(data.service_ids)
    if from_parent_only:
        actual = set((await db.scalars(select(GroupMember.service_id).where(GroupMember.service_id.in_(ids), GroupMember.group_id == parent_id))).all())
        if not ids or actual != ids:
            raise HTTPException(409, "Состав группы изменился. Выберите карточки заново")
    existing = set((await db.scalars(select(Service.id).where(Service.id.in_(ids)))).all())
    if ids != existing:
        raise HTTPException(422, "Некоторые приложения уже удалены. Обновите список")
    duplicate = await db.scalar(select(ServiceGroup).where(ServiceGroup.name == data.name))
    if duplicate and (group is None or duplicate.id != group.id):
        raise HTTPException(409, "Группа с таким названием уже существует")
    ungrouped_only = getattr(data, "ungrouped_only", False)
    if ungrouped_only and not ids:
        raise HTTPException(422, "Выберите приложения")
    if ungrouped_only and await db.scalar(select(GroupMember.service_id).where(GroupMember.service_id.in_(ids)).limit(1)):
        raise HTTPException(409, "Некоторые приложения уже перемещены в другую группу. Обновите список")
    try:
        if group is None:
            group = ServiceGroup(name=data.name)
            db.add(group)
            await db.flush()
            if parent_id is not None:
                db.add(GroupParent(group_id=group.id, parent_id=parent_id))
        elif parent_id != saved_parent_id:
            await db.execute(delete(GroupParent).where(GroupParent.group_id == group.id))
            if parent_id is not None:
                db.add(GroupParent(group_id=group.id, parent_id=parent_id))
        group.name = data.name
        # A service belongs to one manual group; selected services are moved.
        if parent_id is not None:
            await db.execute(update(GroupMember).where(GroupMember.group_id == group.id, GroupMember.service_id.not_in(ids)).values(group_id=parent_id))
        if not ungrouped_only:
            await db.execute(delete(GroupMember).where((GroupMember.group_id == group.id) | GroupMember.service_id.in_(ids)))
        db.add_all([GroupMember(service_id=sid, group_id=group.id) for sid in ids])
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Группы изменились. Обновите список и повторите сохранение")
    return {"id": group.id, "name": group.name, "parent_id": parent_id, "service_ids": sorted(ids)}


@router.post("")
async def create_group(data: CreateGroupSpec, db: AsyncSession = Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    return await save_group(data, db)


@router.put("/{group_id}")
async def update_group(group_id: int, data: GroupSpec, db: AsyncSession = Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    group = await db.get(ServiceGroup, group_id)
    if not group:
        raise HTTPException(404, "Группа не найдена")
    return await save_group(data, db, group)


@router.delete("/{group_id}")
async def delete_group(group_id: int, db: AsyncSession = Depends(get_db)):
    await db.execute(text("BEGIN IMMEDIATE"))
    group = await db.get(ServiceGroup, group_id)
    if not group:
        raise HTTPException(404, "Группа не найдена")
    parent_id = await db.scalar(select(GroupParent.parent_id).where(GroupParent.group_id == group_id))
    if parent_id is not None:
        await db.execute(update(GroupParent).where(GroupParent.parent_id == group_id).values(parent_id=parent_id))
        await db.execute(update(GroupMember).where(GroupMember.group_id == group_id).values(group_id=parent_id))
    else:
        children = list((await db.scalars(select(GroupParent.group_id).where(GroupParent.parent_id == group_id))).all())
        frontier = list(children)
        while frontier:
            more = list((await db.scalars(select(GroupParent.group_id).where(GroupParent.parent_id.in_(frontier)))).all())
            frontier = [ident for ident in more if ident not in children and ident != group_id]
            children.extend(frontier)
        await db.execute(delete(GroupParent).where(GroupParent.group_id.in_(children)))
        await db.execute(delete(GroupMember).where(GroupMember.group_id.in_([group_id, *children])))
        await db.execute(delete(GroupParent).where(GroupParent.parent_id == group_id))
        await db.execute(delete(ServiceGroup).where(ServiceGroup.id.in_(children)))
    await db.execute(delete(GroupParent).where(GroupParent.group_id == group_id))
    await db.delete(group)
    await db.commit()
    return {"ok": True}


class MembershipSpec(BaseModel):
    group_id: int | None = None


@router.put("/members/{service_id}")
async def move_service(service_id: int, data: MembershipSpec, db: AsyncSession = Depends(get_db)):
    service = await db.get(Service, service_id)
    if not service:
        raise HTTPException(404, "Приложение не найдено")
    if data.group_id is not None:
        group = await db.get(ServiceGroup, data.group_id)
        if not group:
            raise HTTPException(404, "Группа не найдена")
    try:
        await db.execute(delete(GroupMember).where(GroupMember.service_id == service_id))
        if data.group_id is not None:
            db.add(GroupMember(service_id=service_id, group_id=data.group_id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Группы изменились. Обновите список и повторите перемещение")
    return {"service_id": service_id, "group_id": data.group_id}


class CardOrder(Base):
    __tablename__ = "service_card_orders"
    scope: Mapped[str] = mapped_column(String(128), primary_key=True)
    service_ids: Mapped[list] = mapped_column(JSON, default=list)


class CardOrderSpec(BaseModel):
    scope: str = Field(max_length=128, pattern=r"^(ip:.+|manual:(none|[0-9]+))$")
    service_ids: list[int] = Field(min_length=1, max_length=10000)


@router.get("/layout/order")
async def list_card_orders(db: AsyncSession = Depends(get_db)):
    return {row.scope: row.service_ids for row in (await db.scalars(select(CardOrder))).all()}


@router.put("/layout/order")
async def save_card_order(data: CardOrderSpec, db: AsyncSession = Depends(get_db)):
    from sqlalchemy.dialects.sqlite import insert
    query = select(Service.id).order_by(Service.id)
    if data.scope.startswith("ip:"):
        query = query.where(Service.host == data.scope[3:])
    elif data.scope == "manual:none":
        query = query.where(~Service.id.in_(select(GroupMember.service_id)))
    else:
        group_id = int(data.scope.split(":")[1])
        if not await db.get(ServiceGroup, group_id):
            raise HTTPException(404, "Группа не найдена")
        query = query.join(GroupMember, GroupMember.service_id == Service.id).where(GroupMember.group_id == group_id)
    members = list((await db.scalars(query)).all())
    selected = set(data.service_ids)
    if len(selected) != len(data.service_ids) or not selected.issubset(members):
        raise HTTPException(409, "Состав группы изменился. Обновите список")
    previous = await db.get(CardOrder, data.scope)
    ordered = [sid for sid in (previous.service_ids if previous else []) if sid in members]
    ordered += [sid for sid in members if sid not in ordered]
    # Filtered reordering replaces only visible slots, preserving hidden cards.
    replacements = iter(data.service_ids)
    ordered = [next(replacements) if sid in selected else sid for sid in ordered]
    statement = insert(CardOrder).values(scope=data.scope, service_ids=ordered)
    await db.execute(statement.on_conflict_do_update(index_elements=[CardOrder.scope], set_={"service_ids": ordered}))
    await db.commit()
    return ordered
