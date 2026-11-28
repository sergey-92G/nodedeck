"""Service availability checks (ping / HTTP) without full network rescan."""

import asyncio
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Service
from app.scanner import HTTP_TITLE_RE, _is_generic_title, get_local_ip, is_http_error_name
from app.url_utils import is_blocked_fetch_target, sanitize_service_url

logger = logging.getLogger("netdash.health")

# Serialize full-table health passes — concurrent loop + POST /api/services/health-check
# used to race on the same AsyncSession rows (StaleDataError).
_health_check_lock = asyncio.Lock()


def health_check_in_progress() -> bool:
    """True while a full-table health pass holds the lock (may take minutes)."""
    return _health_check_lock.locked()

# Auth / redirect responses mean the host is reachable, not an outage.
_REACHABLE_HTTP_CODES = frozenset(range(300, 400)) | {401, 403}


def _http_detail_from_response(response: httpx.Response) -> str | None:
    if response.status_code in _REACHABLE_HTTP_CODES:
        return None
    if response.status_code < 400:
        return None
    body = response.text[:8192]
    title_match = HTTP_TITLE_RE.search(body)
    if title_match:
        title = re.sub(r"\s+", " ", title_match.group(1)).strip()
        if title and (_is_generic_title(title) or is_http_error_name(title)):
            return title[:128]
    return f"HTTP {response.status_code}"


async def _check_http_url(url: str) -> tuple[bool, str | None]:
    """Probe HTTP(S) URL; tolerate broken TLS sockets and HEAD 405."""
    if is_blocked_fetch_target(url):
        return False, "Адрес недоступен для проверки"
    try:
        async with httpx.AsyncClient(
            verify=False,
            follow_redirects=True,
            timeout=3.0,
        ) as client:
            async with client.stream(
                "GET", url,
                headers={"User-Agent": "NodeDeck/1.0 Health", "Accept-Encoding": "identity"},
            ) as response:
                # Availability needs headers, not an entire dashboard or video stream.
                if response.status_code < 400 or response.status_code in _REACHABLE_HTTP_CODES:
                    return True, None
                body = bytearray()
                try:
                    if response.headers.get("content-encoding", "identity").lower() == "identity":
                        async for chunk in response.aiter_raw(chunk_size=8192):
                            body.extend(chunk[:8192 - len(body)])
                            if len(body) >= 8192:
                                break
                except httpx.HTTPError:
                    # Headers already prove reachability, even if the error body stalls.
                    pass
                bounded = httpx.Response(response.status_code, content=bytes(body),
                                         headers={"Content-Type": response.headers.get("Content-Type", "text/html")})
                return True, _http_detail_from_response(bounded)
    except (httpx.HTTPError, asyncio.TimeoutError, AttributeError, OSError, RuntimeError):
        return False, "Нет ответа HTTP/TLS"
    except Exception:
        logger.debug("HTTP health probe failed for %s", url, exc_info=True)
        return False, "Ошибка проверки HTTP/TLS"


def _is_host_only(service: Service) -> bool:
    port = service.port if service.port is not None else 0
    protocol = (service.protocol or "http").lower()
    return protocol == "host" or port == 0


async def _check_tcp_port(host: str, port: int) -> bool:
    if port < 1 or port > 65535:
        return False
    try:
        conn = asyncio.open_connection(host, port)
        _, writer = await asyncio.wait_for(conn, timeout=3.0)
        writer.close()
        await writer.wait_closed()
        return True
    except (asyncio.TimeoutError, OSError, ConnectionRefusedError):
        return False


async def check_service_online(service: Service) -> tuple[bool | None, str | None]:
    host = (service.host or "").strip()
    if not host:
        return False, None
    protocol = (service.protocol or "http").lower()
    port = service.port if service.port is not None else 0
    url = sanitize_service_url((service.url or "").strip())

    if _is_host_only(service):
        if host in ("127.0.0.1", "localhost"):
            return True, None
        try:
            local_ip = get_local_ip()
        except Exception:
            local_ip = None
        if local_ip and host == local_ip:
            return True, None
        from app.scanner import _ping_host

        return await _ping_host(host), None

    if protocol == "udp" or (service.detection or {}).get("transport") == "udp":
        return None, "Для UDP требуется протокольная проверка"

    if service.has_login:
        if protocol in ("http", "https") and url:
            return await _check_http_url(url)
        if port > 0:
            return await _check_tcp_port(host, port), None
        from app.scanner import _ping_host

        return await _ping_host(host), None

    if protocol in ("http", "https") and url:
        return await _check_http_url(url)
    if protocol in ("http", "https") and port > 0:
        scheme = protocol
        return await _check_http_url(f"{scheme}://{host}:{port}/")
    if port > 0:
        return await _check_tcp_port(host, port), None
    from app.scanner import _ping_host

    return await _ping_host(host), None


async def apply_health_result(
    db: AsyncSession,
    service: Service,
    online: bool | None,
    detail: str | None = None,
    *, observation_interval: int | None = None, cleanup_history: bool = True,
) -> None:
    now = datetime.now(timezone.utc)
    threshold = max(1, settings.health_offline_after_failures)
    from app.analytics import record_observation
    await record_observation(db, service, online, now, interval=observation_interval, cleanup=cleanup_history)
    service.last_checked = now
    if online is None:
        service.health_detail = detail
        service.health_fail_streak = 0
        return
    if online:
        service.health_fail_streak = 0
        service.is_online = True
        service.last_seen = now
        service.health_detail = detail
        return

    streak = (service.health_fail_streak or 0) + 1
    service.health_fail_streak = streak
    service.health_detail = (detail or "Нет ответа от сервиса")[:128]
    if streak >= threshold:
        service.is_online = False


