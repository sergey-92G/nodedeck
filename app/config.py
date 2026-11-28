from typing import Literal
import os
from datetime import datetime, timezone
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
VERSION = "1.3.168"
DEFAULT_LISTEN_PORT = 18787
WHATS_NEW = [
    "Full TCP discovery with automatic web application cards",
    "Infrastructure categories, protocols and Wake-on-LAN controls",
    "First-run user creation and verified image delivery from GitHub Actions",
]

REPOSITORY_URL = "https://github.com/sergey-92G/nodedeck"
LOCAL_IMAGE = os.environ.get("NETDASH_IMAGE_REF", "nodedeck-local")


def _get_build_date() -> str:
    env = os.environ.get("NETDASH_BUILD_DATE", "").strip()
    if env:
        return env
    try:
        import subprocess

        result = subprocess.run(
            ["git", "-C", str(BASE_DIR), "log", "-1", "--format=%cs"],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    except Exception:
        pass
    try:
        latest = 0.0
        app_dir = BASE_DIR / "app"
        if app_dir.is_dir():
            for path in app_dir.rglob("*"):
                if path.is_file():
                    latest = max(latest, path.stat().st_mtime)
        if latest:
            return datetime.fromtimestamp(latest, tz=timezone.utc).strftime("%Y-%m-%d")
    except OSError:
        pass
    return ""


BUILD_DATE = _get_build_date()
DATA_DIR = Path(os.environ.get("NETDASH_DATA_DIR", str(BASE_DIR / "data")))
DATA_DIR.mkdir(parents=True, exist_ok=True)
SECRET_FILE = DATA_DIR / ".secret"
DEFAULT_DATABASE = DATA_DIR / "nodedeck.db"
LEGACY_DATABASE = DATA_DIR / "netdash.db"
if LEGACY_DATABASE.exists() and not DEFAULT_DATABASE.exists():
    DEFAULT_DATABASE = LEGACY_DATABASE
SECRET_KEY_PLACEHOLDER = "CHANGE-ME-set-NETDASH_SECRET_KEY-in-env"


def _read_secret_file() -> str | None:
    try:
        if SECRET_FILE.is_file():
            key = SECRET_FILE.read_text(encoding="utf-8").strip()
            if len(key) >= 16:
                return key
    except OSError:
        pass
    return None


def _is_placeholder_secret(key: str | None) -> bool:
    normalized = (key or "").strip()
    return not normalized or normalized == SECRET_KEY_PLACEHOLDER


def _persist_secret_file(key: str) -> None:
    if _is_placeholder_secret(key) or len(key.strip()) < 16:
        return
    try:
        SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
        SECRET_FILE.write_text(key.strip(), encoding="utf-8")
        if hasattr(os, "chmod"):
            os.chmod(SECRET_FILE, 0o600)
    except OSError:
        pass


def resolve_listen_port() -> int:
    """Resolve HTTP listen port from NETDASH_LISTEN_PORT only (NETDASH_PORT ignored)."""
    listen = os.environ.get("NETDASH_LISTEN_PORT", "").strip()
    port = int(listen) if listen else DEFAULT_LISTEN_PORT
    if not 1 <= port <= 65535:
        raise ValueError("NETDASH_LISTEN_PORT must be between 1 and 65535")
    return port


class Settings(BaseSettings):
    # Deployment trust anchors: deliberately not exposed through editable settings.
    public_origin: str = ""
    access_portal_origin: str = ""
    access_portal_cookie_key: str = ""
    discovery_nmap_mode: Literal["new_endpoints", "manual_only"] = "new_endpoints"
    discovery_tcp_rate: int = Field(50, ge=1, le=500, description="Maximum background TCP connections per second.")
    discovery_nmap_retry_sec: int = Field(1800, ge=60, le=86400, description="Retry delay for failed new endpoint recognition, seconds.")
    nmap_max_rate: int = Field(200, ge=10, le=10000)
    nmap_max_parallelism: int = Field(32, ge=1, le=128)
    nmap_batch_size: int = Field(8, ge=1, le=64)
    nmap_batch_timeout: int = Field(1800, ge=30, le=86400)
    secret_key: str = SECRET_KEY_PLACEHOLDER
    secret_key_from_file: bool = False
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 7
    database_url: str = f"sqlite+aiosqlite:///{DEFAULT_DATABASE}"
    scan_timeout: float = 0.8
    http_timeout: float = 3.0
    scan_concurrency: int = 80
    # Weak homelab hardware (RPi, old PC, NAS, N100): gentler scan — ON by default everywhere
    scan_safe_mode: bool = True
    scan_safe_concurrency: int = 2
    scan_safe_max_hosts: int = 16
    scan_max_hosts: int = 256
    scan_batch_delay: float = 0.4
    scan_batch_size: int = 4
    scan_chunk_size: int = 4
    scan_max_duration: float = 600.0
    scan_safe_max_duration: float = 180.0
    scan_inter_chunk_delay: float = 3.0
    # Safe mode: reject /24 and wider (NETDASH_SCAN_SAFE_BLOCK_WIDE=false to allow auto-shrink).
    scan_safe_min_prefix: int = 28
    scan_safe_max_prefix: int = 28
    scan_safe_max_subnets: int = 1
    scan_safe_block_wide: bool = True
    scan_safe_anchor: str | None = None
    default_admin_user: str = "admin"
    # One-time recovery on startup — remove env after login (see docs/first_run.md)
    reset_admin_password: str | None = None
    # Override auto-detected /24 when running in Docker bridge (e.g. 192.168.1.0/24)
    scan_cidr: str | None = None
    # Disable built-in LAN scan (QNAP dashboard) — use remote discovery agent instead
    scan_disabled: bool = False
    # Manual scan port profile: safe (default SAFE_WEB_PORTS) | popular (homelab/*arr)
    # all_tcp explicitly probes TCP 1-65535 on every selected address (manual and background).
    scan_port_profile: str = "safe"
    scan_port_catalog: dict = Field(default_factory=dict)
    # Background auto-discovery: gradual all-port probe on live hosts only (throttled batches).
    auto_discovery_all_ports: bool = False
    # Weak profile: scan two /28 chunks per cycle (heavier — off by default on 2 GB hosts).
    weak_dual_chunk: bool = False
    # Master kill switch for all background discovery schedulers (adaptive + ARP).
    discovery_enabled: bool = True
    # Startup MAC/icon enrichment pings many hosts — disable on ultra-safe / low-memory deploys.
    startup_enrich_enabled: bool = True
    # Auto-discovery: never scan a full /24 (or wider) in one cycle — rotate /28 chunks.
    auto_discovery_always_chunk: bool = True
    auto_discovery_chunk_prefix: int = 28
    # Manual scan hard limits — apply even when NETDASH_SCAN_SAFE_MODE=false (stability).
    # When true (default): POST /api/scan may use full /24; safe mode still throttles concurrency/ports.
    # Background discovery keeps /28 chunking. Set NETDASH_MANUAL_SCAN_ALLOW_FULL_CIDR=false to restore /28 block.
    manual_scan_allow_full_cidr: bool = True
    manual_scan_max_hosts: int = 256
    manual_scan_min_prefix: int = 24
    manual_scan_warn_prefix: int = 24
    manual_scan_max_concurrency: int = 32
    manual_scan_batch_delay: float = 0.15
    # Manual /24 with IPS-friendly delays needs more wall time than background /28 chunks.
    manual_scan_max_duration: float = 1800.0
    # Extra seconds per CIDR host for discovery (ping/TCP liveness) — not the popular-port phase.
    manual_scan_timeout_per_host: float = 6.0
    # Hard cap for scaled manual scan timeout (seconds). Popular+/IPS can need ~2h on dense /24.
    manual_scan_timeout_cap: float = 7200.0
    # Discovery policy: off | on_demand | scheduled | passive | adaptive
    discovery_policy: str | None = None
    # Scheduled mode: daily time UTC (03:00) or interval (24h, 6h)
    discovery_schedule: str = "03:00"
    # Passive mode: seconds between ARP table reads (default 10 min)
    passive_interval: int = 600
    # Hardware profile for adaptive discovery: auto|weak|normal|strong
    discovery_profile: str = "auto"
    # Override adaptive cycle interval (seconds); profile default if unset
    discovery_interval: int | None = None
    # Light port probe on new/stale hosts in adaptive mode
    discovery_port_probe: bool = True
    discovery_port_max_hosts: int = 5
    arp_interval: int = 300
    # Light port probe for newly seen ARP hosts only (one host at a time)
    arp_probe_new_hosts: bool = True
    arp_probe_delay: float = 2.0
    arp_probe_max_hosts: int = 3
    # LAN interface for arp-scan (-I); auto-detect via `ip route get` when unset
    arp_iface: str | None = None
    # Comma-separated IPs always probed each cycle (e.g. homelab servers)
    arp_extra_hosts: str | None = None
    # Defer first health pass to background (None = auto: true when scan_safe_mode)
    startup_health_defer: bool | None = None
    # Seconds before first health check when defer enabled (None = 30 safe / 5 normal)
    startup_health_defer_seconds: int | None = None
    # Consecutive failed health probes before marking a port service offline (anti-flap).
    health_offline_after_failures: int = 3
    # Delete offline auto-discovered services after N days (0 = disabled). UI overrides when > 0.
    stale_remove_days: int = 0
    # Seconds before first adaptive/ARP discovery cycle (portal ready first)
    discovery_startup_delay: int = 60
    # HttpOnly session cookie Secure flag — false for plain HTTP homelab (default).
    cookie_secure: bool = False
    # Expose Swagger /docs, /redoc, /openapi.json — off by default (info disclosure on host network).
    docs_enabled: bool = False
    # Mask real LAN IP in /api/network (for README screenshots only)
    demo_mode: bool = False
    # Seed example/demo services on first boot when the DB is empty (NETDASH_SEED_DEMO=true)
    seed_demo: bool = False
    # Network info tile: WAN/GeoIP lookup via ip-api.com. Tile is opt-in in Settings.
    network_wan_lookup: bool = True
    model_config = SettingsConfigDict(env_prefix="NETDASH_", env_file=("/config/netdash.env", "/config/nodedeck.env"), extra="ignore")

    @field_validator("default_admin_user", mode="before")
    @classmethod
    def _default_admin_user(cls, v: object) -> str:
        if v is None or (isinstance(v, str) and not v.strip()):
            return "admin"
        return str(v).strip()

    @field_validator("cookie_secure", mode="before")
    @classmethod
    def _cookie_secure(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("docs_enabled", mode="before")
    @classmethod
    def _docs_enabled(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("seed_demo", mode="before")
    @classmethod
    def _seed_demo(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("scan_safe_mode", mode="before")
    @classmethod
    def _scan_safe_mode(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("scan_disabled", mode="before")
    @classmethod
    def _scan_disabled(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("scan_port_profile", mode="before")
    @classmethod
    def _scan_port_profile(cls, v: object) -> str:
        allowed = {"safe", "popular", "all_listed", "all_tcp"}
        if v is None or (isinstance(v, str) and not str(v).strip()):
            return "safe"
        val = str(v).strip().lower().replace("-", "_")
        return val if val in allowed else "safe"

    @field_validator("auto_discovery_all_ports", mode="before")
    @classmethod
    def _auto_discovery_all_ports(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("weak_dual_chunk", mode="before")
    @classmethod
    def _weak_dual_chunk(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return False
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("discovery_enabled", mode="before")
    @classmethod
    def _discovery_enabled(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("startup_enrich_enabled", mode="before")
    @classmethod
    def _startup_enrich_enabled(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("auto_discovery_always_chunk", mode="before")
    @classmethod
    def _auto_discovery_always_chunk(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("auto_discovery_chunk_prefix", mode="before")
    @classmethod
    def _auto_discovery_chunk_prefix(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 28
        return max(24, min(30, int(v)))

    @field_validator("manual_scan_max_hosts", mode="before")
    @classmethod
    def _manual_scan_max_hosts(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 128
        return max(8, int(v))

    @field_validator("manual_scan_min_prefix", mode="before")
    @classmethod
    def _manual_scan_min_prefix(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 24
        return max(16, min(32, int(v)))

    @field_validator("manual_scan_warn_prefix", mode="before")
    @classmethod
    def _manual_scan_warn_prefix(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 24
        return max(16, min(32, int(v)))

    @field_validator("manual_scan_max_concurrency", mode="before")
    @classmethod
    def _manual_scan_max_concurrency(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 32
        return max(4, int(v))

    @field_validator("manual_scan_batch_delay", mode="before")
    @classmethod
    def _manual_scan_batch_delay(cls, v: object) -> float:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 0.15
        return max(0.05, float(v))

    @field_validator("manual_scan_max_duration", mode="before")
    @classmethod
    def _manual_scan_max_duration(cls, v: object) -> float:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 1800.0
        return max(60.0, float(v))

    @field_validator("manual_scan_timeout_per_host", mode="before")
    @classmethod
    def _manual_scan_timeout_per_host(cls, v: object) -> float:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 6.0
        return max(0.0, float(v))

    @field_validator("manual_scan_timeout_cap", mode="before")
    @classmethod
    def _manual_scan_timeout_cap(cls, v: object) -> float:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 7200.0
        return max(120.0, float(v))

    @field_validator("discovery_policy", mode="before")
    @classmethod
    def _discovery_policy(cls, v: object) -> str | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        from app.discovery_policy import normalize_policy

        return normalize_policy(str(v))

    @field_validator("discovery_schedule", mode="before")
    @classmethod
    def _discovery_schedule(cls, v: object) -> str:
        if v is None or (isinstance(v, str) and not v.strip()):
            return "03:00"
        return str(v).strip()

    @field_validator("passive_interval", mode="before")
    @classmethod
    def _passive_interval(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 600
        return max(300, int(v))

    @field_validator("discovery_profile", mode="before")
    @classmethod
    def _discovery_profile(cls, v: object) -> str:
        if v is None or (isinstance(v, str) and not v.strip()):
            return "auto"
        profile = str(v).strip().lower()
        return profile if profile in ("auto", "weak", "normal", "strong") else "auto"

    @field_validator("discovery_interval", mode="before")
    @classmethod
    def _discovery_interval(cls, v: object) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return max(60, int(v))

    @field_validator("discovery_port_probe", mode="before")
    @classmethod
    def _discovery_port_probe(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("discovery_port_max_hosts", mode="before")
    @classmethod
    def _discovery_port_max_hosts(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 5
        return max(1, int(v))

    @field_validator("arp_interval", mode="before")
    @classmethod
    def _arp_interval(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 300
        return max(60, int(v))

    @field_validator("arp_probe_new_hosts", mode="before")
    @classmethod
    def _arp_probe_new_hosts(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("startup_health_defer", mode="before")
    @classmethod
    def _startup_health_defer(cls, v: object) -> bool | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("startup_health_defer_seconds", mode="before")
    @classmethod
    def _startup_health_defer_seconds(cls, v: object) -> int | None:
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        return max(0, int(v))

    @field_validator("health_offline_after_failures", mode="before")
    @classmethod
    def _health_offline_after_failures(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 2
        return max(1, int(v))

    @field_validator("stale_remove_days", mode="before")
    @classmethod
    def _stale_remove_days(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 0
        return max(0, min(365, int(v)))

    @field_validator("discovery_startup_delay", mode="before")
    @classmethod
    def _discovery_startup_delay(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 60
        return max(0, int(v))

    @field_validator("scan_safe_block_wide", mode="before")
    @classmethod
    def _scan_safe_block_wide(cls, v: object) -> bool:
        if v is None or (isinstance(v, str) and not v.strip()):
            return True
        if isinstance(v, str):
            return v.strip().lower() in ("true", "1", "yes", "on")
        return bool(v)

    @field_validator("scan_chunk_size", mode="before")
    @classmethod
    def _scan_chunk_size(cls, v: object) -> int:
        if v is None or (isinstance(v, str) and not v.strip()):
            return 4
        return int(v)

    @field_validator("secret_key", mode="before")
    @classmethod
    def _secret_key(cls, v: object) -> str:
        file_key = _read_secret_file()
        if file_key:
            return file_key
        if v is None or (isinstance(v, str) and not v.strip()):
            return SECRET_KEY_PLACEHOLDER
        return str(v).strip()

    @model_validator(mode="after")
    def _finalize_secret_key(self) -> "Settings":
        file_key = _read_secret_file()
        if file_key:
            self.secret_key = file_key
            self.secret_key_from_file = True
        elif not _is_placeholder_secret(self.secret_key):
            _persist_secret_file(self.secret_key)
        if self.scan_safe_mode:
            chunk = max(1, self.scan_chunk_size)
            self.scan_batch_size = chunk
        return self

    @property
    def port(self) -> int:
        return resolve_listen_port()

    @property
    def secret_key_configured(self) -> bool:
        return not _is_placeholder_secret(self.secret_key) and len((self.secret_key or "").strip()) >= 16

    @property
    def secret_key_stable(self) -> bool:
        return self.secret_key_from_file and SECRET_FILE.is_file()

    @property
    def effective_scan_concurrency(self) -> int:
        base = self.scan_safe_concurrency if self.scan_safe_mode else self.scan_concurrency
        if not self.scan_safe_mode:
            return min(base, self.manual_scan_max_concurrency)
        return base

    @property
    def effective_scan_max_hosts(self) -> int:
        return self.scan_safe_max_hosts if self.scan_safe_mode else self.scan_max_hosts

    @property
    def effective_manual_scan_max_hosts(self) -> int:
        """Host cap for intentional POST /api/scan — not the background /28 seed limit."""
        if self.manual_scan_allow_full_cidr:
            return max(1, self.manual_scan_max_hosts)
        if self.scan_safe_mode:
            return min(self.manual_scan_max_hosts, self.scan_safe_max_hosts)
        return max(1, self.manual_scan_max_hosts)

    @property
    def effective_manual_scan_max_duration(self) -> float:
        if self.manual_scan_allow_full_cidr:
            return max(self.manual_scan_max_duration, self.effective_scan_max_duration)
        return self.effective_scan_max_duration

    def manual_scan_timeout_for_hosts(
        self,
        host_count: int,
        *,
        ports_count: int = 0,
        full_scan: bool = False,
    ) -> float:
        """Budget based on Nmap batches, bounded by the configured job limit."""
        batches = max(1, (max(0, host_count) + self.nmap_batch_size - 1) // self.nmap_batch_size)
        return min(max(self.effective_manual_scan_max_duration, batches * self.nmap_batch_timeout), self.manual_scan_timeout_cap)

    @property
    def effective_scan_max_duration(self) -> float:
        return self.scan_safe_max_duration if self.scan_safe_mode else self.scan_max_duration

    @property
    def resource_profile(self) -> str:
        """Runtime scan intensity: safe (default) or normal (NETDASH_SCAN_SAFE_MODE=false)."""
        return "safe" if self.scan_safe_mode else "normal"

    @property
    def effective_discovery_policy(self) -> str:
        from app.discovery_policy import resolve_discovery_policy
        from app.discovery_runtime import get_app_discovery_policy

        policy = resolve_discovery_policy(get_app_discovery_policy())
        if policy == "off":
            return "off"
        if not self.effective_discovery_enabled and policy in ("scheduled", "passive", "adaptive"):
            return "off"
        return policy

    @property
    def discovery_env_locked(self) -> bool:
        """True when NETDASH_DISCOVERY_ENABLED or NETDASH_DISCOVERY_POLICY is set in env."""
        from app.discovery_policy import policy_env_locked

        raw = os.environ.get("NETDASH_DISCOVERY_ENABLED")
        return (raw is not None and bool(str(raw).strip())) or policy_env_locked()

    @property
    def effective_discovery_enabled(self) -> bool:
        """Honour NETDASH_DISCOVERY_ENABLED env; UI/DB toggle; auto-off on <~2.1 GB RAM when unset."""
        raw = os.environ.get("NETDASH_DISCOVERY_ENABLED")
        if raw is not None and str(raw).strip():
            return str(raw).strip().lower() in ("true", "1", "yes", "on")
        from app.discovery_runtime import get_app_discovery_enabled

        app_pref = get_app_discovery_enabled()
        if app_pref is not None and not app_pref:
            return False
        if not self.discovery_enabled:
            return False
        try:
            with open("/proc/meminfo", encoding="utf-8") as fh:
                for line in fh:
                    if line.startswith("MemTotal:"):
                        mem_kb = int(line.split()[1])
                        if mem_kb < 2_100_000:
                            return False
                        break
        except OSError:
            pass
        return True

    @property
    def adaptive_discovery_enabled(self) -> bool:
        return (
            self.effective_discovery_enabled
            and not self.scan_disabled
            and self.effective_discovery_policy == "adaptive"
        )

    @property
    def passive_discovery_enabled(self) -> bool:
        return (
            self.effective_discovery_enabled
            and not self.scan_disabled
            and self.effective_discovery_policy == "passive"
        )

    @property
    def scheduled_discovery_enabled(self) -> bool:
        return (
            self.effective_discovery_enabled
            and not self.scan_disabled
            and self.effective_discovery_policy == "scheduled"
        )

    @property
    def on_demand_discovery(self) -> bool:
        return self.effective_discovery_policy == "on_demand"

    @property
    def auto_discovery_enabled(self) -> bool:
        return (
            self.adaptive_discovery_enabled
            or self.arp_discovery_enabled
            or self.passive_discovery_enabled
            or self.scheduled_discovery_enabled
        )

    @property
    def effective_startup_health_defer(self) -> bool:
        if self.startup_health_defer is not None:
            return self.startup_health_defer
        return self.scan_safe_mode

    @property
    def effective_startup_health_defer_seconds(self) -> int:
        if self.startup_health_defer_seconds is not None:
            return self.startup_health_defer_seconds
        return 90 if self.scan_safe_mode else 5

    @property
    def effective_discovery_startup_delay(self) -> int:
        if self.discovery_startup_delay != 60:
            return self.discovery_startup_delay
        return 180 if self.scan_safe_mode else 60

    @property
    def effective_startup_enrich_enabled(self) -> bool:
        if not self.startup_enrich_enabled:
            return False
        return self.effective_discovery_enabled

    @property
    def health_check_concurrency(self) -> int:
        return 2 if self.scan_safe_mode else 10

    @property
    def scan_identify_concurrency(self) -> int:
        return 2 if self.scan_safe_mode else 20

    @property
    def effective_scan_batch_size(self) -> int:
        if self.scan_safe_mode:
            return max(1, self.scan_chunk_size)
        return self.scan_batch_size


settings = Settings()
