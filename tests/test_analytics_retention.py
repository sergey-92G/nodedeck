from datetime import datetime, timedelta, timezone

import asyncio
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.analytics import AvailabilitySpan, record_observation
from app.database import Base
from app.models import Service


@pytest.mark.parametrize("age_days", [1, 400])
def test_observation_retention_with_loaded_sqlite_dates(age_days):
    asyncio.run(check_observation_retention(age_days))


async def check_observation_retention(age_days):
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        now = datetime.now(timezone.utc)
        async with sessions() as db:
            service = Service(name="fixture", url="http://127.0.0.1", host="127.0.0.1", port=80, protocol="http")
            db.add(service)
            await db.flush()
            old = now - timedelta(days=age_days)
            db.add(AvailabilitySpan(service_id=service.id, endpoint=service.url,
                                    state="offline", started_at=old, observed_at=old, valid_until=old))
            await db.commit()
        async with sessions() as db:
            service = await db.scalar(select(Service))
            loaded = await db.scalar(select(AvailabilitySpan))
            assert loaded.valid_until.tzinfo is None
            await record_observation(db, service, True, now)
            await db.commit()
            spans = (await db.scalars(select(AvailabilitySpan).order_by(AvailabilitySpan.id))).all()
            assert len(spans) == (1 if age_days > 366 else 2)
            assert spans[-1].state == "online"
    finally:
        await engine.dispose()