def effective_stale_remove_days(db_days: int) -> int:
    """UI/DB value wins when > 0; otherwise fall back to NETDASH_STALE_REMOVE_DAYS."""
    if db_days and db_days > 0:
        return db_days
    return max(0, settings.stale_remove_days)


def _stale_reference_time(service: Service) -> datetime | None:
    """Last time the service was known online (fallback: last health probe)."""
    ref = service.last_seen or service.last_checked
    if ref is None:
        return None
    if ref.tzinfo is None:
        return ref.replace(tzinfo=timezone.utc)
    return ref


def _is_stale_service_candidate(service: Service) -> bool:
    if service.is_online:
        return False
    if service.pinned or service.customized:
        return False
    if not service.auto_discovered:
        return False
    return True


async def purge_stale_services(db: AsyncSession, stale_days: int) -> int:
    """Remove auto-discovered services offline longer than stale_days. 0 = disabled."""
    if stale_days <= 0:
        return 0
    now = datetime.now(timezone.utc)
    threshold = timedelta(days=stale_days)
    result = await db.execute(select(Service))
    to_delete: list[Service] = []
    for service in result.scalars().all():
        if not _is_stale_service_candidate(service):
            continue
        ref = _stale_reference_time(service)
        if ref is None:
            continue
        if now - ref > threshold:
            to_delete.append(service)
    for service in to_delete:
        from app.browser_access import remove_service_data
        await remove_service_data(db, service.id)
        await db.delete(service)
    if to_delete:
        await db.commit()
        logger.info("Removed %s stale offline services (older than %s days)", len(to_delete), stale_days)
    return len(to_delete)


def availability(service: Service, interval: int = 60) -> dict:
    now = datetime.now(timezone.utc)
    checked = service.last_checked
    if checked and checked.tzinfo is None:
        checked = checked.replace(tzinfo=timezone.utc)
    expires = checked + timedelta(seconds=max(180, interval * 3)) if checked else None
    unsupported = service.protocol == "udp" or (service.detection or {}).get("transport") == "udp"
    if unsupported:
        state, reason = "unknown", "Для UDP требуется протокольная проверка"
    elif not checked or expires < now:
        state, reason = "unknown", "Результат устарел" if checked else "Ещё не проверен"
    elif not service.is_online and (service.health_fail_streak or 0) >= settings.health_offline_after_failures:
        state, reason = "offline", service.health_detail or "Нет ответа от сервиса"
    elif not service.is_online or service.health_detail or service.health_fail_streak:
        state, reason = "warning", service.health_detail or "Проверка не прошла"
    else:
        state, reason = "online", "Сервис доступен"
    return {"status": state, "reason": reason, "checked_at": checked, "expires_at": expires,
            "checking": service.id in _checking_ids}


_checking_ids: set[int] = set()


async def check_all_services(db: AsyncSession, service_ids: list[int] | None = None) -> int:
    if _health_check_lock.locked():
        return 0
    async with _health_check_lock:
        query = select(Service)
        if service_ids is not None:
            query = query.where(Service.id.in_(service_ids))
        services = list((await db.execute(query)).scalars())
        # Release the read transaction before network I/O. Re-read rows before writes:
        # discovery, editing and deletion can run while probes are in flight.
        snapshots = [(svc.id, svc.host, svc.port, svc.url, svc) for svc in services]
        db.expunge_all()
        await db.rollback()
        _checking_ids.update(s[0] for s in snapshots)
        limit = max(1, min(4, settings.health_check_concurrency))
        gates: dict[str, asyncio.Lock] = {}
        async def probe(snapshot):
            sid, host, port, url, svc = snapshot
            async with gates.setdefault(host, asyncio.Lock()):
                try:
                    result = await asyncio.wait_for(check_service_online(svc), timeout=5)
                except Exception:
                    result = (False, "Нет ответа от сервиса")
                return snapshot, result
        from app.models import AppSettings
        from app.analytics import AvailabilitySpan
        from sqlalchemy import delete
        count = 0
        try:
            for offset in range(0, len(snapshots), limit):
                from app.scan_guard import pressure, HIGH_WATER
                level = pressure()
                if level is not None and level >= HIGH_WATER:
                    # Defer probes without recording a service failure.
                    break
                if offset == 0:
                    config = await db.scalar(select(AppSettings).limit(1))
                    observation_interval = (config.health_check_interval if config else 60) or 60
                    await db.execute(delete(AvailabilitySpan).where(
                        AvailabilitySpan.valid_until < datetime.now(timezone.utc) - timedelta(days=366)
                    ).execution_options(synchronize_session=False))
                    await db.commit()
                results = await asyncio.gather(*(probe(s) for s in snapshots[offset:offset + limit]))
                for (sid, host, port, url, _), (online, detail) in results:
                    current = await db.get(Service, sid, populate_existing=True)
                    if current and (current.host, current.port, current.url) == (host, port, url):
                        await apply_health_result(db, current, online, detail,
                                                  observation_interval=observation_interval, cleanup_history=False)
                        count += 1
                    _checking_ids.discard(sid)
                await db.commit()
                db.expunge_all()
        finally:
            _checking_ids.difference_update(s[0] for s in snapshots)
        return count
