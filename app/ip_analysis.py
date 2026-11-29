"""Read-only, bounded IPv4 analysis; silence is never proof of availability."""
import asyncio
import ipaddress
import os
import re
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Integer, JSON, select
from sqlalchemy.orm import Mapped, mapped_column
from app.database import Base
from app.models import Service, Device


class StrictInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class NetworkPolicy(StrictInput):
    enabled: bool = False
    allowed_cidrs: list[str] = Field(default_factory=list, max_length=16)
    exclusions: list[str] = Field(default_factory=list, max_length=128)
    max_hosts: int = Field(default=32, ge=1, le=64)

    @model_validator(mode="after")
    def networks(self):
        private = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
        for value in self.allowed_cidrs:
            net = ipaddress.IPv4Network(value)
            if net.prefixlen > 30 or not any(net.subnet_of(n) for n in private):
                raise ValueError("Укажите частные подсети IPv4 по RFC 1918 с префиксом не длиннее /30")
        for value in self.exclusions:
            ipaddress.IPv4Network(value)
        if self.enabled and not self.allowed_cidrs:
            raise ValueError("Укажите разрешённые подсети перед включением анализа")
        return self


class NetworkSettings(Base):
    __tablename__ = "mcp_network_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    policy: Mapped[dict] = mapped_column(JSON)


class CheckIP(StrictInput):
    ip: str = Field(max_length=15)


class FindIPs(StrictInput):
    network: str = Field(max_length=18)
    offset: int = Field(default=0, ge=0, le=16777214)


class AnalysisRejected(Exception):
    pass


async def read_policy(db):
    row = await db.get(NetworkSettings, 1)
    return NetworkPolicy.model_validate(row.policy) if row else NetworkPolicy()


async def probe(ip):
    """ICMP only; unavailable tooling and routing errors remain unknown."""
    args = ["ping", "-n", "1", "-w", "1000", ip] if os.name == "nt" else ["ping", "-n", "-c", "1", "-W", "1", ip]
    process = None
    try:
        process = await asyncio.create_subprocess_exec(*args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env={**os.environ, "LC_ALL": "C"})
        async with asyncio.timeout(2):
            output, errors = await process.communicate()
        if process.returncode == 0 and (os.name != "nt" or b"ttl=" in output.lower()):
            return "responding"
        if (os.name != "nt" and process.returncode == 1 and not errors
                and re.search(rb"1 packets transmitted, 0 (?:packets )?received, 100% packet loss", output)
                and not re.search(rb"unreachable|exceeded|prohibited|errors|redirect", output, re.I)):
            return "candidate"
        return "unknown"
    except (OSError, TimeoutError):
        return "unknown"
    finally:
        if process and process.returncode is None:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()


_analysis_lock = asyncio.Lock()


async def analyze(db, action, data):
    spec = CheckIP.model_validate(data) if action == "check_ip" else FindIPs.model_validate(data)
    policy = await read_policy(db)
    if not policy.enabled:
        raise AnalysisRejected("network_analysis_disabled")
    allowed = [ipaddress.IPv4Network(n) for n in policy.allowed_cidrs]
    excluded = [ipaddress.IPv4Network(n) for n in policy.exclusions]
    next_offset = None
    if action == "check_ip":
        addresses = [ipaddress.IPv4Address(spec.ip)]
        if not any(addresses[0] in n for n in allowed):
            raise AnalysisRejected("network_not_allowed")
    else:
        network = ipaddress.IPv4Network(spec.network)
        if network.prefixlen > 30 or not any(network.subnet_of(n) for n in allowed):
            raise AnalysisRejected("network_not_allowed")
        total = network.num_addresses - 2
        if spec.offset >= total:
            raise AnalysisRejected("offset_out_of_range")
        end = min(total, spec.offset + policy.max_hosts)
        addresses = [network.network_address + i + 1 for i in range(spec.offset, end)]
        next_offset = end if end < total else None
    if _analysis_lock.locked():
        raise AnalysisRejected("network_analysis_busy")
    async with _analysis_lock:
        # Use full inventory for collision prevention, never disclose private record metadata.
        hosts = [str(address) for address in addresses]
        known = set((await db.scalars(select(Service.host).where(Service.host.in_(hosts)))).all())
        known.update((await db.scalars(select(Device.host).where(Device.host.in_(hosts)))).all())
        semaphore = asyncio.Semaphore(8)

        async def check(address):
            ip = str(address)
            if any(address in n for n in excluded) or any(address in (n.network_address, n.broadcast_address) for n in allowed):
                status = "excluded"
            elif ip in known:
                status = "known_in_use"
            else:
                async with semaphore:
                    status = await probe(ip)
            return {"ip": ip, "status": status, "guaranteed_free": False}

        results = await asyncio.gather(*(check(ip) for ip in addresses))
    return {"checked_at": datetime.now(timezone.utc).isoformat(), "results": results,
            "candidates": [r["ip"] for r in results if r["status"] == "candidate"],
            "next_offset": next_offset, "reserved": False,
            "limitations": ["ICMP silence does not prove availability; offline or filtered devices may own an IP.",
                            "DHCP leases, reservations, ARP and DNS are not checked. Exclude DHCP pools and gateways in settings.",
                            "Results describe reachability from the NodeDeck server, not the MCP client."]}
