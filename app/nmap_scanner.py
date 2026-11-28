"""Nmap adapter; existing identification and persistence remain authoritative."""
import asyncio
import ipaddress
import logging
import shutil
import xml.etree.ElementTree as ET

from app.scan_activity import track_activity
from app.config import settings
from app.processes import run_process
from app.scan_guard import ScanProgress, guard_process, wait_for_capacity

scan_lock = asyncio.Lock()
identification_slots = asyncio.Semaphore(2)


def normalize_ports(ports):
    ports = list(ports)
    if not ports or any(type(port) is not int or not 1 <= port <= 65535 for port in ports):
        raise ValueError("Некорректный список TCP-портов")
    return sorted(set(ports))


def parse_results(output: bytes, allowed: set[str], allowed_ports: set[int] | None = None) -> list[tuple[str, int, dict]]:
    root = ET.fromstring(output)
    results = []
    seen = set()
    for host in root.findall("host"):
        address = host.find("address[@addrtype='ipv4']")
        if address is None or address.get("addr") not in allowed:
            continue
        for port in host.findall("ports/port[@protocol='tcp']"):
            state = port.find("state")
            if state is None or state.get("state") != "open":
                continue
            try:
                number = int(port.get("portid", ""))
            except ValueError:
                continue
            endpoint = (address.get("addr"), number)
            if not 1 <= number <= 65535 or (allowed_ports is not None and number not in allowed_ports) or endpoint in seen:
                continue
            seen.add(endpoint)
            service = port.find("service")
            results.append((address.get("addr"), number, dict(service.attrib) if service is not None else {}))
    return results


async def discover_hosts(hosts: list[str], ports: list[int], progress_callback=None) -> list[str]:
    from app.scanner import ScanError
    binary = shutil.which("nmap")
    if not binary:
        raise ScanError("Nmap не установлен в среде NodeDeck")
    targets = list(dict.fromkeys(str(ipaddress.IPv4Address(h)) for h in hosts))
    allowed_ports = normalize_ports(ports)
    discovery_ports = sorted(set(allowed_ports) & {22, 80, 443, 3389}) or allowed_ports[:4]
    probe_args = ["-PS" + ",".join(map(str, discovery_ports)), "-PA" + str(discovery_ports[0])]
    live = set()
    if progress_callback:
        await progress_callback("discovery", 0, max(1, len(targets)))
    for offset in range(0, len(targets), 32):
        batch = targets[offset:offset + 32]
        async def discovery_status(phase, current):
            if progress_callback:
                await progress_callback(phase, current, max(1, len(targets)))
        progress = ScanProgress(discovery_status, "discovery", offset)
        async with scan_lock:
            await wait_for_capacity(progress)
            with track_activity(batch, discovery_ports, "discovery"):
                output = await run_process(
                    binary, "-sn", "-n", "-PE", *probe_args,
                    "--max-retries", "1", "--max-rate", str(settings.nmap_max_rate),
                    "--max-parallelism", str(settings.nmap_max_parallelism),
                    "-oX", "-", *batch, timeout=min(120, settings.nmap_batch_timeout),
                    monitor=lambda process: guard_process(process, progress),
                )
        for host in ET.fromstring(output).findall("host"):
            state = host.find("status")
            address = host.find("address[@addrtype='ipv4']")
            if state is not None and state.get("state") == "up" and address is not None and address.get("addr") in batch:
                live.add(address.get("addr"))
        if progress_callback:
            await progress_callback("discovery", min(offset + len(batch), len(targets)), max(1, len(targets)))
    return [host for host in targets if host in live]


async def probe(hosts: list[str], ports: list[int], progress_callback=None, activity=None):
    from app.scanner import ScanError
    if not hosts or not ports:
        return []
    ports = normalize_ports(ports)
    binary = shutil.which("nmap")
    if not binary:
        raise ScanError("Nmap не установлен в среде NodeDeck. Пересоберите контейнер с Nmap")
    targets = list(dict.fromkeys(str(ipaddress.IPv4Address(h)) for h in hosts))
    port_arg = "1-65535" if len(ports) == 65535 else ",".join(str(int(p)) for p in ports)
    if not port_arg:
        return []
    parser = ET.XMLPullParser(events=("end",))
    progress = ScanProgress(progress_callback)

    async def on_output(chunk):
        parser.feed(chunk)
        for _, element in parser.read_events():
            if element.tag == "taskbegin" and progress_callback:
                task = element.get("task", "").lower()
                if task in {"connect scan", "service scan"}:
                    if activity is not None:
                        activity["kind"] = "identify" if task == "service scan" else "ports"
                    await progress("identify" if task == "service scan" else "ports", 0)
            if element.tag == "taskprogress" and progress_callback:
                phase = "identify" if "service" in element.get("task", "").lower() else "ports"
                await progress(phase, max(0, min(100, float(element.get("percent", "0")))))

    if progress_callback:
        await progress_callback("waiting", 0)
    async with scan_lock:
        await wait_for_capacity(progress)
        if progress_callback:
            await progress_callback("ports", 0)
        output = await run_process(
            binary, "-sT", "-Pn", "-n", "--open", "-sV", "--version-light",
            "--stats-every", "2s", "-v",
            "--max-retries", "2", "--max-rate", str(settings.nmap_max_rate),
            "--max-parallelism", str(settings.nmap_max_parallelism),
            "-p", port_arg, "-oX", "-", *targets,
            timeout=settings.nmap_batch_timeout,
            on_output=on_output, terminal=True,
            monitor=lambda process: guard_process(process, progress),
        )
    return parse_results(output, set(targets), set(ports))


