"""Persistent display names for infrastructure addresses."""
from ipaddress import ip_address

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import String, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.auth import get_current_user
from app.database import Base, get_db


class HostName(Base):
    __tablename__ = "host_names"
    host: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128))


class HostNameSpec(BaseModel):
    host: str
    name: str = Field(max_length=128)

    @field_validator("host")
    @classmethod
    def validate_host(cls, value):
        return str(ip_address(value.strip()))

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        return value.strip()


router = APIRouter(prefix="/api/hosts", dependencies=[Depends(get_current_user)])


@router.get("")
async def list_hosts(db: AsyncSession = Depends(get_db)):
    return [{"host": row.host, "name": row.name} for row in (await db.scalars(select(HostName))).all()]


@router.put("")
async def save_host(data: HostNameSpec, db: AsyncSession = Depends(get_db)):
    from sqlalchemy.dialects.sqlite import insert
    from sqlalchemy import delete
    if data.name:
        statement = insert(HostName).values(**data.model_dump())
        await db.execute(statement.on_conflict_do_update(index_elements=[HostName.host], set_={"name": data.name}))
    else:
        await db.execute(delete(HostName).where(HostName.host == data.host))
    await db.commit()
    return data.model_dump()
