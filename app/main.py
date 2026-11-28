from app import oidc_auth
from app.scan_activity import activities, current_activity
import asyncio
import ipaddress
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from app.port_catalog import PortProfile
from fastapi.exceptions import RequestValidationError
from app.validation import request_validation_handler
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    AUTH_COOKIE_NAME,
    clear_auth_cookie,
    create_access_token,
    get_current_user,
    hash_password,
    login_client_key,
    login_lockout_seconds,
    register_failed_login,
    reset_login_attempts,
    set_auth_cookie,
    verify_password,
)
from app.config import BASE_DIR, BUILD_DATE, DATA_DIR, REPOSITORY_URL, LOCAL_IMAGE, VERSION, WHATS_NEW, settings
from app.discovery_runtime import set_app_discovery_enabled, set_app_discovery_policy
from app.discovery_policy import policy_env_locked
from app.runtime_options import RuntimeOptions, apply_options, effective_options
from app.updates import SOCKET_PATH, manager_request, manager_download
from app.deployment import admission_closed, schema_initialization
from app.database import Base, async_session, engine, get_db
from app.group_hierarchy import has_group_cycle
from app.enrich import enrich_all_services, enrich_mac_addresses, enrich_service_icons, should_auto_wol
from app.health import (
    check_all_services,
    availability,
    effective_stale_remove_days,
    health_check_in_progress,
    purge_stale_services,
)
from app.branding import PRODUCT_NAME, PROJECT_AUTHOR_NAME, PROJECT_AUTHOR_URL
from app.models import Device, DEFAULT_ABOUT_PROJECT, ApiKey, AppSettings, Note, ScanJob, ScanParameters, ScanFinding, Service, User
from app.vault import decrypt_secret, encrypt_secret
from app.service_endpoints import pick_endpoint_service
from app.url_utils import normalize_endpoint_url, sanitize_service_url
from app.scanner import (
    expand_cidrs_for_safe_mode,
    validate_manual_scan_cidrs,
    DiscoveredService,
    ScanError,
    _fallback_service_name,
    build_local_host_service,
    compute_manual_scan_timeout,
    count_hosts_in_cidrs,
    format_cidr_list,
    get_default_gateway,
    get_detected_cidrs,
    get_local_ip,
    get_local_network,
    icmp_ping_available,
    is_http_error_name,
    is_likely_docker_bridge,
    normalize_scan_cidr_list,
    probe_single_host_port,
    resolve_manual_scan_ports,
    resolve_scan_cidrs,
    parse_host_scan_ports,
    scan_networks,
    suggest_service_identity,
)
from app.arp_scan import lookup_mac_for_ip, scan_arp_network
from app.passive_discovery import (
    get_passive_discovery_status,
    run_passive_discovery_cycle,
    start_passive_discovery_scheduler,
    stop_passive_discovery_scheduler,
)
from app.scheduled_discovery import (
    get_scheduled_discovery_status,
    start_scheduled_discovery_scheduler,
    stop_scheduled_discovery_scheduler,
)
from app.discovery_pipeline import (
    get_discovery_pipeline_status,
    run_discovery_cycle,
    run_scheduled_full_scan,
    start_discovery_scheduler,
    stop_discovery_scheduler,
)
from app import maintenance_jobs
from app.wol import normalize_mac
from app.devices import router as devices_router, recover_actions, stop_actions, tasks as device_tasks, monitor_devices
from app.device_schemas import DeviceSpec
from app.discovery_import import import_discovery_hosts
from app.schemas import (
    BACKUP_FORMAT,
    BACKUP_FORMAT_VERSION,
    AppSettingsOut,
    AppSettingsUpdate,
    SettingsBackupApiKey,
    SettingsBackupNote,
    SettingsBackupOut,
    SettingsBackupService,
    SettingsImportRequest,
    ArpDeviceOut,
    ArpLookupOut,
    ArpScanRequest,
    DiscoveryImportRequest,
    DiscoveryImportResult,
    LoginRequest,
    SetupRequest,
    PasswordChangeRequest,
    NetworkDiagnostics,
    NetworkInfo,
    NoteCreate,
    NoteOut,
    NoteUpdate,
    ProbeRequest,
    ProbeResponse,
    ScanRequest,
    ScanStatus,
    ScanActivity,
    ServiceCreate,
    ServiceIdentifyRequest,
    IconUploadResponse,
    ServiceIdentifyResponse,
    ServiceIdentifySuggestion,
    ServiceOut,
    HealthCheckRequest,
    EnrichRequest,
    ServiceUpdate,
    Token,
    UpdateApplyOut,
    UpdateApplyIn,
    UpdateCheckOut,
    UserMe,
)

scan_tasks: dict[int, asyncio.Task] = {}
health_task: asyncio.Task | None = None
logger = logging.getLogger("netdash")

UPLOADS_DIR = DATA_DIR / "uploads"
ICONS_DIR = UPLOADS_DIR / "icons"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
ICONS_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_IMAGE_TYPES = {
    "image/png": ".png",
    "image/svg+xml": ".svg",
    "image/webp": ".webp",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
}
IMAGE_EXT_BY_SUFFIX = {".png", ".svg", ".webp", ".jpg", ".jpeg", ".gif"}
ALLOWED_ICON_TYPES = {k: v for k, v in ALLOWED_IMAGE_TYPES.items() if k != "image/gif"}
ICON_EXT_BY_SUFFIX = IMAGE_EXT_BY_SUFFIX - {".gif"}
MAX_LOGO_SIZE = 2 * 1024 * 1024
MAX_ICON_SIZE = 2 * 1024 * 1024

PHASE_LABELS = {
    "ping": "Обнаружение доступных устройств",
    "ports": "Сканирование портов",
    "identify": "Распознавание сервисов",
}


def _sanitize_custom_css(css: str | None) -> str | None:
    if not css:
        return None
    cleaned = re.sub(r"(?is)<\s*script[^>]*>.*?<\s*/\s*script\s*>", "", css)
    cleaned = re.sub(r"(?is)@import\s+[^;]+;?", "", cleaned)
    cleaned = re.sub(r"(?i)javascript\s*:", "", cleaned)
    cleaned = re.sub(r"(?i)expression\s*\(", "", cleaned)
    return cleaned.strip() or None


async def _get_or_create_settings(db: AsyncSession) -> AppSettings:
    result = await db.execute(select(AppSettings).limit(1))
    app_settings = result.scalar_one_or_none()
    if app_settings is None:
        scan_default = normalize_scan_cidr_list(settings.scan_cidr) if settings.scan_cidr else None
        app_settings = AppSettings(
            about_project=DEFAULT_ABOUT_PROJECT,
            scan_cidr_default=scan_default,
            stale_remove_days=max(0, settings.stale_remove_days),
        )
        db.add(app_settings)
        await db.commit()
        await db.refresh(app_settings)
    else:
        changed = False
        if not app_settings.about_project:
            app_settings.about_project = DEFAULT_ABOUT_PROJECT
            changed = True
        if not app_settings.scan_cidr_default and settings.scan_cidr:
            app_settings.scan_cidr_default = normalize_scan_cidr_list(settings.scan_cidr)
            changed = True
        if changed:
            await db.commit()
            await db.refresh(app_settings)
    _sync_discovery_runtime_from_db(app_settings)
    return app_settings


def _sync_discovery_runtime_from_db(app_settings: AppSettings) -> None:
    apply_options({key: value for key, value in (app_settings.runtime_options or {}).items()
                   if key in RuntimeOptions.model_fields})
    set_app_discovery_enabled(app_settings.discovery_enabled)
    set_app_discovery_policy(app_settings.discovery_policy)


# Exact former defaults can still arrive from an older database or backup.
_PREVIOUS_BRANDING_DEFAULTS = {
    "title": (("NetDash", "LanSvod"), PRODUCT_NAME),
    "author_name": (("NetDash",), PROJECT_AUTHOR_NAME),
    "author_url": (("https://github.com/sergey-92G/netdash",), PROJECT_AUTHOR_URL),
    "about_project": (
        tuple(DEFAULT_ABOUT_PROJECT.replace(PRODUCT_NAME, name, 1) for name in ("NetDash", "LanSvod")),
        DEFAULT_ABOUT_PROJECT,
    ),
}


def _settings_to_out(app_settings: AppSettings) -> AppSettingsOut:
    out = AppSettingsOut.model_validate(app_settings)
    policy = settings.effective_discovery_policy
    branding_updates = {
        field: current
        for field, (previous_values, current) in _PREVIOUS_BRANDING_DEFAULTS.items()
        if getattr(out, field) in previous_values
    }
    return out.model_copy(
        update={
            **branding_updates,
            "runtime_options": effective_options(),
            "discovery_policy_env_locked": policy_env_locked(),
            "discovery_env_locked": settings.discovery_env_locked,
            "discovery_effective": settings.effective_discovery_enabled,
            "discovery_policy_effective": policy,
        }
    )


async def _apply_discovery_schedulers() -> None:
    """Start/stop background discovery after a runtime settings change (no restart)."""
    await stop_discovery_scheduler()
    await stop_passive_discovery_scheduler()
    await stop_scheduled_discovery_scheduler()
    if not settings.effective_discovery_enabled:
        return
    policy = settings.effective_discovery_policy
    if policy == "adaptive":
        start_discovery_scheduler()
    elif policy == "passive":
        start_passive_discovery_scheduler()
    elif policy == "scheduled":
        start_scheduled_discovery_scheduler()


async def _ensure_local_host_service() -> None:
    """Register this machine as a device card even when ping-to-self fails on Windows."""
    item = build_local_host_service()
    await _upsert_service(item)
    async with async_session() as db:
        result = await db.execute(select(Service).where(Service.protocol == "host"))
        changed = False
        for svc in result.scalars():
            if svc.url.startswith("host://"):
                svc.url = "#"
                changed = True
        if changed:
            await db.commit()


async def _sanitize_stored_urls() -> None:
    """Fix URLs corrupted with Python bytes repr (e.g. ?b'next=%2F')."""
    async with async_session() as db:
        result = await db.execute(select(Service))
        changed = False
        for svc in result.scalars().all():
            clean = sanitize_service_url(svc.url)
            if clean and svc.url != clean:
                svc.url = clean
                changed = True
        if changed:
            await db.commit()


async def _admin_ready(db: AsyncSession) -> bool:
    """An existing account closes first-run setup regardless of its username."""
    return bool(await db.scalar(select(User.id).limit(1)))



async def _maybe_reset_admin_password(db: AsyncSession) -> None:
    """One-time homelab recovery: NETDASH_RESET_ADMIN_PASSWORD on next start (remove env after)."""
    new_password = (settings.reset_admin_password or "").strip()
    if not new_password:
        return
    result = await db.execute(select(User).where(User.username == settings.default_admin_user))
    user = result.scalar_one_or_none()
    if user is None:
        logger.warning(
            "NETDASH_RESET_ADMIN_PASSWORD set but user %r not found — skipping",
            settings.default_admin_user,
        )
        return
    user.password_hash = hash_password(new_password)
    await db.commit()
    logger.warning(
        "Admin password reset for %r via NETDASH_RESET_ADMIN_PASSWORD — remove env var after login",
        settings.default_admin_user,
    )