async def scan(cidr, *, full_scan, host_scan_ports, host_only_entries,
               progress_callback, service_callback, manual_scan, hosts=None, ports=None):
    from app.scanner import parse_cidr, resolve_manual_scan_ports, _identify_service, _apply_os_hint
    hosts = hosts if hosts is not None else parse_cidr(cidr, manual_scan=manual_scan)
    hosts = list(dict.fromkeys(str(ipaddress.IPv4Address(host)) for host in hosts))
    ports = ports if ports is not None else resolve_manual_scan_ports(full_scan=full_scan, host_scan_ports=host_scan_ports)
    ports = normalize_ports(ports)
    async def discovery_progress(phase, current, total):
        if progress_callback:
            await progress_callback(phase, int(500 * current / max(1, total)), 10000)

    # An explicit single-address scan remains useful for hosts blocking discovery.
    confirmed_hosts = set()
    if len(hosts) > 1:
        hosts = await discover_hosts(hosts, ports, discovery_progress)
        confirmed_hosts = set(hosts)
    else:
        await discovery_progress("discovery", 1, 1)
    if not hosts:
        if progress_callback:
            await progress_callback("no_hosts", 10000, 10000)
        return []
    results = []
    # Settings may be edited while a scan is running. Keep iteration strides stable.
    batch_size = settings.nmap_batch_size
    identify_concurrency = settings.scan_identify_concurrency
    sem = asyncio.Semaphore(identify_concurrency)

    async def identify(host, port, evidence, progress):
        async with sem, identification_slots:
            await wait_for_capacity(progress)
            from app.scanner import _tcp_fallback_service
            from app.protocols import nmap_protocol
            # Preserve Nmap's printer exclusion: arbitrary HTTP probes can print pages.
            with track_activity([host], [port], "identify"):
                try:
                    service = _tcp_fallback_service(host, port, protocol="tcp") if port in {9100, 9101, 9102} else await _identify_service(host, port)
                except (OSError, asyncio.TimeoutError) as exc:
                    # Transport failure on one endpoint must not abort the network scan.
                    service = _tcp_fallback_service(host, port, protocol="tcp")
                    service.health_detail = "Не удалось установить соединение для распознавания"
                    logging.getLogger("netdash").warning("Service identification failed for %s:%s: %s", host, port, exc)
            protocol = nmap_protocol(evidence)
            if service.protocol == "tcp" and protocol:
                service.protocol = protocol
                service.url = f"{protocol}://{host}:{port}"
                service.name = evidence.get("product") or f"{protocol.upper()} · {host}"
                service.detection = {"confidence": "confirmed", "evidence": "Протокол подтверждён проверкой Nmap"}
            service.detection = {**(service.detection or {}), "nmap": evidence, "scanner": "nmap"}
            service = _apply_os_hint(service)
            results.append(service)
            if service_callback:
                await service_callback(service)

    from app.scanner import POPULAR_HOMELAB_PORTS, HOST_DISCOVERY_PORTS
    # Publish common applications first, then cover every remaining port.
    # Small ranges bound the amount of unpublished work on filtered hosts.
    priority = sorted(set(ports) & set(POPULAR_HOMELAB_PORTS + HOST_DISCOVERY_PORTS))
    remaining = sorted(set(ports) - set(priority))
    blocks = ([priority] if priority else []) + [remaining[i:i + 1024] for i in range(0, len(remaining), 1024)]
    completed = 0
    popular_units = len(hosts) * len(priority)
    remaining_units = len(hosts) * len(remaining)
    high_water = 500

    async def report(phase, units):
        nonlocal high_water
        if not popular_units:
            value = 500 + int(9500 * units / max(1, remaining_units))
        elif units <= popular_units:
            value = 500 + int((1500 if remaining else 9500) * units / popular_units)
        else:
            value = 2000 + int(8000 * (units - popular_units) / max(1, remaining_units))
        high_water = max(high_water, min(10000, value))
        if progress_callback:
            await progress_callback(phase, high_water, 10000)
    for block in blocks:
        for offset in range(0, len(hosts), batch_size):
            batch = hosts[offset:offset + batch_size]
            units = len(batch) * len(block)

            stage = "popular" if block is blocks[0] and priority else "remaining"

            async def on_probe_progress(phase, percent):
                fraction = (0.9 + percent / 100 * 0.09) if phase == "identify" else percent / 100 * 0.9
                await report(phase if phase in {"identify", "waiting", "pressure"} else stage, completed + int(units * fraction))

            with track_activity(batch, block) as activity:
                found = await probe(batch, block, progress_callback=on_probe_progress, activity=activity)
            await report("identify", completed + int(units * 0.99))
            # Persist each batch immediately; a later cancellation retains discovered cards.
            async def identification_progress(phase, current):
                await report(phase, completed + int(units * 0.99))
            identification_progress_state = ScanProgress(identification_progress, "identify")
            for start in range(0, len(found), identify_concurrency):
                pending = [asyncio.create_task(identify(*item, identification_progress_state)) for item in found[start:start + identify_concurrency]]
                try:
                    await asyncio.gather(*pending)
                finally:
                    for task in pending:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*pending, return_exceptions=True)
            completed += units
            await report(stage, completed)
    if host_only_entries:
        from app.scanner import _create_host_only_service
        for host in sorted(confirmed_hosts - {service.host for service in results}):
            service = _create_host_only_service(host, display_name=host)
            service.description = "Устройство ответило на обнаружение Nmap; открытые порты не найдены"
            results.append(service)
            if service_callback:
                await service_callback(service)
    return results
