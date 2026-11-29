"""Validated, persistent scanner preferences. Credentials and deployment are not UI settings."""
from typing import Literal
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RuntimeOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discovery_nmap_mode: Literal["new_endpoints", "manual_only"] = "new_endpoints"
    discovery_tcp_rate: int = Field(50, ge=1, le=500, description="Maximum background TCP connections per second.")
    discovery_nmap_retry_sec: int = Field(1800, ge=60, le=86400, description="Retry delay for failed new endpoint recognition, seconds.")
    nmap_max_rate: int = Field(200, ge=10, le=10000)
    nmap_max_parallelism: int = Field(32, ge=1, le=128)
    nmap_batch_size: int = Field(8, ge=1, le=64)
    nmap_batch_timeout: int = Field(1800, ge=30, le=86400)
    scan_port_profile: str = Field("safe", pattern=r"^[a-z][a-z0-9_]{0,63}$")
    scan_port_catalog: dict[str, dict] = Field(default_factory=dict)

    @field_validator("scan_port_catalog")
    @classmethod
    def catalog(cls, value):
        from app.port_catalog import PortProfile
        if len(value) > 32:
            raise ValueError("Допускается до 32 справочников")
        result = {}
        for key, profile in value.items():
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", key) or key == "all_tcp":
                raise ValueError("Некорректный идентификатор справочника")
            result[key] = PortProfile.model_validate(profile).model_dump()
        return result

    scan_safe_mode: bool = True
    scan_timeout: float = Field(.8, ge=.05, le=60)
    http_timeout: float = Field(3, ge=.1, le=120)
    scan_concurrency: int = Field(80, ge=1, le=512)
    scan_chunk_size: int = Field(4, ge=1, le=256)
    scan_max_hosts: int = Field(256, ge=1, le=65536)
    scan_batch_size: int = Field(4, ge=1, le=256)
    scan_batch_delay: float = Field(.4, ge=0, le=60)
    scan_max_duration: float = Field(600, ge=10, le=86400)
    scan_inter_chunk_delay: float = Field(3, ge=0, le=600)
    scan_safe_concurrency: int = Field(2, ge=1, le=32)
    scan_safe_max_hosts: int = Field(16, ge=1, le=4096)
    scan_safe_max_duration: float = Field(180, ge=10, le=86400)
    scan_safe_min_prefix: int = Field(28, ge=16, le=32)
    scan_safe_max_prefix: int = Field(28, ge=16, le=32)
    scan_safe_max_subnets: int = Field(1, ge=1, le=256)
    scan_safe_block_wide: bool = True
    auto_discovery_all_ports: bool = False
    auto_discovery_always_chunk: bool = True
    auto_discovery_chunk_prefix: int = Field(28, ge=16, le=32)
    weak_dual_chunk: bool = False
    manual_scan_allow_full_cidr: bool = True
    manual_scan_max_hosts: int = Field(256, ge=1, le=65536)
    manual_scan_min_prefix: int = Field(24, ge=16, le=32)
    manual_scan_warn_prefix: int = Field(24, ge=16, le=32)
    manual_scan_max_concurrency: int = Field(32, ge=1, le=512)
    manual_scan_batch_delay: float = Field(.15, ge=0, le=60)
    manual_scan_max_duration: float = Field(1800, ge=10, le=86400)
    manual_scan_timeout_per_host: float = Field(6, ge=0, le=600)
    manual_scan_timeout_cap: float = Field(7200, ge=10, le=172800)
    discovery_schedule: str = "03:00"
    discovery_profile: Literal["auto", "weak", "normal", "strong"] = "auto"
    discovery_interval: int | None = Field(None, ge=60, le=604800)
    discovery_startup_delay: int = Field(60, ge=0, le=86400)
    discovery_port_probe: bool = True
    discovery_port_max_hosts: int = Field(5, ge=1, le=4096)
    passive_interval: int = Field(600, ge=300, le=604800)
    arp_interval: int = Field(300, ge=60, le=604800)
    arp_probe_new_hosts: bool = True
    arp_probe_delay: float = Field(2, ge=0, le=60)
    arp_probe_max_hosts: int = Field(3, ge=1, le=4096)
    arp_iface: str | None = Field(None, max_length=128)
    arp_extra_hosts: str | None = Field(None, max_length=2048)
    health_offline_after_failures: int = Field(3, ge=1, le=100)

    @field_validator("discovery_schedule")
    @classmethod
    def schedule(cls, value):
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d|(?:[1-9]\d{0,2})h", value):
            raise ValueError("Укажите время в формате ЧЧ:ММ (UTC) или интервал, например 6h")
        return value

    @field_validator("arp_extra_hosts")
    @classmethod
    def hosts(cls, value):
        if value:
            import ipaddress
            for host in value.split(","):
                ipaddress.ip_address(host.strip())
        return value


def effective_options():
    from app.config import settings
    return {key: getattr(settings, key) for key in RuntimeOptions.model_fields}


def apply_options(values):
    from app.config import settings
    validated = RuntimeOptions.model_validate(values or {}).model_dump(exclude_unset=True)
    for key, value in validated.items():
        setattr(settings, key, value)