async def _maybe_seed_demo(db: AsyncSession) -> None:
    """Seed example services on a fresh DB when NETDASH_SEED_DEMO=true (opt-in)."""
    if not settings.seed_demo:
        return
    result = await db.execute(select(func.count()).select_from(Service))
    if (result.scalar_one() or 0) > 0:
        return
    try:
        from scripts.seed_demo_data import DEMO_KEYS, DEMO_NOTES, DEMO_SERVICES
    except Exception:
        logger.warning("NETDASH_SEED_DEMO set but demo data could not be imported")
        return
    for svc in DEMO_SERVICES:
        db.add(Service(**svc))
    for key in DEMO_KEYS:
        secret = key["secret"]
        db.add(
            ApiKey(
                name=key["name"],
                secret_encrypted=encrypt_secret(secret),
                secret_hint=secret[-4:] if len(secret) > 4 else "",
                service=key["service"],
                username=key.get("username"),
                notes=key.get("notes"),
                pinned=key.get("pinned", False),
            )
        )
    for note in DEMO_NOTES:
        db.add(Note(**note))
    await db.commit()
    logger.info(
        "Seeded %s demo services (NETDASH_SEED_DEMO) — remove with scripts/cleanup_demo_data.py --apply",
        len(DEMO_SERVICES),
    )


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        from app.schema_cleanup import remove_legacy_integration
        await conn.run_sync(remove_legacy_integration)

    async with async_session() as db:
        from app.mcp_access import migrate_client_cards, migrate_client_credentials
        await migrate_client_cards(db)
        await migrate_client_credentials(db)
        await db.commit()
        await _maybe_reset_admin_password(db)
        await _get_or_create_settings(db)
        await _maybe_seed_demo(db)

    await _ensure_local_host_service()
    await _sanitize_stored_urls()
    await _cancel_stale_scan_jobs()


async def _deferred_startup_enrich():
    """MAC/icon enrichment can ping 100+ hosts — run after portal is up."""
    if not settings.effective_startup_enrich_enabled:
        logger.info("Startup enrich skipped (NETDASH_STARTUP_ENRICH_ENABLED=false or discovery off)")
        return
    await asyncio.sleep(5)
    try:
        mac_count = await enrich_mac_addresses()
        svc_count = await enrich_all_services()
        icon_count = await enrich_service_icons(limit=150)
        logger.info(
            "Startup enrich completed (%s MAC, %s metadata, %s icons)",
            mac_count,
            svc_count,
            icon_count,
        )
    except Exception:
        logger.exception("Startup enrich failed")


async def _cancel_stale_scan_jobs() -> None:
    """Mark in-flight scan jobs failed after container restart (in-memory tasks are gone)."""
    async with async_session() as db:
        result = await db.execute(select(ScanJob).where(ScanJob.status.in_(["running", "pending"])))
        jobs = result.scalars().all()
        if not jobs:
            return
        now = datetime.now(timezone.utc)
        for job in jobs:
            job.status = "failed"
            job.error_message = "Сканирование прервано перезапуском контейнера. Запустите его снова."
            job.finished_at = now
        await db.commit()
        logger.info("Marked %s stale scan job(s) as failed after restart", len(jobs))


def _scan_in_progress() -> bool:
    return any(not t.done() for t in scan_tasks.values())


async def _health_check_loop():
    interval = 60
    first_pass = True
    defer_secs = settings.effective_startup_health_defer_seconds if settings.effective_startup_health_defer else 0
    if defer_secs:
        logger.info("Startup health check deferred %ss (background)", defer_secs)
        await asyncio.sleep(defer_secs)
    while True:
        try:
            async with async_session() as db:
                settings_row = await _get_or_create_settings(db)
                interval = max(15, min(900, settings_row.health_check_interval or 60))
                enabled = settings_row.health_check_enabled
                stale_days = effective_stale_remove_days(settings_row.stale_remove_days or 0)
            if enabled:
                async with async_session() as db:
                    count = await check_all_services(db)
                    if first_pass and defer_secs:
                        logger.info(
                            "Startup health check completed for %s services (after %ss)",
                            count,
                            defer_secs,
                        )
                    else:
                        logger.info("Health check completed for %s services", count)
            if stale_days > 0 and not _scan_in_progress():
                async with async_session() as db:
                    removed = await purge_stale_services(db, stale_days)
                    if removed:
                        logger.info("Stale service purge removed %s entries", removed)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Health check loop error")
            interval = 60
        first_pass = False
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global health_task
    boot_t0 = time.monotonic()
    app.state.startup_ready = False
    app.state.maintenance_ready = False
    # Only synchronous startup schema work may write before admission. Background
    # tasks are created after this context is reset, so they cannot inherit it.
    schema_token = schema_initialization.set(True)
    try:
        await init_db()
    finally:
        schema_initialization.reset(schema_token)
    app.state.startup_ready = True
    background_tasks = []
    async def start_background():
        global health_task
        while admission_closed():
            await asyncio.sleep(0.25)
        await maintenance_jobs.recover()
        app.state.maintenance_ready = True
        await recover_actions()
        background_tasks.extend([asyncio.create_task(monitor_devices()),
                                 asyncio.create_task(_deferred_startup_enrich())])
        logger.info("Database ready in %.1fs", time.monotonic() - boot_t0)
        health_task = asyncio.create_task(_health_check_loop())
        if settings.adaptive_discovery_enabled:
            start_discovery_scheduler()
        elif settings.scheduled_discovery_enabled:
            start_scheduled_discovery_scheduler()
        elif settings.passive_discovery_enabled:
            start_passive_discovery_scheduler()
    startup_task = asyncio.create_task(start_background())
    def startup_finished(task):
        if not task.cancelled() and task.exception() is not None:
            app.state.startup_ready = False
            logger.error("Background startup failed", exc_info=task.exception())
    startup_task.add_done_callback(startup_finished)
    if not admission_closed():
        await startup_task
    async with mcp_server.session_manager.run():
        from app.mcp_logging import record_event
        if not admission_closed() and app.state.startup_ready:
            await record_event("server.start", "ok", category="system")
        try:
            yield
        finally:
            if not admission_closed() and app.state.startup_ready:
                await record_event("server.stop", "ok", category="system")
    startup_task.cancel()
    for task in background_tasks:
        task.cancel()
    await asyncio.gather(startup_task, *background_tasks, return_exceptions=True)
    await stop_actions()
    await stop_discovery_scheduler()
    await stop_passive_discovery_scheduler()
    await stop_scheduled_discovery_scheduler()
    if health_task:
        health_task.cancel()
        try:
            await health_task
        except asyncio.CancelledError:
            pass
    if manual_health_task and not manual_health_task.done():
        manual_health_task.cancel()
        await asyncio.gather(manual_health_task, return_exceptions=True)
    await maintenance_jobs.stop()
    pending_scans = list(scan_tasks.values())
    for task in pending_scans:
        if not task.cancelling():
            task.cancel()
    await asyncio.gather(*pending_scans, return_exceptions=True)


app = FastAPI(
    title=PRODUCT_NAME,
    description="Панель управления сетью с автоматическим обнаружением сервисов",
    lifespan=lifespan,
    # Swagger/OpenAPI off by default — avoid API-schema disclosure on host network.
    docs_url="/docs" if settings.docs_enabled else None,
    redoc_url="/redoc" if settings.docs_enabled else None,
    openapi_url="/openapi.json" if settings.docs_enabled else None,
)

@app.middleware("http")
async def deployment_gate(request: Request, call_next):
    if (admission_closed() or not getattr(app.state, 'startup_ready', True)) and request.url.path != "/api/health":
        return JSONResponse({"detail": "Приложение обновляется"}, status_code=503, headers={"Retry-After": "30"})
    response = await call_next(request)
    # Authenticated API responses can contain credentials or private metadata.
    # Cover success, validation errors and denied requests consistently.
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response

app.add_middleware(oidc_auth.PortalSessionMiddleware)
app.include_router(oidc_auth.router)
logging.getLogger("uvicorn.access").addFilter(oidc_auth.RedactCallback())

app.include_router(devices_router)
from app.service_groups import router as service_groups_router, GroupMember, ServiceGroup, GroupSpec, GroupParent
app.include_router(service_groups_router)
from app.hosts import router as hosts_router, HostName
app.include_router(hosts_router)
from app.vault_records import router as vault_router, CredentialLink, CredentialDetails, CredentialPublicKey, CredentialInput, save_key
app.include_router(vault_router)
from app.mcp_access import router as mcp_admin_router
from app.mcp_server import server as mcp_server, endpoint as mcp_endpoint
app.include_router(mcp_admin_router)
app.mount("/mcp", mcp_endpoint)
from app.transfer import router as transfer_router
app.include_router(transfer_router)
from app.analytics import router as analytics_router
from app.browser_access import router as browser_router
app.include_router(analytics_router)
app.include_router(browser_router)
app.add_exception_handler(RequestValidationError, request_validation_handler)

