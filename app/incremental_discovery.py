"""Cheap bounded TCP discovery; version probing only for unrecognized endpoints.

The database is the durable baseline. Health failures do not invalidate it.
No secret, access-policy or user customization fields are read here.
"""
import asyncio
from collections import OrderedDict
import logging
import time

from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models import Service
from app.scan_guard import wait_for_capacity
from app.scanner import _check_port_raw, _tcp_fallback_service, resolve_manual_scan_ports

logger = logging.getLogger("netdash")
_lock = asyncio.Lock()
_attempts = OrderedDict()


async def baseline(hosts):
    async with async_session() as db:
        rows = (await db.execute(select(Service.host, Service.port, Service.detection)
                                 .where(Service.host.in_(hosts)))).all()
    return {(host, port): detection or {} for host, port, detection in rows}


async def open_endpoints(hosts, ports, parallel):
    """Fixed worker count and global pacing, even for a full port range."""
    work = iter((host, port) for port in ports for host in hosts)
    pacing = asyncio.Lock()
    next_start = 0.0
    last_pressure = 0.0
    opened = []

    async def worker():
        nonlocal next_start, last_pressure
        for host, port in work:
            async with pacing:
                now = time.monotonic()
                if now - last_pressure >= 1:
                    await wait_for_capacity()
                    last_pressure = time.monotonic()
                await asyncio.sleep(max(0, next_start - time.monotonic()))
                next_start = time.monotonic() + 1 / settings.discovery_tcp_rate
            if await _check_port_raw(host, port):
                opened.append((host, port))

    tasks = [asyncio.create_task(worker()) for _ in range(max(1, min(parallel, 32)))]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    return opened


async def scan(hosts, profile, service_callback):
    from app.nmap_scanner import scan as identify

    hosts = list(dict.fromkeys(hosts))
    if not hosts:
        return []
    async with _lock:
        known = await baseline(hosts)
        ports = sorted(set(resolve_manual_scan_ports(full_scan=False)) |
                       {port for _, port in known if port > 0})
        opened = await open_endpoints(hosts, ports, profile.tcp_parallel)
        results = []
        for host, port in opened:
            key = (host, port)
            item = _tcp_fallback_service(host, port)
            # Existing pre-upgrade records are recognized: no mass re-scan on upgrade.
            pending = key not in known or known[key].get("recognition_pending") is True
            if not pending:
                results.append(item)
                continue
            now = time.monotonic()
            due = now - _attempts.get(key, float("-inf")) >= settings.discovery_nmap_retry_sec
            if settings.discovery_nmap_mode == "new_endpoints" and due:
                _attempts[key] = now
                _attempts.move_to_end(key)
                while len(_attempts) > 4096:
                    _attempts.popitem(last=False)
                try:
                    found = await identify("", full_scan=False, host_scan_ports=None,
                                           host_only_entries=False, progress_callback=None,
                                           service_callback=service_callback, manual_scan=False,
                                           hosts=[host], ports=[port])
                except Exception:
                    logger.exception("Targeted discovery failed for %s:%s", host, port)
                    found = []
                if found:
                    results.extend(found)
                    _attempts.pop(key, None)
                    continue
            # Preserve discovery even when recognition is disabled or temporarily fails.
            # Mark only NEW records; do not overwrite previously collected metadata.
            if key not in known:
                item.detection = {"scanner": "tcp", "recognition_pending": True}
                await service_callback(item)
            results.append(item)
        return results
