"""ARP-обнаружение: общие сетевые операции для активного и пассивного режимов."""

from __future__ import annotations

import ipaddress
import logging
import re
import shutil
import socket
import subprocess

from app.config import settings

from app.schemas import DiscoveryHostEntry

logger = logging.getLogger("netdash")

MAC_RE = re.compile(r"([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}")
IP_NEIGH_RE = re.compile(
    r"^(\d+\.\d+\.\d+\.\d+)\s+dev\s+\S+\s+(?:lladdr\s+)?([0-9a-f:]{17})(?:\s|$)",
    re.MULTILINE,
)
IFACE_FROM_ROUTE_RE = re.compile(r"\bdev\s+(\S+)")


def _normalize_mac(mac: str) -> str:
    return mac.replace("-", ":").upper()


def _parse_extra_hosts() -> list[str]:
    raw = (settings.arp_extra_hosts or "").strip()
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _detect_lan_interface(cidr: str) -> str | None:
    """Resolve LAN interface: NETDASH_ARP_IFACE or `ip route get <gateway>`."""
    if settings.arp_iface:
        return settings.arp_iface.strip()

    if not shutil.which("ip"):
        return None

    try:
        network = ipaddress.ip_network(cidr.strip(), strict=False)
        probe = str(network.network_address + 1)
    except ValueError:
        probe = "192.168.1.1"

    try:
        proc = subprocess.run(
            ["ip", "route", "get", probe],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except OSError:
        return None

    match = IFACE_FROM_ROUTE_RE.search(proc.stdout or "")
    if not match:
        return None
    iface = match.group(1)
    return iface if iface != "lo" else None


def _resolve_hostname(ip: str) -> str | None:
    try:
        name, _, _ = socket.gethostbyaddr(ip)
        if name and name != ip:
            return name.split(".")[0] or name
    except (socket.herror, socket.gaierror, OSError):
        return None
    return None


def _parse_arp_scan_output(stdout: str) -> list[DiscoveryHostEntry]:
    hosts: dict[str, DiscoveryHostEntry] = {}
    for line in stdout.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        ip = parts[0]
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            continue
        mac_match = MAC_RE.search(line)
        if not mac_match:
            continue
        mac = _normalize_mac(mac_match.group(0))
        hostname = parts[-1] if len(parts) >= 3 and not parts[-1].startswith("(") else None
        if hostname and hostname == ip:
            hostname = None
        hosts[ip] = DiscoveryHostEntry(ip=ip, mac=mac, hostname=hostname, online=True)
    return list(hosts.values())


def _build_arp_scan_cmd(cidr: str, iface: str | None) -> list[str]:
    # Plain milliseconds — QNAP/BusyBox arp-scan rejects suffixes (e.g. "100ms" → "100m" error).
    cmd = [
        "arp-scan",
        cidr.strip(),
        "--interval=100",
        "--retry=1",
        "--ignoredups",
        "--quiet",
    ]
    if iface:
        cmd[1:1] = ["-I", iface]
    return cmd


def _run_arp_scan_only(cidr: str, iface: str | None) -> list[DiscoveryHostEntry]:
    """Synchronous arp-scan — rate-limited like WatchYourLAN."""
    if not shutil.which("arp-scan"):
        logger.warning("arp-scan not found — install arp-scan in container image")
        return []

    cmd = _build_arp_scan_cmd(cidr, iface)
    logger.info("arp-scan cmd: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=max(120, settings.arp_interval),
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        logger.warning("arp-scan failed for %s (iface=%s): %s", cidr, iface, exc)
        return []

    entries = _parse_arp_scan_output(proc.stdout or "")
    if not entries:
        stderr = (proc.stderr or "").strip()
        if stderr:
            logger.warning(
                "arp-scan: 0 host(s) in %s (iface=%s, exit=%s) stderr: %s",
                cidr,
                iface,
                proc.returncode,
                stderr[:500],
            )
        else:
            logger.warning(
                "arp-scan: 0 host(s) in %s (iface=%s, exit=%s)",
                cidr,
                iface,
                proc.returncode,
            )
    else:
        logger.info("arp-scan: %s host(s) in %s (iface=%s)", len(entries), cidr, iface)
    return entries


def _run_ip_neigh_fallback(cidr: str) -> list[DiscoveryHostEntry]:
    if not shutil.which("ip"):
        return []
    try:
        network = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError:
        return []
    try:
        proc = subprocess.run(
            ["ip", "neigh", "show"],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError:
        return []
    hosts: dict[str, DiscoveryHostEntry] = {}
    for match in IP_NEIGH_RE.finditer(proc.stdout or ""):
        ip, mac = match.group(1), _normalize_mac(match.group(2))
        try:
            if ipaddress.ip_address(ip) not in network:
                continue
        except ValueError:
            continue
        hosts[ip] = DiscoveryHostEntry(
            ip=ip,
            mac=mac,
            hostname=_resolve_hostname(ip),
            online=True,
        )
    logger.info("ip neigh: %s host(s) in %s", len(hosts), cidr)
    return list(hosts.values())


def _merge_entries(*groups: list[DiscoveryHostEntry]) -> list[DiscoveryHostEntry]:
    merged: dict[str, DiscoveryHostEntry] = {}
    for group in groups:
        for entry in group:
            existing = merged.get(entry.ip)
            if existing is None:
                merged[entry.ip] = entry
                continue
            if not existing.mac and entry.mac:
                existing.mac = entry.mac
            if not existing.hostname and entry.hostname:
                existing.hostname = entry.hostname
            existing.online = entry.online is not False
    return list(merged.values())
