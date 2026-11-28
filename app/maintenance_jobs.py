"""Persistent status for bounded operator maintenance jobs."""
import asyncio
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import DateTime, Index, JSON, String, delete, select, text, update
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, async_session
from app.deployment import admission_closed

TIMEOUT = 300
RETENTION = timedelta(hours=24)
_tasks: dict[str, asyncio.Task] = {}
logger = logging.getLogger(__name__)


class MaintenanceJob(Base):
    __tablename__ = "maintenance_jobs"
    __table_args__ = (Index("ix_maintenance_jobs_kind_started", "kind", "started_at"),)

    job_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16))
    state: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    result: Mapped[dict | list | int | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(String(256))


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _output(job):
    result = {"job_id": job.job_id, "state": job.state,
              "started_at": job.started_at.replace(tzinfo=timezone.utc).isoformat()}
    if job.finished_at is not None:
        result["finished_at"] = job.finished_at.replace(tzinfo=timezone.utc).isoformat()
    if job.state == "completed":
        result["result"] = job.result
    if job.error:
        result["error"] = job.error
    return result


async def status(kind, job_id=None):
    async with async_session() as db:
        query = select(MaintenanceJob).where(
            MaintenanceJob.kind == kind,
            (MaintenanceJob.finished_at.is_(None)) | (MaintenanceJob.finished_at > _now() - RETENTION),
        )
        if job_id is not None:
            query = query.where(MaintenanceJob.job_id == job_id)
        job = await db.scalar(query.order_by(MaintenanceJob.started_at.desc()).limit(1))
        if job is not None:
            return _output(job)
    if job_id is not None:
        raise HTTPException(404, "Операция не найдена или срок хранения результата истёк.")
    return {"state": "idle", "job_id": None}


async def _prune(db, now):
    await db.execute(delete(MaintenanceJob).where(MaintenanceJob.finished_at <= now - RETENTION))


async def recover():
    async with async_session() as db:
        now = _now()
        await db.execute(update(MaintenanceJob).where(MaintenanceJob.state == "running").values(
            state="interrupted", finished_at=now,
            error="Сервер перезапустился. Исход операции не подтверждён. Проверьте данные перед повтором.",
        ))
        await _prune(db, now)
        await db.commit()


async def _finish(job_ids, state, result=None, error=None):
    async with async_session() as db:
        await db.execute(update(MaintenanceJob).where(
            MaintenanceJob.job_id.in_(job_ids), MaintenanceJob.state == "running",
        ).values(state=state, result=result, error=error, finished_at=_now()))
        await db.commit()


async def _execute(job_id, action):
    try:
        async with asyncio.timeout(TIMEOUT):
            result = await action()
    except TimeoutError:
        await _finish([job_id], "failed", error="Превышено время операции (5 минут).")
    except Exception:
        await _finish([job_id], "failed", error="Не удалось завершить операцию. Проверьте настройки сети.")
    else:
        await _finish([job_id], "completed", result=result)


async def start(kind, action):
    async with async_session() as db:
        await db.execute(text("BEGIN IMMEDIATE"))
        existing = await db.scalar(select(MaintenanceJob.job_id).where(
            MaintenanceJob.kind == kind, MaintenanceJob.state == "running",
        ).limit(1))
        if existing is not None:
            raise HTTPException(409, "Операция уже выполняется. Дождитесь её завершения.")
        now = _now()
        await _prune(db, now)
        job = MaintenanceJob(job_id=uuid4().hex, kind=kind, state="running", started_at=now)
        db.add(job)
        await db.commit()
        task = asyncio.create_task(_execute(job.job_id, action))
        _tasks[job.job_id] = task

        def forget(done):
            _tasks.pop(job.job_id, None)
            if not done.cancelled() and done.exception() is not None:
                logger.error("Could not persist status of maintenance job %s", job.job_id)

        task.add_done_callback(forget)
        return _output(job)


async def stop():
    tasks = dict(_tasks)
    for task in tasks.values():
        task.cancel()
    await asyncio.gather(*tasks.values(), return_exceptions=True)
    if tasks and not admission_closed():
        await _finish(list(tasks), "cancelled", error="Операция остановлена. Проверьте данные перед повтором.")
