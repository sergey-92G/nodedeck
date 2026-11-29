"""Allowlisted MCP telemetry. Never serialize arguments, results or exceptions."""

from contextvars import ContextVar
from time import perf_counter
from uuid import uuid4

import structlog
import anyio
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from sqlalchemy import ForeignKey, JSON, Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base, async_session

request_context = ContextVar("mcp_log_context", default=None)
logger = structlog.wrap_logger(
    structlog.WriteLogger(),
    processors=[structlog.processors.TimeStamper(fmt="iso", utc=True),
                structlog.processors.JSONRenderer(ensure_ascii=False)],
)


class McpAuditDetail(Base):
    __tablename__ = "mcp_audit_details"
    audit_id: Mapped[int] = mapped_column(Integer, ForeignKey("mcp_audit.id", ondelete="CASCADE"), primary_key=True)
    details: Mapped[dict] = mapped_column(JSON)


FIELDS = {"request_id", "duration_ms", "http_status", "http_method", "rpc_method",
          "error_code", "required_scope", "target_id", "category", "actor_id", "route"}


def metadata(**values):
    context = request_context.get() or {}
    return {key: value for key, value in {**context, **values}.items()
            if key in FIELDS and value is not None}


def emit(operation, outcome, client_id=None, **details):
    # The logger is isolated from global configuration; no traceback/local capture.
    try:
        logger.info("mcp", operation=operation, outcome=outcome, client_id=client_id, **metadata(**details))
    except Exception:
        pass  # A broken stdout must not alter an already committed operation.


async def add_event(db, operation, outcome, client_id=None, **details):
    from app.mcp_access import McpAudit
    row = McpAudit(operation=operation, outcome=outcome, client_id=client_id)
    db.add(row)
    await db.flush()
    db.add(McpAuditDetail(audit_id=row.id, details=metadata(**details)))


async def record_event(operation, outcome, client_id=None, **details):
    emit(operation, outcome, client_id, **details)
    try:
        async with async_session() as db:
            await add_event(db, operation, outcome, client_id, **details)
            await db.commit()
    except Exception:
        emit("audit.write", "error", error_code="audit_unavailable", category="system")


def elapsed(started):
    return round((perf_counter() - started) * 1000, 2)


class McpAdminRoute(APIRoute):
    """Capture denied admin requests and all mutations, without reading their bodies."""
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def logged(request):
            started = perf_counter()
            context = {"request_id": str(uuid4()), "http_method": request.method, "route": self.path}
            marker = request_context.set(context)
            status = 500
            try:
                try:
                    response = await handler(request)
                except HTTPException as exc:
                    response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
                except RequestValidationError as exc:
                    from app.validation import request_validation_handler
                    response = await request_validation_handler(request, exc)
                except Exception:
                    # Never let SQL parameters or secret-bearing exceptions escape
                    # to the framework's traceback logger or debug response.
                    response = JSONResponse({"detail": "Не удалось выполнить операцию MCP"}, status_code=500)
                status = response.status_code
                response.headers["X-Request-ID"] = context["request_id"]
                response.headers["Cache-Control"] = "no-store"
                return response
            finally:
                try:
                    if request.method != "GET" or status >= 400:
                        with anyio.move_on_after(2, shield=True):
                            await record_event("admin.request", "error" if status >= 500 else "denied" if status >= 400 else "ok",
                                               category="admin", http_status=status, duration_ms=elapsed(started))
                finally:
                    request_context.reset(marker)
        return logged