app.mount("/static", StaticFiles(directory=BASE_DIR / "app" / "static"), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")

@app.get("/")
async def index():
    return FileResponse(
        UI_DIR / "index.html",
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


UI_DIR = BASE_DIR / "ui-prototype" / "dist"
app.mount("/ui", StaticFiles(directory=str(UI_DIR), check_dir=False, html=True), name="ui")


@app.get("/api/scan/port-catalog")
async def port_catalog(_: User = Depends(get_current_user)):
    from app.port_catalog import profiles, default_profiles
    return {"profiles": profiles(), "defaults": default_profiles(), "transport": "tcp"}


@app.get("/api/settings/schema")
async def settings_schema(_: User = Depends(get_current_user)):
    return {"settings": AppSettingsUpdate.model_json_schema(), "runtime": RuntimeOptions.model_json_schema(),
            "scan_disabled": settings.scan_disabled}


def _watchtower_poll_hours() -> int | None:
    return None


@app.get("/api/health")
async def health(db: AsyncSession = Depends(get_db)):
    if admission_closed():
        await db.execute(text('SELECT 1'))
        return {"ok": True, "version": VERSION, "admission_closed": True}
    if not getattr(app.state, 'startup_ready', True):
        return JSONResponse({"ok": False, "detail": "Инициализация приложения"}, status_code=503)
    app_settings = await _get_or_create_settings(db)
    return {
        "ok": True,
        "version": VERSION,
        "whats_new": WHATS_NEW,
        "build_date": BUILD_DATE or None,
        "repository_url": REPOSITORY_URL,
        "github": REPOSITORY_URL,
        "image": LOCAL_IMAGE,
        "update_apply_available": SOCKET_PATH.is_socket(),
        "watchtower_enabled": False,
        "watchtower_poll_hours": _watchtower_poll_hours(),
        "admin_ready": await _admin_ready(db),
        "admin_user": settings.default_admin_user,
        "secret_key_configured": settings.secret_key_configured,
        "secret_key_stable": settings.secret_key_stable,
        "scan_safe_mode": settings.scan_safe_mode,
        "scan_disabled": settings.scan_disabled,
        "scan_port_profile": settings.scan_port_profile,
        "startup_health_defer": settings.effective_startup_health_defer,
        "startup_health_defer_seconds": settings.effective_startup_health_defer_seconds,
        "discovery_startup_delay": settings.effective_discovery_startup_delay,
        "discovery_enabled": settings.effective_discovery_enabled,
        "discovery_env_locked": settings.discovery_env_locked,
        "startup_enrich_enabled": settings.effective_startup_enrich_enabled,
        "weak_dual_chunk": settings.weak_dual_chunk,
        "discovery_policy": settings.effective_discovery_policy,
        "discovery_schedule": settings.discovery_schedule,
        "passive_interval": settings.passive_interval,
        "resource_profile": settings.resource_profile,
        "scan_safe_min_prefix": settings.scan_safe_min_prefix,
        "scan_max_hosts": settings.effective_scan_max_hosts,
        "scan_chunk_size": settings.effective_scan_batch_size,
        "auto_discovery_all_ports": settings.auto_discovery_all_ports,
        "auto_discovery_always_chunk": settings.auto_discovery_always_chunk,
        "manual_scan_allow_full_cidr": settings.manual_scan_allow_full_cidr,
        "manual_scan_max_hosts": settings.effective_manual_scan_max_hosts,
        "manual_scan_warn_prefix": settings.manual_scan_warn_prefix,
        "discovery_last_import_at": app_settings.discovery_last_import_at,
        "discovery_last_import_source": app_settings.discovery_last_import_source,
        "discovery_last_import_hosts": app_settings.discovery_last_import_hosts,
        "adaptive_discovery": get_discovery_pipeline_status() if settings.adaptive_discovery_enabled else None,
        "passive_discovery": get_passive_discovery_status() if settings.passive_discovery_enabled else None,
        "scheduled_discovery": get_scheduled_discovery_status() if settings.scheduled_discovery_enabled else None,
    }


@app.get("/api/updates/check", response_model=UpdateCheckOut)
async def check_updates(_: User = Depends(get_current_user)):
    try:
        return dict(current_version=VERSION, **await manager_request('check'))
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@app.get('/api/updates/status')
async def update_status(_: User = Depends(get_current_user)):
    try:
        return await manager_request('status')
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


@app.put('/api/updates/automation')
async def update_automation(payload: dict, _: User = Depends(get_current_user)):
    try:
        return await manager_request('configure', settings=payload)
    except RuntimeError as error:
        raise HTTPException(409, str(error)) from error


@app.get('/api/updates/backups')
async def update_backups(_: User = Depends(get_current_user)):
    try:
        return await manager_request('backups')
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from error


@app.post('/api/updates/backups')
async def create_update_backup(_: User = Depends(get_current_user)):
    try:
        return await manager_request('backup')
    except RuntimeError as error:
        raise HTTPException(409, str(error)) from error


@app.get('/api/updates/backups/{name}')
async def download_update_backup(name: str, _: User = Depends(get_current_user)):
    if not re.fullmatch(r'[A-Za-z0-9-]+\.tar\.gz', name):
        raise HTTPException(400, 'Некорректное имя архива')
    try:
        size, chunks = await manager_download(name)
        return StreamingResponse(chunks, media_type='application/gzip', headers={
            'Content-Length': str(size), 'Content-Disposition': f'attachment; filename="{name}"',
            'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
    except RuntimeError as error:
        raise HTTPException(409, str(error)) from error


@app.post("/api/updates/apply", response_model=UpdateApplyOut)
async def apply_update(payload: UpdateApplyIn, _: User = Depends(get_current_user)):
    if not payload.backup:
        raise HTTPException(status_code=400, detail="Подтвердите создание резервной копии")
    try:
        return await manager_request('update', commit=payload.commit)
    except RuntimeError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.get("/api/auth/setup")
async def setup_status(db: AsyncSession = Depends(get_db)):
    if await _admin_ready(db):
        return {"setup_required": False}
    return {"setup_required": True, "detected_cidrs": get_detected_cidrs()}


@app.post("/api/auth/setup", response_model=Token, status_code=201)
async def setup_account(
    data: SetupRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    # SQLite serializes the check and insert across processes and connections.
    await db.execute(text("BEGIN IMMEDIATE"))
    try:
        if await _admin_ready(db):
            raise HTTPException(status_code=409, detail="Первоначальная настройка уже завершена")
        user = User(username=data.username, password_hash=hash_password(data.password))
        db.add(user)
        app_settings = await db.scalar(select(AppSettings).limit(1))
        if app_settings is None:
            app_settings = AppSettings()
            db.add(app_settings)
        app_settings.admin_password_user_set = True
        app_settings.scan_cidr_default = data.scan_cidr
        app_settings.discovery_policy = "on_demand"
        app_settings.discovery_enabled = False
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    _sync_discovery_runtime_from_db(app_settings)
    access_token = create_access_token(user.username)
    set_auth_cookie(response, request, access_token, username=user.username)
    return Token(access_token=access_token)


@app.post("/api/auth/login", response_model=Token)
async def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    username = (data.username or "").strip()
    key = login_client_key(request, username)
    locked = login_lockout_seconds(key)
    if locked:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Слишком много неудачных попыток входа. Повторите через {locked} с.",
            headers={"Retry-After": str(locked)},
        )
    result = await db.execute(select(User).where(func.lower(User.username) == username.lower()))
    user = result.scalar_one_or_none()
    if not username or not user or not verify_password(data.password, user.password_hash):
        register_failed_login(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Неверное имя пользователя или пароль")
    reset_login_attempts(key)
    access_token = create_access_token(user.username)
    set_auth_cookie(response, request, access_token, username=user.username)
    return Token(access_token=access_token)


@app.post("/api/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    await oidc_auth.cancel_user_flows(request, db)
    response.status_code = status.HTTP_204_NO_CONTENT
    clear_auth_cookie(response, request)
    response.delete_cookie(oidc_auth.COOKIE, path=oidc_auth.PREFIX, secure=True, httponly=True, samesite="lax")
    return response


@app.get("/api/auth/me", response_model=UserMe)
async def auth_me(request: Request, response: Response, user: User = Depends(get_current_user)):
    access_token = create_access_token(user.username)
    set_auth_cookie(response, request, access_token, username=user.username)
    had_cookie = bool(request.cookies.get(AUTH_COOKIE_NAME))
    had_bearer = (request.headers.get("Authorization") or "").lower().startswith("bearer ")
    client = request.client.host if request.client else "?"
    logger.info(
        "GET /api/auth/me OK user=%s client=%s cookie=%s bearer=%s",
        user.username,
        client,
        had_cookie,
        had_bearer,
    )
    return UserMe(username=user.username, access_token=access_token)


@app.patch("/api/auth/password", status_code=status.HTTP_204_NO_CONTENT)
async def change_password(
    data: PasswordChangeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not verify_password(data.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Неверный текущий пароль")
    user.password_hash = hash_password(data.new_password)
    # Mark password as user-managed so env sync won't revert it on the next restart.
    app_settings = await _get_or_create_settings(db)
    app_settings.admin_password_user_set = True
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/network", response_model=NetworkInfo)
async def network_info(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if settings.demo_mode:
        return NetworkInfo(
            local_network="10.0.0.0/24",
            local_ip="10.0.0.5",
            docker_bridge=False,
            scan_cidr_configured=True,
            ping_available=True,
            scan_safe_mode=settings.scan_safe_mode,
            resource_profile=settings.resource_profile,
            detected_cidrs=["10.0.0.0/24", "10.0.0.0/28"],
            env_scan_cidr=None,
            scan_safe_min_prefix=settings.scan_safe_min_prefix,
            scan_max_hosts=settings.effective_scan_max_hosts,
            scan_chunk_size=settings.effective_scan_batch_size,
            manual_scan_allow_full_cidr=settings.manual_scan_allow_full_cidr,
            manual_scan_max_hosts=settings.effective_manual_scan_max_hosts,
            manual_scan_warn_prefix=settings.manual_scan_warn_prefix,
        )
    app_settings = await _get_or_create_settings(db)
    ping_ok = await icmp_ping_available()
    env_cidr = settings.scan_cidr.strip() if settings.scan_cidr else None
    adaptive = get_discovery_pipeline_status() if settings.adaptive_discovery_enabled else None
    passive = get_passive_discovery_status() if settings.passive_discovery_enabled else None
    scheduled = get_scheduled_discovery_status() if settings.scheduled_discovery_enabled else None
    auto_status = adaptive or passive or scheduled
    return NetworkInfo(
        local_network=get_local_network(),
        local_ip=get_local_ip(),
        docker_bridge=is_likely_docker_bridge(),
        scan_cidr_configured=bool(env_cidr or app_settings.scan_cidr_default),
        ping_available=ping_ok,
        scan_safe_mode=settings.scan_safe_mode,
        scan_disabled=settings.scan_disabled,
        scan_port_profile=settings.scan_port_profile,
        discovery_enabled=settings.effective_discovery_enabled,
        discovery_policy=settings.effective_discovery_policy,
        resource_profile=settings.resource_profile,
        detected_cidrs=get_detected_cidrs(app_settings.scan_cidr_default),
        env_scan_cidr=env_cidr,
        scan_safe_min_prefix=settings.scan_safe_min_prefix,
        scan_max_hosts=settings.effective_scan_max_hosts,
        scan_chunk_size=settings.effective_scan_batch_size,
        manual_scan_allow_full_cidr=settings.manual_scan_allow_full_cidr,
        manual_scan_max_hosts=settings.effective_manual_scan_max_hosts,
        manual_scan_warn_prefix=settings.manual_scan_warn_prefix,
        auto_discovery_all_ports=settings.auto_discovery_all_ports,
        discovery_last_import_at=app_settings.discovery_last_import_at,
        discovery_last_import_source=app_settings.discovery_last_import_source,
        discovery_last_import_hosts=app_settings.discovery_last_import_hosts,
        discovery_profile=(adaptive or {}).get("profile") if adaptive else None,
        discovery_status_line=(auto_status or {}).get("last_status_line"),
        discovery_current_tier=(auto_status or {}).get("current_tier"),
        discovery_interval_sec=(auto_status or {}).get("interval_sec"),
        discovery_chunk_index=(adaptive or {}).get("chunk_index"),
        discovery_chunk_index_secondary=(adaptive or {}).get("chunk_index_secondary"),
        discovery_chunk_total=(adaptive or {}).get("chunk_total"),
        discovery_services_found=((adaptive or {}).get("last_tiers") or {}).get("services"),
        discovery_method=(adaptive or {}).get("discovery_method"),
        arp_last_cycle_at=(auto_status or {}).get("last_cycle_at"),
        arp_last_cycle_hosts=(auto_status or {}).get("last_cycle_hosts"),
    )


async def _build_network_diagnostics(db: AsyncSession) -> NetworkDiagnostics:
    app_settings = await _get_or_create_settings(db)
    ping_ok = await icmp_ping_available()
    docker_br = is_likely_docker_bridge()
    try:
        resolved = resolve_scan_cidrs(None, app_settings.scan_cidr_default)
    except ValueError:
        resolved = []
    env_cidr = settings.scan_cidr.strip() if settings.scan_cidr else None
    settings_cidr = app_settings.scan_cidr_default or None
    scan_ready = not settings.scan_disabled and bool(resolved) and (not docker_br or bool(env_cidr or settings_cidr))
    hints: list[str] = []
    policy = settings.effective_discovery_policy
    if policy == "on_demand":
        hints.append(
            "Обнаружение по запросу: запустите сканирование на странице «Сеть». Фоновые TCP-проверки отключены."
        )
    elif policy == "off":
        hints.append("Обнаружение отключено. Добавьте сервисы вручную или запустите сканирование.")
    elif settings.scheduled_discovery_enabled:
        sched = get_scheduled_discovery_status()
        if sched.get("last_status_line"):
            hints.append(f"Обнаружение по расписанию — {sched['last_status_line']}")
        elif sched.get("next_run_at"):
            hints.append(f"Обнаружение по расписанию — следующий запуск: {sched['next_run_at']}")
        else:
            hints.append("Обнаружение по расписанию: ожидается первый запуск.")
    elif settings.passive_discovery_enabled:
        passive = get_passive_discovery_status()
        if passive.get("last_status_line"):
            hints.append(passive["last_status_line"])
        else:
            hints.append("Пассивное обнаружение: выполняется первое чтение таблицы ARP.")
    elif settings.adaptive_discovery_enabled:
        disc = get_discovery_pipeline_status()
        line = disc.get("last_status_line")
        if line:
            hints.append(f"TCP-обнаружение — {line}")
        elif disc.get("current_tier"):
            hints.append(
                f"Выполняется TCP-сканирование (уровень: {disc.get('current_tier')}, профиль: {disc.get('profile')})."
            )
        else:
            hints.append(
                "TCP-обнаружение: выполняется первый цикл. Задайте CIDR в настройках сканирования. "
                "Требуется network_mode: host."
            )
    elif settings.scan_disabled:
        hints.append(
            "Локальное сканирование отключено. Можно использовать удалённый агент (deploy/agent) на другом узле локальной сети."
        )
    elif docker_br:
        hints.append(
            "Контейнер находится в сети Docker (bridge). Задайте NETDASH_SCAN_CIDR или CIDR в настройках сканирования."
        )
    if not ping_ok:
        hints.append("Проверка по ICMP недоступна. Для обнаружения будут использованы TCP-проверки.")
    if not resolved:
        hints.append("Не задан CIDR. Укажите NETDASH_SCAN_CIDR в Compose или подсети по умолчанию в настройках.")
    elif scan_ready:
        hints.append("Всё готово: запустите сканирование на странице «Сеть».")
    return NetworkDiagnostics(
        local_network=get_local_network(),
        local_ip=get_local_ip(),
        docker_bridge=docker_br,
        ping_available=ping_ok,
        scan_cidr_env=env_cidr,
        scan_cidr_settings=settings_cidr,
        resolved_cidrs=resolved,
        scan_ready=scan_ready,
        hint=" ".join(hints),
    )


@app.post("/api/network/scan-test", response_model=NetworkDiagnostics)
async def network_scan_test(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    diag = await _build_network_diagnostics(db)
    logger.info(
        "POST /api/network/scan-test user=%s ping=%s docker_bridge=%s cidr_env=%s resolved=%s ready=%s",
        user.username,
        diag.ping_available,
        diag.docker_bridge,
        diag.scan_cidr_env,
        diag.resolved_cidrs,
        diag.scan_ready,
    )
    return diag


@app.get("/api/settings", response_model=AppSettingsOut)
async def get_settings(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    app_settings = await _get_or_create_settings(db)
    return _settings_to_out(app_settings)


@app.put("/api/scan/port-catalog/{key}")
async def save_port_profile(key: str, profile: PortProfile, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    await db.execute(text("BEGIN IMMEDIATE"))
    current = await _get_or_create_settings(db)
    catalog = dict((current.runtime_options or {}).get("scan_port_catalog", {}))
    catalog[key] = profile.model_dump()
    try:
        patch = AppSettingsUpdate(runtime_options={"scan_port_catalog": catalog})
    except ValueError as exc:
        raise HTTPException(422, "Недопустимый справочник портов") from exc
    await update_settings(patch, db, user)
    return await port_catalog(user)


@app.patch("/api/settings", response_model=AppSettingsOut)
async def update_settings(
    data: AppSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    app_settings = await _get_or_create_settings(db)
    updates = data.model_dump(exclude_unset=True)
    if any(k in updates for k in ("runtime_options", "discovery_policy", "discovery_enabled", "scan_cidr_default")):
        if _scan_in_progress() or any(s().get("running") for s in (get_discovery_pipeline_status, get_scheduled_discovery_status, get_passive_discovery_status)):
            raise HTTPException(status_code=409, detail="Сначала дождитесь завершения сканирования или остановите его.")
    if "runtime_options" in updates:
        updates["runtime_options"] = {**{key: value for key, value in (app_settings.runtime_options or {}).items()
                                               if key in RuntimeOptions.model_fields}, **updates["runtime_options"]}
        validated_options = RuntimeOptions.model_validate(updates["runtime_options"])
        updates["runtime_options"] = validated_options.model_dump(exclude_unset=True)
        from app.port_catalog import default_profiles
        if validated_options.scan_port_profile not in {*default_profiles(), *validated_options.scan_port_catalog, "all_tcp"}:
            raise HTTPException(status_code=422, detail="Выбранный справочник портов не существует")
    if "custom_css" in updates:
        updates["custom_css"] = _sanitize_custom_css(updates["custom_css"])
    if "discovery_enabled" in updates and settings.discovery_env_locked:
        updates.pop("discovery_enabled")
    if "discovery_policy" in updates and policy_env_locked():
        updates.pop("discovery_policy")
    discovery_changed = any(k in updates for k in ("discovery_enabled", "discovery_policy", "runtime_options"))
    for field, value in updates.items():
        setattr(app_settings, field, value)
    if "discovery_policy" in updates:
        policy = updates["discovery_policy"]
        from app.discovery_policy import policy_runs_background

        app_settings.discovery_enabled = bool(policy and policy_runs_background(policy))
    await db.commit()
    await db.refresh(app_settings)
    if discovery_changed:
        _sync_discovery_runtime_from_db(app_settings)
        await _apply_discovery_schedulers()
    return _settings_to_out(app_settings)


_network_info_cache: dict[str, object] = {"at": 0.0, "data": None}
_wan_info_cache: dict[str, object] = {"at": 0.0, "data": None}


async def _fetch_wan_info() -> dict | None:
    """Public IP + GeoIP via ip-api.com (free, no key). Cached ~1h; returns stale on error."""
    now = time.monotonic()
    cached = _wan_info_cache.get("data")
    if cached is not None and now - float(_wan_info_cache.get("at") or 0) < 3600:
        return cached  # type: ignore[return-value]
    try:
        timeout = httpx.Timeout(4.0, connect=2.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(
                "http://ip-api.com/json/",
                params={"fields": "status,query,isp,country,countryCode,city"},
                headers={"User-Agent": f"{PRODUCT_NAME}/1.0 NetworkTile"},
            )
        resp.raise_for_status()
        raw = resp.json()
        if raw.get("status") != "success":
            return cached  # type: ignore[return-value]
        wan = {
            "ip": raw.get("query"),
            "isp": raw.get("isp"),
            "country": raw.get("country"),
            "country_code": raw.get("countryCode"),
            "city": raw.get("city"),
        }
    except Exception:
        return cached  # type: ignore[return-value]
    _wan_info_cache.update(at=now, data=wan)
    return wan


async def _tcp_latency_ms(host: str, port: int) -> int | None:
    """TCP-connect round trip in ms (works even when ICMP is blocked). None on failure."""
    start = time.monotonic()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=2.0)
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return round((time.monotonic() - start) * 1000)
    except Exception:
        return None


@app.get("/api/network/info")
async def network_tile_info(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    """LAN + WAN + activity stats for the optional Network tile (cached 60s)."""
    app_settings = await _get_or_create_settings(db)
    if not app_settings.show_network:
        return {"ok": False, "error": "disabled"}

    now = time.monotonic()
    cached = _network_info_cache.get("data")
    if cached is not None and now - float(_network_info_cache.get("at") or 0) < 60:
        return cached

    total = (await db.execute(select(func.count()).select_from(Service))).scalar() or 0
    online = (
        await db.execute(select(func.count()).select_from(Service).where(Service.is_online.is_(True)))
    ).scalar() or 0

    day_rows = (
        await db.execute(
            select(func.date(Service.created_at), func.count()).group_by(func.date(Service.created_at))
        )
    ).all()
    per_day = {str(d): int(n) for d, n in day_rows if d}
    today = datetime.now(timezone.utc).date()
    activity_7d = [per_day.get((today - timedelta(days=i)).isoformat(), 0) for i in range(6, -1, -1)]

    last_scan = app_settings.discovery_last_import_at
    if last_scan is None:
        last_scan = (await db.execute(select(func.max(Service.created_at)))).scalar()

    demo = settings.demo_mode
    wan = None
    latency: list[dict] = []
    if settings.network_wan_lookup:
        if demo:
            wan = {"ip": "203.0.113.7", "isp": "Example ISP", "country": "Demoland",
                   "country_code": "DE", "city": "Demo City"}
            latency = [{"name": "Cloudflare", "ms": 12}, {"name": "Google", "ms": 15}]
        else:
            wan = await _fetch_wan_info()
            targets = [("Cloudflare", "1.1.1.1", 443), ("Google", "8.8.8.8", 53)]
            results = await asyncio.gather(*[_tcp_latency_ms(h, p) for _, h, p in targets])
            latency = [{"name": targets[i][0], "ms": results[i]} for i in range(len(targets))]

    data = {
        "ok": True,
        "lan_ip": "10.0.0.5" if demo else get_local_ip(),
        "gateway": "10.0.0.1" if demo else get_default_gateway(),
        "cidr": "10.0.0.0/24" if demo else get_local_network(),
        "devices_total": int(total),
        "devices_online": int(online),
        "last_scan_at": last_scan.isoformat() if last_scan else None,
        "wan": wan,
        "activity_7d": activity_7d,
        "latency": latency,
    }
    _network_info_cache.update(at=now, data=data)
    return data


def _image_extension(
    content_type: str | None,
    filename: str | None,
    *,
    allowed_types: dict[str, str],
    allowed_suffixes: set[str],
) -> str | None:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct in allowed_types:
        return allowed_types[ct]
    if filename:
        safe_name = Path(filename).name
        suffix = Path(safe_name).suffix.lower()
        if suffix == ".jpeg":
            suffix = ".jpg"
        if suffix in allowed_suffixes:
            return suffix
    return None


def _logo_extension(content_type: str | None, filename: str | None) -> str | None:
    return _image_extension(
        content_type,
        filename,
        allowed_types=ALLOWED_IMAGE_TYPES,
        allowed_suffixes=IMAGE_EXT_BY_SUFFIX,
    )


def _icon_extension(content_type: str | None, filename: str | None) -> str | None:
    return _image_extension(
        content_type,
        filename,
        allowed_types=ALLOWED_ICON_TYPES,
        allowed_suffixes=ICON_EXT_BY_SUFFIX,
    )


@app.post("/api/settings/logo", response_model=AppSettingsOut)
async def upload_logo(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    ext = _logo_extension(file.content_type, file.filename)
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неподдерживаемый формат. Допустимы: PNG, SVG, WebP, JPEG, GIF.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл пуст.")
    if len(content) > MAX_LOGO_SIZE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл слишком большой (максимум 2 МБ).")
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for old in UPLOADS_DIR.glob("logo.*"):
        try:
            old.unlink()
        except OSError:
            logger.warning("Could not remove old logo %s", old)
    dest = UPLOADS_DIR / f"logo{ext}"
    dest.write_bytes(content)
    app_settings = await _get_or_create_settings(db)
    app_settings.custom_logo_url = f"/uploads/logo{ext}"
    app_settings.use_custom_logo = True
    await db.commit()
    await db.refresh(app_settings)
    return _settings_to_out(app_settings)


@app.get("/api/settings/export", response_model=SettingsBackupOut)
async def export_settings(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    app_settings = await _get_or_create_settings(db)
    svc_result = await db.execute(select(Service).order_by(Service.name))
    key_result = await db.execute(select(ApiKey).order_by(ApiKey.name))
    note_result = await db.execute(select(Note).order_by(Note.title))

    group_names = dict((await db.execute(select(GroupMember.service_id, ServiceGroup.name).join(ServiceGroup, ServiceGroup.id == GroupMember.group_id))).all())
    services = [
        SettingsBackupService(
            manual_group=group_names.get(s.id),
            detection=s.detection or {},
            primary_action=s.primary_action,
            name=s.name,
            url=s.url,
            host=s.host,
            port=s.port,
            protocol=s.protocol,
            icon=s.icon,
            icon_url=s.icon_url,
            description=s.description,
            auto_discovered=s.auto_discovered,
            has_login=s.has_login,
            pinned=s.pinned,
            links=s.links,
            service_notes=s.service_notes,
            mac_address=s.mac_address,
            wol_enabled=s.wol_enabled,
            wol_port=s.wol_port,
            sol_port=s.sol_port,
            broadcast_ip=s.broadcast_ip,
        )
        for s in svc_result.scalars().all()
    ]
    api_keys = []
    for k in key_result.scalars().all():
        public_key = await db.get(CredentialPublicKey, k.id)
        details = await db.get(CredentialDetails, k.id)
        urls = (await db.scalars(select(Service.url).join(CredentialLink, CredentialLink.service_id == Service.id).where(CredentialLink.key_id == k.id))).all()
        api_keys.append(SettingsBackupApiKey(
            public_key=public_key.value if public_key else None,
            name=k.name, secret=decrypt_secret(k.secret_encrypted), service=k.service,
            username=k.username, url=k.url, notes=k.notes, pinned=k.pinned,
            kind=details.kind if details else "token",
            passphrase=decrypt_secret(details.passphrase_encrypted) if details and details.passphrase_encrypted else None,
            service_urls=list(urls),
        ))
    notes = [
        SettingsBackupNote(
            title=n.title,
            content=n.content,
            color=n.color,
            pinned=n.pinned,
        )
        for n in note_result.scalars().all()
    ]

    return SettingsBackupOut(
        host_names=[{"host": h.host, "name": h.name} for h in (await db.scalars(select(HostName))).all()],
        service_groups=list((await db.scalars(select(ServiceGroup.name))).all()),
        service_group_parents={
            (await db.get(ServiceGroup, link.group_id)).name: (await db.get(ServiceGroup, link.parent_id)).name
            for link in (await db.scalars(select(GroupParent))).all()
        },
        app_version=VERSION,
        exported_at=datetime.now(timezone.utc),
        settings=AppSettingsOut.model_validate(app_settings),
        devices=[DeviceSpec.model_validate(d, from_attributes=True) for d in (await db.execute(select(Device))).scalars().all()],
        services=services,
        api_keys=api_keys,
        notes=notes,
    )


@app.post("/api/settings/import", response_model=AppSettingsOut)
async def import_settings(
    data: SettingsImportRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if data.format != BACKUP_FORMAT:
        raise HTTPException(status_code=400, detail="Некорректный формат резервной копии")
    if data.format_version != BACKUP_FORMAT_VERSION:
        raise HTTPException(
            status_code=400,
            detail=f"Неподдерживаемая версия резервной копии: {data.format_version}",
        )

    if device_tasks:
        raise HTTPException(409, "Дождитесь завершения команд устройств перед восстановлением резервной копии")
    if _scan_in_progress() or any(s().get("running") for s in (get_discovery_pipeline_status, get_scheduled_discovery_status, get_passive_discovery_status)):
        raise HTTPException(status_code=409, detail="Остановите обнаружение перед восстановлением резервной копии")
    settings_data = {k: v for k, v in data.settings.model_dump().items() if k in AppSettingsUpdate.model_fields}
    runtime_options = settings_data.get("runtime_options")
    if runtime_options is not None:
        for key in ("arp_ping_fallback", "arp_ping_max_hosts", "arp_ping_delay"):
            runtime_options.pop(key, None)
    try:
        settings_data = AppSettingsUpdate.model_validate(settings_data).model_dump(exclude_unset=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Некорректные настройки в резервной копии") from exc
    if policy_env_locked():
        settings_data.pop("discovery_policy", None)
    if settings.discovery_env_locked:
        settings_data.pop("discovery_enabled", None)
    if "custom_css" in settings_data:
        settings_data["custom_css"] = _sanitize_custom_css(settings_data.get("custom_css"))
    group_labels = set(data.service_group_parents) | set(data.service_group_parents.values()) | set(data.service_groups) | {item.manual_group for item in data.services if item.manual_group}
    try:
        group_labels = {GroupSpec(name=name).name for name in group_labels}
    except ValueError:
        raise HTTPException(422, "Некорректные названия групп в резервной копии")
    parents = {GroupSpec(name=child).name: GroupSpec(name=parent).name for child, parent in data.service_group_parents.items()}
    if has_group_cycle(parents):
        raise HTTPException(422, "Цикл групп в резервной копии")
    app_settings = await _get_or_create_settings(db)
    await db.execute(text("BEGIN IMMEDIATE"))
    await db.refresh(app_settings)
    for field, value in settings_data.items():
        setattr(app_settings, field, value)

    from sqlalchemy import delete
    from app.mcp_access import McpClient, ServiceMcpAccess, CredentialMcpAccess
    from sqlalchemy import update
    await db.execute(update(McpClient).where(McpClient.revoked_at.is_(None)).values(revoked_at=datetime.utcnow()))
    await db.execute(delete(ServiceMcpAccess))
    await db.execute(delete(CredentialMcpAccess))
    await db.execute(delete(HostName))
    db.add_all([HostName(host=host, name=name) for host, name in {h.host: h.name for h in data.host_names if h.name}.items()])
    await db.execute(delete(GroupMember))
    await db.execute(delete(GroupParent))
    await db.execute(delete(ServiceGroup))
    restored_groups = {name: ServiceGroup(name=name) for name in group_labels}
    db.add_all(restored_groups.values())
    await db.flush()
    db.add_all([GroupParent(group_id=restored_groups[child].id, parent_id=restored_groups[parent].id) for child, parent in parents.items()])
    await db.execute(delete(CredentialLink))
    await db.execute(delete(CredentialPublicKey))
    await db.execute(delete(CredentialDetails))
    from app.mcp_access import McpClientCredentials
    for policy in (await db.scalars(select(McpClientCredentials))).all():
        policy.credential_ids = []
    for key in (await db.execute(select(ApiKey))).scalars().all():
        await db.delete(key)
    for note in (await db.execute(select(Note))).scalars().all():
        await db.delete(note)
    for service in (await db.execute(select(Service))).scalars().all():
        from sqlalchemy import delete
        from app.browser_access import remove_service_data
        await remove_service_data(db, service.id)
        await db.execute(delete(GroupMember).where(GroupMember.service_id == service.id))
        await db.delete(service)
    await db.flush()

    if data.devices is not None:
        from app.power import PowerProfile
        for profile in (await db.execute(select(PowerProfile))).scalars().all():
            await db.delete(profile)
        for device in (await db.execute(select(Device))).scalars().all():
            await db.delete(device)
        await db.flush()
        for device in data.devices:
            db.add(Device(**device.model_dump()))

    for item in data.services:
        from urllib.parse import urlparse

        host = item.host
        port = item.port
        protocol = item.protocol
        if not host or port is None:
            parsed = urlparse(item.url)
            host = host or parsed.hostname or "localhost"
            port = port if port is not None else (parsed.port or (443 if parsed.scheme == "https" else 80))
            protocol = protocol or parsed.scheme or "http"
        mac = normalize_mac(item.mac_address) if item.mac_address else None
        restored_service = Service(
                name=item.name,
                url=item.url,
                host=host,
                port=port,
                protocol=protocol,
                icon=item.icon,
                icon_url=item.icon_url,
                description=item.description,
                detection=item.detection,
                primary_action=item.primary_action,
                auto_discovered=item.auto_discovered,
                has_login=item.has_login,
                pinned=item.pinned,
                links=[link.model_dump() for link in item.links],
                service_notes=item.service_notes,
                mac_address=mac,
                wol_enabled=item.wol_enabled,
                wol_port=item.wol_port,
                sol_port=item.sol_port,
                broadcast_ip=item.broadcast_ip,
            )
        db.add(restored_service)
        if item.manual_group:
            await db.flush()
            db.add(GroupMember(service_id=restored_service.id, group_id=restored_groups[item.manual_group.strip()].id))

    await db.flush()
    restored_urls = {service.url: service.id for service in (await db.scalars(select(Service))).all()}
    for item in data.api_keys:
        if any(url not in restored_urls for url in item.service_urls):
            raise HTTPException(422, "Учётные данные ссылаются на отсутствующую карточку")
        await save_key(db, CredentialInput(
            name=item.name, kind=item.kind, secret=item.secret, passphrase=item.passphrase, public_key=item.public_key,
            username=item.username, url=item.url, notes=item.notes, pinned=item.pinned,
            service_ids=[restored_urls[url] for url in item.service_urls],
        ))
    for item in data.notes:
        db.add(Note(**item.model_dump()))

    await db.commit()
    await db.refresh(app_settings)
    _sync_discovery_runtime_from_db(app_settings)
    await _apply_discovery_schedulers()
    return _settings_to_out(app_settings)


async def _start_maintenance_job(kind, action):
    if not getattr(app.state, "maintenance_ready", False):
        raise HTTPException(503, "Сервер восстанавливает состояние операций. Повторите позже.")
    return await maintenance_jobs.start(kind, action)


@app.get("/api/services/enrich/status")
async def enrichment_status(_: User = Depends(get_current_user),
                            job_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$")):
    return await maintenance_jobs.status("enrich", job_id)


@app.post("/api/services/enrich", status_code=202)
async def enrich_services(data: EnrichRequest, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    if settings.scan_disabled:
        raise HTTPException(403, "Сканирование отключено")
    ids = list(set(data.service_ids))
    found = set((await db.scalars(select(Service.id).where(Service.id.in_(ids)))).all())
    if found != set(ids):
        raise HTTPException(404, "Сервис не найден")

    async def work():
        macs = await enrich_mac_addresses(service_ids=ids)
        fields = await enrich_all_services(service_ids=ids, lookup_macs=False)
        icons = await enrich_service_icons(limit=len(ids), service_ids=ids)
        return {"macs": macs, "fields": fields, "icons": icons}

    return await _start_maintenance_job("enrich", work)


@app.post("/api/services/identify", response_model=ServiceIdentifyResponse)
async def identify_service(
    data: ServiceIdentifyRequest,
    _: User = Depends(get_current_user),
):
    result = suggest_service_identity(
        name=data.name,
        url=data.url,
        description=data.description,
        icon=data.icon,
        icon_url=data.icon_url,
        has_login=data.has_login,
    )
    return ServiceIdentifyResponse(
        matched=bool(result["matched"]),
        confidence=str(result["confidence"]),
        matched_by=list(result["matched_by"]),
        heuristics=list(result["heuristics"]),
        changed_fields=list(result["changed_fields"]),
        tags=list(result["tags"]),
        note=result.get("note"),
        suggestion=ServiceIdentifySuggestion(**result["suggestion"]),
    )


@app.get("/api/services", response_model=list[ServiceOut])
async def list_services(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    from app.icons import effective_browser_icon_url

    result = await db.execute(select(Service).order_by(Service.pinned.desc(), Service.name))
    services = result.scalars().all()
    dirty = False
    for svc in services:
        clean = normalize_endpoint_url(svc.url) or sanitize_service_url(svc.url)
        if clean and svc.url != clean:
            svc.url = clean
            dirty = True
    if dirty:
        await db.commit()
    # Collapse accidental host:port duplicates (e.g. trailing-slash twin from older builds).
    by_endpoint: dict[tuple[str, int], list[Service]] = {}
    for svc in services:
        by_endpoint.setdefault((svc.host, svc.port), []).append(svc)
    collapsed = False
    survivors: list[Service] = []
    for group in by_endpoint.values():
        if len(group) <= 1:
            survivors.extend(group)
            continue
        keeper = await _collapse_endpoint_duplicates(db, group)
        if keeper:
            survivors.append(keeper)
            collapsed = True
    if collapsed:
        await db.commit()
        result = await db.execute(select(Service).order_by(Service.pinned.desc(), Service.name))
        services = result.scalars().all()
    health_settings = await _get_or_create_settings(db)
    from app.schemas import CardCredentialReference
    from app.vault_records import card_credential_metadata
    credential_counts, credential_links = await card_credential_metadata(db, services)
    out: list[ServiceOut] = []
    for svc in services:
        row = ServiceOut.model_validate(svc)
        row.credential_counts = credential_counts[svc.id]
        row.credential_links = [CardCredentialReference(**item) for item in credential_links[svc.id]]
        row.availability = availability(svc, max(15, min(900, health_settings.health_check_interval or 60)))
        row.icon_url = effective_browser_icon_url(
            svc.icon_url,
            svc.url,
            has_login=svc.has_login,
            name=svc.name,
            description=svc.description,
            port=svc.port,
        )
        out.append(row)
    return out


def _pick_endpoint_service(matches: list[Service]) -> Service | None:
    """Prefer customized / pinned / oldest id when duplicate host:port rows exist."""
    return pick_endpoint_service(matches)


async def _find_services_by_endpoint(
    db: AsyncSession,
    host: str,
    port: int,
) -> list[Service]:
    result = await db.execute(
        select(Service).where(Service.host == host, Service.port == port).order_by(Service.id)
    )
    return list(result.scalars().all())


async def _collapse_endpoint_duplicates(
    db: AsyncSession,
    matches: list[Service],
    *,
    prefer_id: int | None = None,
) -> Service | None:
    """Keep one row for host:port; delete extras. Caller must commit."""
    if not matches:
        return None
    keeper = None
    if prefer_id is not None:
        keeper = next((s for s in matches if s.id == prefer_id), None)
    if keeper is None:
        keeper = _pick_endpoint_service(matches)
    if keeper is None:
        return None
    for dup in matches:
        if dup.id == keeper.id:
            continue
        known_urls = {link["url"] for link in keeper.links}
        keeper.links = keeper.links + [link for link in dup.links if link["url"] not in known_urls]
        if dup.customized:
            keeper.customized = True
        if dup.pinned:
            keeper.pinned = True
        if dup.has_login:
            keeper.has_login = True
        if dup.mac_address and not keeper.mac_address:
            keeper.mac_address = dup.mac_address
        if dup.service_notes and not keeper.service_notes:
            keeper.service_notes = dup.service_notes
        if dup.icon_url and not keeper.icon_url:
            keeper.icon_url = dup.icon_url
        member = await db.get(GroupMember, dup.id)
        if member:
            if not await db.get(GroupMember, keeper.id):
                db.add(GroupMember(service_id=keeper.id, group_id=member.group_id))
            await db.delete(member)
            await db.flush()
        links = (await db.scalars(select(CredentialLink).where(CredentialLink.service_id == dup.id))).all()
        for link in links:
            if not await db.get(CredentialLink, (link.key_id, keeper.id)):
                db.add(CredentialLink(key_id=link.key_id, service_id=keeper.id))
            await db.delete(link)
        await db.flush()
        await db.delete(dup)
    return keeper


@app.post("/api/services", response_model=ServiceOut)
async def create_service(
    data: ServiceCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from urllib.parse import urlparse

    url = normalize_endpoint_url(data.url) or (data.url or "").strip()
    parsed = urlparse(url)
    host = parsed.hostname or "localhost"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    protocol = parsed.scheme or "http"

    matches = await _find_services_by_endpoint(db, host, port)
    service = await _collapse_endpoint_duplicates(db, matches) if matches else None
    now = datetime.now(timezone.utc)

    if service:
        # Manual add/edit of an existing endpoint — never create a second row.
        if "links" in data.model_fields_set:
            service.links = [link.model_dump() for link in data.links]
        service.name = data.name
        service.url = url
        service.host = host
        service.port = port
        service.protocol = protocol
        service.icon = data.icon
        if data.icon_url is not None:
            service.icon_url = data.icon_url
        if data.description is not None:
            service.description = data.description
        if "mcp_enabled" in data.model_fields_set:
            service.mcp_enabled = data.mcp_enabled
        service.has_login = data.has_login
        service.primary_action = data.primary_action
        service.pinned = data.pinned
        service.customized = True
        service.auto_discovered = False
        service.is_online = True
        service.last_seen = now
    else:
        service = Service(
            mcp_enabled=data.mcp_enabled,
            links=[link.model_dump() for link in data.links],
            name=data.name,
            primary_action=data.primary_action,
            url=url,
            host=host,
            port=port,
            protocol=protocol,
            icon=data.icon,
            icon_url=data.icon_url,
            description=data.description,
            auto_discovered=False,
            customized=True,
            has_login=data.has_login,
            pinned=data.pinned,
            is_online=True,
            last_seen=now,
        )
        db.add(service)

    await db.commit()
    await db.refresh(service)
    return service


@app.post("/api/services/upload-icon", response_model=IconUploadResponse)
async def upload_service_icon(
    file: UploadFile = File(...),
    _: User = Depends(get_current_user),
):
    ext = _icon_extension(file.content_type, file.filename)
    if not ext:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Неподдерживаемый формат. Допустимы: PNG, SVG, WebP, JPEG.",
        )
    content = await file.read()
    if not content:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл пуст.")
    if len(content) > MAX_ICON_SIZE:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Файл слишком большой (максимум 2 МБ).")
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    dest = ICONS_DIR / f"{uuid.uuid4().hex}{ext}"
    if not dest.resolve().is_relative_to(ICONS_DIR.resolve()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Некорректное имя файла.")
    dest.write_bytes(content)
    return IconUploadResponse(url=f"/uploads/icons/{dest.name}")


_SERVICE_CUSTOMIZE_FIELDS = frozenset(
    {"name", "url", "links", "icon", "icon_url", "description", "pinned", "has_login"}
)


@app.patch("/api/services/{service_id}", response_model=ServiceOut)
async def update_service(
    service_id: int,
    data: ServiceUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    from urllib.parse import urlparse

    result = await db.execute(select(Service).where(Service.id == service_id))
    service = result.scalar_one_or_none()
    if not service:
        raise HTTPException(status_code=404, detail="Сервис не найден")
    previous_endpoint = (service.host, service.port, service.url, service.protocol)
    updates = data.model_dump(exclude_unset=True)
    if _SERVICE_CUSTOMIZE_FIELDS.intersection(updates):
        service.customized = True
    for field, value in updates.items():
        if field == "mac_address" and value:
            value = normalize_mac(value)
        setattr(service, field, value)
    if "url" in updates and updates["url"]:
        clean_url = normalize_endpoint_url(updates["url"]) or updates["url"]
        service.url = clean_url
        parsed = urlparse(clean_url)
        if parsed.hostname:
            service.host = parsed.hostname
        if parsed.port:
            service.port = parsed.port
        elif parsed.scheme == "https":
            service.port = 443
        elif parsed.scheme == "http":
            service.port = 80
        if parsed.scheme:
            service.protocol = parsed.scheme
        # Avoid leaving a second row on the same endpoint after an edit.
        others = [
            s
            for s in await _find_services_by_endpoint(db, service.host, service.port)
            if s.id != service.id
        ]
        if others:
            await _collapse_endpoint_duplicates(db, [service, *others], prefer_id=service.id)
    if previous_endpoint != (service.host, service.port, service.url, service.protocol):
        service.last_checked = None
        service.health_fail_streak = 0
        service.health_detail = None
    await db.commit()
    await db.refresh(service)
    return service


@app.delete("/api/services/{service_id}")
async def delete_service(
    service_id: int,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    result = await db.execute(select(Service).where(Service.id == service_id))
    service = result.scalar_one_or_none()
    if not service:
        raise HTTPException(status_code=404, detail="Сервис не найден")
    from sqlalchemy import delete
    await db.execute(delete(CredentialLink).where(CredentialLink.service_id == service_id))
    await db.execute(delete(GroupMember).where(GroupMember.service_id == service_id))
    from app.browser_access import remove_service_data
    await remove_service_data(db, service_id)
    await db.delete(service)
    await db.commit()
    return {"ok": True}


async def _upsert_service(
    item: DiscoveredService,
    *,
    user_initiated: bool = False,
) -> tuple[str, int]:
    """Insert or update a discovered endpoint. Collapses duplicate host:port rows.

    ``user_initiated`` (targeted probe / manual path) marks the row customized so
    stale auto-purge never removes a service the user explicitly asked to keep.
    """
    async with async_session() as db:
        matches = await _find_services_by_endpoint(db, item.host, item.port)
        service = await _collapse_endpoint_duplicates(db, matches) if matches else None
        now = datetime.now(timezone.utc)
        clean_url = normalize_endpoint_url(item.url) or sanitize_service_url(item.url)
        if service:
            previous_endpoint = (service.url, service.protocol)
            if not service.customized:
                if is_http_error_name(item.name):
                    if is_http_error_name(service.name) or service.name.startswith("Port "):
                        service.name = _fallback_service_name(item.host, item.port, item.name)
                else:
                    service.name = item.name
                service.url = clean_url
                service.protocol = item.protocol
                service.icon = item.icon
                if item.icon_url or not service.icon_url:
                    service.icon_url = item.icon_url
                service.description = item.description
            service.detection = item.detection or {}
            service.has_login = item.has_login
            service.last_seen = now
            if previous_endpoint != (service.url, service.protocol):
                service.last_checked = None
                service.health_fail_streak = 0
                service.health_detail = None
            if user_initiated:
                service.customized = True
            if not service.mac_address:
                mac = await lookup_mac_for_ip(item.host)
                if mac:
                    service.mac_address = mac
        else:
            mac = await lookup_mac_for_ip(item.host)
            new_name = item.name
            if is_http_error_name(new_name):
                new_name = _fallback_service_name(item.host, item.port, new_name)
            db.add(
                Service(
                    name=new_name,
                    detection=item.detection or {},
                    url=clean_url,
                    host=item.host,
                    port=item.port,
                    protocol=item.protocol,
                    icon=item.icon,
                    icon_url=item.icon_url,
                    description=item.description,
                    auto_discovered=not user_initiated,
                    customized=user_initiated,
                    has_login=item.has_login,
                    is_online=True,
                    last_seen=now,
                    last_checked=None,
                    health_detail=(item.health_detail or item.name)[:128] if is_http_error_name(item.name) else item.health_detail,
                    mac_address=mac,
                )
            )
        await db.commit()
    return item.host, item.port


async def _finalize_scan(seen: set[tuple[str, int]]) -> None:
    async with async_session() as db:
        app_settings = await _get_or_create_settings(db)
        result = await db.execute(select(Service))
        now = datetime.now(timezone.utc)
        stale_days = effective_stale_remove_days(app_settings.stale_remove_days or 0)

        for service in result.scalars().all():
            key = (service.host, service.port)
            if key in seen:
                continue
            # Port services keep is_online from scheduled health checks, not TCP scan presence.
            if service.protocol != "host" and service.port != 0:
                continue
            service.is_online = False
            service.last_checked = now

        await purge_stale_services(db, stale_days)
        await db.commit()


async def _update_scan_progress(job_id: int, phase: str, current: int, total: int, found: int | None = None):
    async with async_session() as db:
        result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
        job = result.scalar_one_or_none()
        if not job or job.status not in ("pending", "running"):
            return
        job.progress_phase = phase
        job.progress_current = current
        job.progress_total = total
        if found is not None:
            job.found_count = found
        await db.commit()
    # Let pending HTTP handlers (health / scan poll) run between DB commits.
    await asyncio.sleep(0)


async def _run_scan(job_id: int, cidrs: list[str], full_scan: bool = False, quick_scan: bool = False, ports: list[int] | None = None):
    state = []
    activities[job_id] = state
    token = current_activity.set(state)
    # Include setup failures and early cancellation in the persisted lifecycle.
    try:
        await _execute_scan(job_id, cidrs, full_scan, quick_scan, ports)
    except BaseException as exc:
        async with async_session() as db:
            job = await db.get(ScanJob, job_id)
            if job and job.status in ("pending", "running"):
                job.status = "cancelled" if isinstance(exc, asyncio.CancelledError) else "failed"
                job.error_message = "Сканирование остановлено." if job.status == "cancelled" else "Не удалось подготовить сканирование. Проверьте журнал сервера."
                job.finished_at = datetime.now(timezone.utc)
                await db.commit()
        raise
    finally:
        activities.pop(job_id, None)
        current_activity.reset(token)
        scan_tasks.pop(job_id, None)


async def _execute_scan(job_id: int, cidrs: list[str], full_scan: bool = False, quick_scan: bool = False, ports: list[int] | None = None):
    targeted = len(cidrs) == 1 and ipaddress.ip_network(cidrs[0], strict=False).num_addresses == 1
    cidr_label = format_cidr_list(cidrs)
    logger.info(
        "Scan %s started CIDR=%s full_scan=%s quick_scan=%s safe_mode=%s",
        job_id,
        cidr_label,
        full_scan,
        quick_scan,
        settings.scan_safe_mode,
    )
    async with async_session() as db:
        result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
        job = result.scalar_one()
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.found_count = 0
        job.progress_phase = "ping"
        await db.commit()

    found_count = 0
    seen_keys: set[tuple[str, int]] = set()
    last_progress_at = 0.0
    last_progress_phase = ""

    async def on_progress(phase: str, current: int, total: int):
        nonlocal last_progress_at, last_progress_phase
        now = time.monotonic()
        # Heartbeat at least every 1.5s so UI doesn't think the server died; always
        # flush on phase change or completion.
        force = (
            phase != last_progress_phase
            or current >= total
            or current == 0
            or (now - last_progress_at) >= 1.5
        )
        if not force:
            return
        last_progress_at = now
        last_progress_phase = phase
        await _update_scan_progress(job_id, phase, current, total, found_count)

    async def on_service(item: DiscoveredService):
        nonlocal found_count
        key = await _upsert_service(item)
        seen_keys.add(key)
        found_count = len(seen_keys)
        async with async_session() as db:
            job = await db.get(ScanJob, job_id)
            if job and job.status in ("pending", "running"):
                job.found_count = found_count
                await db.merge(ScanFinding(job_id=job_id, host=item.host, port=item.port,
                                           name=item.name, protocol=item.protocol, url=item.url))
                await db.commit()

    async with async_session() as db:
        app_settings = await _get_or_create_settings(db)
        host_ports = parse_host_scan_ports(app_settings.host_scan_ports)
        host_only = app_settings.host_only_entries is not False

    scan_timeout = compute_manual_scan_timeout(cidrs, full_scan=full_scan, ports_count=len(ports) if ports else None)
    logger.info(
        "Scan %s timeout budget=%ss (hosts≈%s full_scan=%s ports≈%s)",
        job_id,
        int(scan_timeout),
        count_hosts_in_cidrs(cidrs),
        full_scan,
        len(resolve_manual_scan_ports(full_scan=full_scan)),
    )
    try:
        discovered = await asyncio.wait_for(
            scan_networks(
                cidrs,
                full_scan=full_scan,
                host_scan_ports=host_ports,
                host_only_entries=host_only,
                progress_callback=on_progress,
                service_callback=on_service,
                manual_scan=True,
                ports=ports,
            ),
            timeout=scan_timeout,
        )
        if host_only and not targeted:
            local_key = await _upsert_service(build_local_host_service())
            seen_keys.add(local_key)
        await on_progress("enrich", 99, 100)
        if not targeted and ports is None:
            await _finalize_scan(seen_keys)
        # Optional metadata must not leave a successfully scanned job running forever.
        try:
            async with asyncio.timeout(60):
                if not targeted:
                    if not settings.scan_safe_mode:
                        await enrich_mac_addresses()
                    await enrich_all_services()
                    await enrich_service_icons(limit=150)
        except TimeoutError:
            logger.warning("Scan %s metadata enrichment timed out", job_id)
        async with async_session() as db:
            result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
            job = result.scalar_one()
            job.status = "completed"
            job.found_count = len(discovered)
            job.finished_at = datetime.now(timezone.utc)
            job.progress_phase = "done"
            job.error_message = None
            if len(discovered) <= 1 and host_only:
                hints: list[str] = []
                if is_likely_docker_bridge():
                    hints.append(
                        "Контейнер видит внутреннюю сеть Docker. Укажите локальную сеть в NETDASH_SCAN_CIDR "
                        "(например, 192.168.1.0/24) в настройках контейнера."
                    )
                if not await icmp_ping_available():
                    hints.append(
                        "Проверка по ICMP заблокирована. Использованы TCP-проверки. Проверьте CIDR и cap_add: NET_RAW."
                    )
                if not settings.scan_cidr:
                    hints.append(
                        "NETDASH_SCAN_CIDR не задан в Compose. Укажите подсети по умолчанию в настройках сканирования."
                    )
                if hints:
                    job.error_message = " ".join(hints)
            await db.commit()
        logger.info(
            "Scan %s completed: %s services across %s (quick=%s full=%s)",
            job_id,
            len(discovered),
            cidr_label,
            quick_scan,
            full_scan,
        )
    except asyncio.TimeoutError:
        # Services already streamed via on_service are persisted — treat as partial success.
        if found_count > 0:
            msg = (
                f"Сканирование завершено по лимиту времени ({int(scan_timeout)} с). Сохранено результатов: {found_count}. "
                "Повторите сканирование или уменьшите диапазон CIDR."
            )
            logger.warning(
                "Scan %s timed out for %s after saving %s result(s) — partial results retained",
                job_id,
                format_cidr_list(cidrs),
                found_count,
            )
            async with async_session() as db:
                result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
                job = result.scalar_one()
                job.status = "failed"
                job.found_count = found_count
                job.error_message = msg
                job.progress_phase = "interrupted"
                job.finished_at = datetime.now(timezone.utc)
                await db.commit()
        else:
            msg = (
                f"Превышен лимит времени сканирования ({int(scan_timeout)} с). Результатов пока нет. "
                "Для слабого оборудования уменьшите подсеть до /28, увеличьте NETDASH_MANUAL_SCAN_MAX_DURATION "
                "/ NETDASH_MANUAL_SCAN_TIMEOUT_CAP или выберите профиль с меньшим числом портов."
            )
            logger.exception("Scan %s timed out for %s", job_id, format_cidr_list(cidrs))
            async with async_session() as db:
                result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
                job = result.scalar_one()
                job.status = "failed"
                job.error_message = msg
                job.finished_at = datetime.now(timezone.utc)
                await db.commit()
    except ScanError as exc:
        logger.warning("Scan %s rejected: %s", job_id, exc)
        async with async_session() as db:
            result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
            job = result.scalar_one()
            job.status = "failed"
            job.error_message = str(exc)
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
    except PermissionError:
        msg = (
            "Недостаточно прав для ping или сканирования сети (NET_RAW). "
            "Добавьте cap_add: NET_RAW в Compose и проверьте NETDASH_SCAN_CIDR."
        )
        logger.exception("Scan %s permission error for %s", job_id, format_cidr_list(cidrs))
        async with async_session() as db:
            result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
            job = result.scalar_one()
            job.status = "failed"
            job.error_message = msg
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
    except asyncio.CancelledError:
        logger.info("Scan %s cancelled by user", job_id)
        async with async_session() as db:
            result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
            job = result.scalar_one_or_none()
            if job and job.status in ("running", "pending"):
                job.status = "cancelled"
                job.error_message = "Сканирование остановлено пользователем."
                job.finished_at = datetime.now(timezone.utc)
                await db.commit()
        raise
    except Exception as exc:
        msg = f"Ошибка сканирования: {exc}"
        logger.exception("Scan %s failed for %s", job_id, format_cidr_list(cidrs))
        async with async_session() as db:
            result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
            job = result.scalar_one()
            job.status = "failed"
            job.error_message = msg[:512]
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
    finally:
        logger.debug("Scan %s execution finished", job_id)


@app.post("/api/discovery/import", response_model=DiscoveryImportResult)
async def discovery_import(
    data: DiscoveryImportRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not data.hosts:
        raise HTTPException(status_code=400, detail="Нет устройств для импорта")
    source_hostname = (data.hostname or "").strip() or None
    client = request.client.host if request.client else "?"
    logger.info(
        "POST /api/discovery/import user=%s client=%s source=%s hostname=%s hosts=%s mark_offline=%s",
        user.username,
        client,
        data.source,
        source_hostname,
        len(data.hosts),
        data.mark_missing_offline,
    )
    return await import_discovery_hosts(
        db,
        data.hosts,
        source=data.source,
        source_hostname=source_hostname,
        mark_missing_offline=data.mark_missing_offline,
    )


@app.post("/api/scan/probe", response_model=ProbeResponse)
async def probe_service_endpoint(
    data: ProbeRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    """Targeted one-host/one-port probe — identify + optional upsert. Does not start a network scan."""
    if settings.scan_disabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Локальное сканирование на этом сервере отключено.",
        )
    logger.info(
        "POST /api/scan/probe host=%s port=%s protocol=%s add=%s user=%s",
        data.host,
        data.port,
        data.protocol,
        data.add,
        _.username,
    )
    try:
        result = await probe_single_host_port(data.host, data.port, protocol=data.protocol)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    added = False
    updated = False
    service_id: int | None = None
    message: str | None = None

    if not result["open"]:
        status_label = {"refused": "соединение отклонено", "timeout": "время ожидания истекло"}.get(
            result["tcp_status"], result["tcp_status"]
        )
        message = f"Порт закрыт ({status_label})"
    elif result.get("service") and data.add:
        before = await _find_services_by_endpoint(db, result["host"], result["port"])
        was_existing = len(before) > 0
        await _upsert_service(result["service"], user_initiated=True)
        # Upsert commits in its own session — expire request-session cache before re-read.
        db.expire_all()
        after = await _find_services_by_endpoint(db, result["host"], result["port"])
        row = _pick_endpoint_service(after)
        if row:
            service_id = row.id
            if was_existing:
                updated = True
                message = f"Обновлено: {result.get('name') or row.name}"
            else:
                added = True
                message = f"Добавлено: {result.get('name') or row.name}"
        else:
            message = "Сервис обнаружен, но сохранить его не удалось"
    elif result.get("identified"):
        message = f"Обнаружено: {result.get('name')}"
    else:
        message = "Порт открыт"

    return ProbeResponse(
        host=result["host"],
        port=result["port"],
        open=result["open"],
        tcp_status=result["tcp_status"],
        protocol=result.get("protocol"),
        name=result.get("name"),
        url=result.get("url"),
        icon=result.get("icon"),
        icon_url=result.get("icon_url"),
        description=result.get("description"),
        has_login=bool(result.get("has_login")),
        status_code=result.get("status_code"),
        identified=bool(result.get("identified")),
        added=added,
        updated=updated,
        service_id=service_id,
        message=message,
    )


scan_start_lock = asyncio.Lock()


@app.post("/api/scan", response_model=ScanStatus)
async def start_scan(data: ScanRequest, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    async with scan_start_lock:
        return await _start_scan(data, db, user)


@app.post("/api/scans/{job_id}/repeat", response_model=ScanStatus)
async def repeat_scan(job_id: int, db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)):
    async with scan_start_lock:
        job = await db.get(ScanJob, job_id)
        if job is None:
            raise HTTPException(404, "Задание не найдено")
        parameters = job.parameters
        if parameters is None:
            raise HTTPException(409, "Параметры запуска не сохранены")
        return await _start_scan(ScanRequest(cidr=",".join(parameters.cidrs), ports=parameters.ports,
            full_scan=parameters.full_scan, quick_scan=parameters.quick_scan), db, user)


async def _start_scan(
    data: ScanRequest,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    logger.info("POST /api/scan body=%s user=%s", data.model_dump(), _.username)
    if settings.scan_disabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Локальное сканирование отключено. Используйте удалённый агент в локальной сети — "
                "параметры обнаружения доступны в настройках."
            ),
        )
    if any(not t.done() for t in scan_tasks.values()):
        logger.warning("POST /api/scan rejected: scan already in progress")
        raise HTTPException(status_code=409, detail="Сканирование уже идёт. Дождитесь его завершения.")

    # Recheck after validation awaits: concurrent requests must not enqueue two jobs.
    full_scan = data.full_scan
    # In safe mode, full_scan selects the throttled popular port profile.
    if full_scan and settings.scan_safe_mode:
        logger.info(
            "full_scan with safe_mode — using popular/homelab port list (IPS-friendly delays)"
        )
    docker_br = is_likely_docker_bridge()
    quick_scan = data.quick_scan
    # Intentional POST /api/scan: cover the selected CIDR. Safe mode still throttles
    # concurrency/ports; it must not force the 16-host quick seed path when full CIDR is allowed.
    if quick_scan is None:
        if settings.manual_scan_allow_full_cidr:
            quick_scan = False
        else:
            quick_scan = settings.scan_safe_mode or docker_br
    if full_scan:
        quick_scan = False
    if settings.scan_safe_mode and not settings.manual_scan_allow_full_cidr:
        quick_scan = True

    app_settings = await _get_or_create_settings(db)
    try:
        cidrs = resolve_scan_cidrs(data.cidr, app_settings.scan_cidr_default)
    except ValueError as exc:
        logger.warning("POST /api/scan invalid CIDR: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if is_likely_docker_bridge() and not settings.scan_cidr and not app_settings.scan_cidr_default:
        if not (data.cidr and data.cidr.strip()):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Не задан CIDR локальной сети: контейнер находится во внутренней сети Docker (172.x). "
                    "Задайте NETDASH_SCAN_CIDR в Compose (например, 192.168.1.0/24) "
                    "или укажите подсеть в настройках сканирования."
                ),
            )

    if not cidrs:
        raise HTTPException(
            status_code=400,
            detail="Не указана сеть для сканирования. Задайте CIDR в настройках сканирования или NETDASH_SCAN_CIDR.",
        )

    try:
        validate_manual_scan_cidrs(cidrs)
    except ScanError as exc:
        logger.warning("POST /api/scan rejected: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    from app.port_catalog import resolve_profile
    try:
        selected_ports = list(data.ports) if data.ports else (resolve_profile(data.port_profile) if data.port_profile else resolve_manual_scan_ports(full_scan=full_scan, host_scan_ports=parse_host_scan_ports(app_settings.host_scan_ports)))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    requested_label = format_cidr_list(cidrs)
    scan_cidrs = expand_cidrs_for_safe_mode(cidrs, for_manual=True)
    cidr_label = format_cidr_list(scan_cidrs)
    safe_narrowed = (
        settings.scan_safe_mode
        and not settings.manual_scan_allow_full_cidr
        and cidr_label != requested_label
    )
    if safe_narrowed:
        logger.info("Safe mode narrowed scan CIDR %s → %s", requested_label, cidr_label)
    ping_ok = await icmp_ping_available()
    if ping_ok:
        logger.info(
            "Network scan job CIDR=%s quick_scan=%s full_scan=%s safe_mode=%s concurrency=%s max_hosts=%s timeout=%ss docker_bridge=%s",
            cidr_label,
            quick_scan,
            full_scan,
            settings.scan_safe_mode,
            settings.effective_scan_concurrency,
            settings.effective_manual_scan_max_hosts,
            int(compute_manual_scan_timeout(scan_cidrs, full_scan=full_scan)),
            docker_br,
        )
    else:
        logger.warning(
            "Network scan job CIDR=%s quick_scan=%s full_scan=%s safe_mode=%s docker_bridge=%s — ICMP ping unavailable, using TCP discovery",
            cidr_label,
            quick_scan,
            full_scan,
            settings.scan_safe_mode,
            docker_br,
        )

    if any(not t.done() for t in scan_tasks.values()):
        raise HTTPException(status_code=409, detail="Сканирование уже идёт.")
    job = ScanJob(cidr=cidr_label, status="pending")
    job_notes: list[str] = []
    if not ping_ok:
        job_notes.append(
            "Проверка по ICMP на этом узле недоступна. Для сканирования будет использован TCP. "
            "Проверьте NETDASH_SCAN_CIDR и наличие cap_add: NET_RAW в Compose."
        )
    if safe_narrowed:
        job_notes.append(
            f"Щадящий режим: диапазон сканирования сужен с {requested_label} до {cidr_label}. "
            "Перед полным сканированием /24 выделите не менее 768 МБ памяти или уменьшите диапазон до /28."
        )
    elif (
        settings.scan_safe_mode
        and settings.manual_scan_allow_full_cidr
        and any(ipaddress.ip_network(c, strict=False).prefixlen < settings.scan_safe_min_prefix for c in scan_cidrs)
    ):
        job_notes.append(
            "Щадящий режим: ручное сканирование полного диапазона CIDR с ограничением интенсивности "
            "(без сокращения до /28). Для слабого оборудования рекомендуется меньшая подсеть."
        )
    if job_notes:
        job.error_message = " ".join(job_notes)
    job.parameters = ScanParameters(cidrs=scan_cidrs, ports=selected_ports, full_scan=full_scan, quick_scan=quick_scan)
    db.add(job)
    await db.commit()
    await db.refresh(job)

    task = asyncio.create_task(_run_scan(job.id, scan_cidrs, full_scan, quick_scan, selected_ports))

    def _log_scan_task_result(t: asyncio.Task) -> None:
        scan_tasks.pop(job.id, None)
        if t.cancelled():
            logger.warning("Scan %s task cancelled", job.id)
            return
        exc = t.exception()
        if exc:
            logger.exception("Scan %s task died unexpectedly", job.id, exc_info=exc)

    task.add_done_callback(_log_scan_task_result)
    scan_tasks[job.id] = task
    logger.info("Scan job %s queued (pending → background task)", job.id)
    return job


def scan_status_response(job):
    activity = [ScanActivity.model_validate(entry) for entry in activities.get(job.id, [])] if job.status == "running" else []
    return ScanStatus.model_validate(job).model_copy(update={"activity": activity})


@app.get("/api/scan/{job_id}", response_model=ScanStatus)
async def scan_status(job_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Сканирование не найдено")
    return scan_status_response(job)


@app.post("/api/scan/{job_id}/cancel", response_model=ScanStatus)
async def cancel_scan(job_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    result = await db.execute(select(ScanJob).where(ScanJob.id == job_id))
    job = result.scalar_one_or_none()
    if not job:
        raise HTTPException(status_code=404, detail="Сканирование не найдено")
    task = scan_tasks.get(job_id)
    if task and not task.done():
        if not task.cancelling():
            task.cancel()
        logger.info("Scan %s cancel requested by %s", job_id, _.username)
        # Do not report cancellation until subprocess and identification cleanup finish.
        await asyncio.gather(task, return_exceptions=True)
        await db.refresh(job)
    if job.status in ("running", "pending"):
        job.status = "cancelled"
        job.error_message = "Сканирование остановлено пользователем."
        job.finished_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(job)
    return job


@app.get("/api/scans", response_model=list[ScanStatus])
async def list_scans(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    result = await db.execute(select(ScanJob).order_by(ScanJob.created_at.desc()).limit(10))
    jobs = result.scalars().all()
    return [scan_status_response(job) for job in jobs]


@app.get("/api/scans/{job_id}/findings")
async def scan_findings(job_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    job = await db.get(ScanJob, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Задание не найдено")
    rows = (await db.execute(select(ScanFinding).where(ScanFinding.job_id == job_id))).scalars().all()
    rows.sort(key=lambda row: (ipaddress.ip_address(row.host).version, int(ipaddress.ip_address(row.host)), row.port))
    return [{"host": row.host, "port": row.port, "name": row.name,
             "protocol": row.protocol, "url": row.url} for row in rows]


manual_health_task: asyncio.Task | None = None


async def _manual_health_pass(service_ids):
    try:
        async with async_session() as db:
            await check_all_services(db, service_ids)
    except Exception:
        logger.exception("Manual health check failed")


@app.post("/api/services/health-check", status_code=202)
async def run_health_check(body: HealthCheckRequest | None = None, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    global manual_health_task
    if health_check_in_progress() or (manual_health_task and not manual_health_task.done()):
        return {"checked": 0, "skipped": "already_running"}
    ids = body.service_ids if body else None
    if ids is not None:
        found = set((await db.execute(select(Service.id).where(Service.id.in_(ids)))).scalars())
        if found != set(ids):
            raise HTTPException(404, "Сервис не найден")
    manual_health_task = asyncio.create_task(_manual_health_pass(ids))
    return {"started": True}


@app.get("/api/discovery/cycle/status")
async def manual_discovery_status(_: User = Depends(get_current_user),
                            job_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$")):
    return await maintenance_jobs.status("discovery", job_id)


@app.post("/api/discovery/cycle", status_code=202)
async def trigger_discovery_cycle(_: User = Depends(get_current_user)):
    policy = settings.effective_discovery_policy
    if settings.scan_disabled or policy == "off":
        raise HTTPException(403, "Обнаружение отключено")
    if _scan_in_progress() or any(s().get("running") for s in (get_discovery_pipeline_status, get_scheduled_discovery_status, get_passive_discovery_status)):
        raise HTTPException(409, "Сканирование или обнаружение уже выполняется")
    action = {"passive": run_passive_discovery_cycle, "adaptive": run_discovery_cycle}.get(policy, run_scheduled_full_scan)
    return await _start_maintenance_job("discovery", action)


@app.get("/api/discovery/status")
async def discovery_status(_: User = Depends(get_current_user)):
    if settings.adaptive_discovery_enabled:
        return get_discovery_pipeline_status()
    if settings.scheduled_discovery_enabled:
        return get_scheduled_discovery_status()
    if settings.passive_discovery_enabled:
        return get_passive_discovery_status()
    return {
        "enabled": False,
        "policy": settings.effective_discovery_policy,
    }


@app.get("/api/network/arp-scan/status")
async def arp_scan_status(_: User = Depends(get_current_user),
                            job_id: str | None = Query(default=None, pattern=r"^[0-9a-f]{32}$")):
    return await maintenance_jobs.status("arp", job_id)


@app.post("/api/network/arp-scan", status_code=202)
async def arp_scan_network(
    data: ArpScanRequest | None = None,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    app_settings = await _get_or_create_settings(db)
    if settings.scan_disabled or app_settings.arp_scan_enabled is False:
        raise HTTPException(status_code=403, detail="ARP-сканирование отключено в настройках")
    try:
        cidrs = resolve_scan_cidrs(data.cidr if data else None, app_settings.scan_cidr_default)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _start_maintenance_job("arp", lambda: _arp_scan_network(cidrs))


async def _arp_scan_network(cidrs):
    all_devices: dict[str, ArpDeviceOut] = {}
    try:
        for cidr in cidrs:
            devices = await scan_arp_network(cidr)
            for device in devices:
                all_devices[device.ip] = ArpDeviceOut(ip=device.ip, mac=device.mac, hostname=device.hostname)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Ошибка ARP-сканирования: {exc}") from exc

    mac_by_ip = {ip: d.mac for ip, d in all_devices.items()}
    async with async_session() as db:
        result = await db.execute(select(Service))
        for svc in result.scalars().all():
            if not svc.mac_address and svc.host in mac_by_ip:
                svc.mac_address = mac_by_ip[svc.host]
                if should_auto_wol(svc) and not svc.wol_enabled:
                    svc.wol_enabled = True
        await db.commit()

    return [device.model_dump() for device in all_devices.values()]


@app.get("/api/services/{service_id}/network-info", response_model=ArpLookupOut)
async def service_network_info(service_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    service = await db.get(Service, service_id)
    if service is None:
        raise HTTPException(404, "Сервис не найден")
    return ArpLookupOut(ip=service.host, mac=service.mac_address, found=bool(service.mac_address))


@app.post("/api/services/{service_id}/network-info", response_model=ArpLookupOut)
async def refresh_service_network_info(
    service_id: int,
    ping: bool = Query(True, description="Отправить один ping, если в таблице ARP нет записи"),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    if settings.scan_disabled:
        raise HTTPException(403, "Сканирование отключено")
    result = await db.execute(select(Service).where(Service.id == service_id))
    service = result.scalar_one_or_none()
    if not service:
        raise HTTPException(status_code=404, detail="Сервис не найден")
    mac = await lookup_mac_for_ip(service.host, ping_first=ping)
    if mac and not service.mac_address:
        service.mac_address = mac
        if should_auto_wol(service) and not service.wol_enabled:
            service.wol_enabled = True
        await db.commit()
        await db.refresh(service)
    return ArpLookupOut(ip=service.host, mac=service.mac_address, found=bool(service.mac_address))


@app.get("/api/notes", response_model=list[NoteOut])
async def list_notes(db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    result = await db.execute(select(Note).order_by(Note.pinned.desc(), Note.updated_at.desc()))
    return result.scalars().all()


@app.post("/api/notes", response_model=NoteOut)
async def create_note(
    data: NoteCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    note = Note(**data.model_dump())
    db.add(note)
    await db.commit()
    await db.refresh(note)
    return note


@app.patch("/api/notes/{note_id}", response_model=NoteOut)
async def update_note(
    note_id: int,
    data: NoteUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_user),
):
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Заметка не найдена")
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(note, field, value)
    note.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(note)
    return note


@app.delete("/api/notes/{note_id}")
async def delete_note(note_id: int, db: AsyncSession = Depends(get_db), _: User = Depends(get_current_user)):
    result = await db.execute(select(Note).where(Note.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(status_code=404, detail="Заметка не найдена")
    await db.delete(note)
    await db.commit()
    return {"ok": True}
