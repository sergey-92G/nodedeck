from typing import Annotated
from app.branding import PROJECT_AUTHOR_NAME
from app.device_schemas import DeviceSpec
from typing import Literal
from typing_extensions import TypedDict


from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.scanner import normalize_scan_cidr_list, parse_scan_cidrs


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginRequest(BaseModel):
    username: str
    password: str


class SetupRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=72)
    password_confirm: str
    scan_cidr: str = Field(min_length=1, max_length=64)

    @field_validator("scan_cidr")
    @classmethod
    def validate_setup_network(cls, value: str) -> str:
        import ipaddress
        try:
            network = ipaddress.ip_network(value.strip(), strict=False)
        except ValueError:
            raise ValueError("Укажите IPv4-подсеть, например 192.168.10.0/24") from None
        if network.version != 4 or network.prefixlen < 24:
            raise ValueError("Выберите IPv4-подсеть /24 или меньше, например 192.168.10.0/24")
        if network.is_loopback or network.is_multicast or network.is_unspecified or network.is_link_local:
            raise ValueError("Укажите подсеть локальной сети")
        return str(network)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_password(self):
        if len(self.password.encode("utf-8")) > 72:
            raise ValueError("Пароль не должен превышать 72 байта в UTF-8")
        if not self.password.strip():
            raise ValueError("Пароль не должен состоять только из пробелов")
        if self.password != self.password_confirm:
            raise ValueError("Пароли не совпадают")
        return self


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Пароль не должен превышать 72 байта в UTF-8")
        if not value.strip():
            raise ValueError("Пароль не должен состоять только из пробелов")
        return value


class UserMe(BaseModel):
    username: str
    access_token: str | None = None


class ServiceLinkInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=2048)

    @field_validator("url")
    @classmethod
    def validate_url(cls, value):
        from urllib.parse import urlsplit
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None or parsed.password is not None:
            raise ValueError("Укажите HTTP- или HTTPS-ссылку без логина и пароля")
        parsed.port
        if any(char.isspace() or ord(char) < 32 for char in value):
            raise ValueError("Адрес ссылки содержит пробелы")
        return value


class ServiceCreate(BaseModel):
    mcp_enabled: bool = False
    links: list[ServiceLinkInput] = Field(default_factory=list, max_length=50)
    primary_action: Literal["auto", "open", "copy"] = "auto"
    name: str
    url: str
    icon: str = "globe"
    icon_url: str | None = None
    description: str | None = None
    pinned: bool = False
    has_login: bool = False


class IconUploadResponse(BaseModel):
    url: str


class ServiceUpdate(BaseModel):
    mcp_enabled: bool = False
    links: list[ServiceLinkInput] = Field(default_factory=list, max_length=50)
    primary_action: Literal["auto", "open", "copy"] = "auto"
    name: str | None = None
    url: str | None = None
    icon: str | None = None
    icon_url: str | None = None
    description: str | None = None
    pinned: bool | None = None
    has_login: bool | None = None
    service_notes: str | None = None
    mac_address: str | None = None
    wol_enabled: bool | None = None
    wol_port: int | None = None
    sol_port: int | None = None
    broadcast_ip: str | None = None


class ServiceIdentifyRequest(BaseModel):
    name: str | None = None
    url: str | None = None
    icon: str | None = None
    icon_url: str | None = None
    description: str | None = None
    has_login: bool | None = None


class ServiceIdentifySuggestion(BaseModel):
    name: str | None = None
    url: str | None = None
    icon: str | None = None
    icon_url: str | None = None
    description: str | None = None
    has_login: bool | None = None


class ServiceIdentifyResponse(BaseModel):
    matched: bool
    confidence: str
    matched_by: list[str] = Field(default_factory=list)
    heuristics: list[str] = Field(default_factory=list)
    changed_fields: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    note: str | None = None
    suggestion: ServiceIdentifySuggestion


class EnrichRequest(BaseModel):
    service_ids: list[Annotated[int, Field(gt=0)]] = Field(min_length=1, max_length=100)


class HealthCheckRequest(BaseModel):
    service_ids: list[int] | None = Field(default=None, min_length=1, max_length=10000)


class CardCredentialReference(BaseModel):
    id: int
    name: str
    automatic: bool


class ServiceOut(BaseModel):
    credential_links: list[CardCredentialReference] = Field(default_factory=list)
    credential_counts: dict[str, int] = Field(default_factory=dict)
    mcp_enabled: bool = False
    links: list[ServiceLinkInput] = Field(default_factory=list, max_length=50)
    availability: dict = Field(default_factory=dict)
    primary_action: Literal["auto", "open", "copy"] = "auto"
    id: int
    name: str
    url: str
    host: str
    port: int
    protocol: str
    icon: str
    icon_url: str | None = None
    description: str | None
    auto_discovered: bool
    customized: bool = False
    has_login: bool
    pinned: bool
    is_online: bool = True
    health_detail: str | None = None
    last_seen: datetime
    last_checked: datetime | None = None
    service_notes: str | None = None
    mac_address: str | None = None
    wol_enabled: bool = False
    wol_port: int | None = None
    sol_port: int | None = None
    broadcast_ip: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ScanRequest(BaseModel):
    port_profile: str | None = Field(default=None, max_length=64)
    cidr: str | None = Field(
        default=None,
        max_length=4096,
        description="IP-адреса, CIDR и диапазоны IP-IP через запятую или перевод строки",
    )
    full_scan: bool = Field(
        default=False,
        description="Проверять расширенный список популярных портов (не все 1–65535)",
    )
    quick_scan: bool | None = Field(
        default=None,
        description="Быстрая проверка шлюза, ARP и известных устройств; автоматический выбор для Docker bridge и щадящего режима",
    )

    ports: list[int] | None = Field(default=None, min_length=1, max_length=65535)

    @field_validator("ports", mode="before")
    @classmethod
    def validate_ports(cls, value):
        if value is None:
            return None
        if isinstance(value, str):
            ports = set()
            for item in value.split(','):
                bounds = item.strip().split('-')
                if len(bounds) not in (1, 2) or any(not part.strip().isdigit() for part in bounds):
                    raise ValueError("Укажите порты через запятую или диапазон, например 80,443,8000-8100")
                first, last = int(bounds[0]), int(bounds[-1])
                if not 1 <= first <= last <= 65535:
                    raise ValueError("Порты должны быть в диапазоне 1–65535")
                ports.update(range(first, last + 1))
            return sorted(ports)
        if not isinstance(value, list) or any(type(port) is not int or not 1 <= port <= 65535 for port in value):
            raise ValueError("Порты должны быть целыми числами от 1 до 65535")
        return sorted(set(value))

    @field_validator("cidr")
    @classmethod
    def validate_cidr(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parse_scan_cidrs(value)
        return normalize_scan_cidr_list(value)


class ProbeRequest(BaseModel):
    host: str = Field(description="IP lub hostname jednego serwisu")
    port: int = Field(ge=1, le=65535, description="Port TCP")
    protocol: str = Field(
        default="auto",
        description="auto | http | https | tcp",
    )
    add: bool = Field(default=True, description="Добавить или обновить результат в базе сервисов")

    @field_validator("host")
    @classmethod
    def validate_host(cls, value: str) -> str:
        from app.scanner import normalize_probe_host

        return normalize_probe_host(value)

    @field_validator("protocol")
    @classmethod
    def validate_protocol(cls, value: str) -> str:
        proto = (value or "auto").strip().lower()
        if proto not in {"auto", "http", "https", "tcp"}:
            raise ValueError("Допустимые протоколы: auto, http, https, tcp")
        return proto


class ProbeResponse(BaseModel):
    host: str
    port: int
    open: bool
    tcp_status: str
    protocol: str | None = None
    name: str | None = None
    url: str | None = None
    icon: str | None = None
    icon_url: str | None = None
    description: str | None = None
    has_login: bool = False
    status_code: int | None = None
    identified: bool = False
    added: bool = False
    updated: bool = False
    service_id: int | None = None
    message: str | None = None


class ScanActivity(BaseModel):
    hosts: list[str]
    ports: list[int]
    kind: str


class ScanStatus(BaseModel):
    can_repeat: bool = False
    activity: list[ScanActivity] = Field(default_factory=list)
    id: int
    cidr: str
    status: str
    found_count: int
    progress_phase: str = ""
    progress_current: int = 0
    progress_total: int = 0
    error_message: str | None = None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DiscoveryPortEntry(BaseModel):
    port: int = Field(ge=1, le=65535)
    service: str | None = None


class DiscoveryHostEntry(BaseModel):
    ip: str
    mac: str | None = None
    hostname: str | None = None
    ports: list[DiscoveryPortEntry] | None = None
    online: bool | None = True


class DiscoveryImportRequest(BaseModel):
    source: str = "agent"
    hostname: str | None = Field(default=None, description="Имя узла агента (источник импорта)")
    hosts: list[DiscoveryHostEntry]
    mark_missing_offline: bool = False


class DiscoveryImportResult(BaseModel):
    ok: bool
    source: str
    source_hostname: str | None = None
    hosts_received: int = 0
    hosts_imported: int = 0
    created: int = 0
    updated: int = 0
    marked_offline: int = 0
    skipped: int = 0
    imported_at: datetime


class NetworkInfo(BaseModel):
    local_network: str
    local_ip: str
    docker_bridge: bool = False
    scan_cidr_configured: bool = False
    ping_available: bool = True
    scan_safe_mode: bool = True
    scan_disabled: bool = False
    scan_port_profile: str = "safe"
    discovery_enabled: bool = True
    discovery_policy: str = "on_demand"
    resource_profile: str = "safe"
    detected_cidrs: list[str] = Field(default_factory=list)
    env_scan_cidr: str | None = None
    scan_safe_min_prefix: int = 28
    scan_max_hosts: int = 16
    scan_chunk_size: int = 4
    manual_scan_allow_full_cidr: bool = True
    manual_scan_max_hosts: int = 256
    manual_scan_warn_prefix: int = 24
    auto_discovery_all_ports: bool = True
    discovery_last_import_at: datetime | None = None
    discovery_last_import_source: str | None = None
    discovery_last_import_hosts: int | None = None
    arp_interval_sec: int | None = None
    arp_last_cycle_at: datetime | None = None
    arp_last_cycle_hosts: int | None = None
    discovery_profile: str | None = None
    discovery_status_line: str | None = None
    discovery_current_tier: str | None = None
    discovery_interval_sec: int | None = None
    discovery_chunk_index: int | None = None
    discovery_chunk_index_secondary: int | None = None
    discovery_chunk_total: int | None = None
    discovery_services_found: int | None = None
    discovery_method: str | None = None


class NetworkDiagnostics(BaseModel):
    local_network: str
    local_ip: str
    docker_bridge: bool
    ping_available: bool
    scan_cidr_env: str | None = None
    scan_cidr_settings: str | None = None
    resolved_cidrs: list[str] = Field(default_factory=list)
    scan_ready: bool = False
    hint: str = ""


class AppSettingsOut(BaseModel):
    runtime_options: dict = Field(default_factory=dict)
    discovery_policy_env_locked: bool = False
    title: str
    subtitle: str
    theme: str = "midnight"
    accent_color: str
    author_name: str = PROJECT_AUTHOR_NAME
    author_bio: str = ""
    author_url: str = ""
    about_project: str = ""
    footer_text: str = ""
    scan_cidr_default: str | None = None
    full_scan_default: bool = False
    host_scan_ports: str = "22,445,3389,5900"
    host_only_entries: bool = True
    show_vault: bool = True
    show_notes: bool = True
    show_about: bool = False
    show_clock: bool = True
    show_stats: bool = True
    show_network: bool = False
    services_columns: str = "normal"
    show_service_urls: bool = True
    show_ports: bool = True
    default_access_filter: str = "all"
    card_style: str = "detailed"
    home_show_discovered_apps: bool = True
    pinned_card_size: str = "medium"
    custom_css: str | None = None
    favicon_url: str | None = None
    use_custom_logo: bool = False
    custom_logo_url: str | None = None
    wol_broadcast_ip: str = "255.255.255.255"
    wol_port: int = 9
    sol_port: int = 9
    arp_scan_enabled: bool = True
    health_check_enabled: bool = True
    health_check_interval: int = 60
    stale_remove_days: int = 0
    discovery_enabled: bool = True
    discovery_policy: str | None = None
    discovery_env_locked: bool = False
    discovery_effective: bool = True
    discovery_policy_effective: str = "on_demand"
    discovery_last_import_at: datetime | None = None
    discovery_last_import_source: str | None = None
    discovery_last_import_hosts: int | None = None

    model_config = ConfigDict(from_attributes=True)


class AppSettingsUpdate(BaseModel):
    runtime_options: dict | None = None

    @field_validator("runtime_options")
    @classmethod
    def validate_runtime_options(cls, value):
        from app.runtime_options import RuntimeOptions
        if value is None:
            raise ValueError("Параметры выполнения должны быть объектом")
        return RuntimeOptions.model_validate(value).model_dump(exclude_unset=True)

    title: str | None = None
    subtitle: str | None = None
    theme: str | None = None
    accent_color: str | None = None
    author_name: str | None = None
    author_bio: str | None = None
    author_url: str | None = None
    about_project: str | None = None
    footer_text: str | None = None
    scan_cidr_default: str | None = None
    full_scan_default: bool | None = None
    host_scan_ports: str | None = None
    host_only_entries: bool | None = None
    show_vault: bool | None = None
    show_notes: bool | None = None
    show_about: bool | None = None
    show_clock: bool | None = None
    show_stats: bool | None = None
    show_network: bool | None = None
    services_columns: str | None = None
    show_service_urls: bool | None = None
    show_ports: bool | None = None
    default_access_filter: str | None = None
    card_style: str | None = None
    home_show_discovered_apps: bool | None = None
    pinned_card_size: str | None = None
    custom_css: str | None = None
    favicon_url: str | None = None
    use_custom_logo: bool | None = None
    custom_logo_url: str | None = None
    wol_broadcast_ip: str | None = None
    wol_port: int | None = None
    sol_port: int | None = None
    arp_scan_enabled: bool | None = None
    health_check_enabled: bool | None = None
    health_check_interval: int | None = None
    stale_remove_days: int | None = None
    discovery_enabled: bool | None = None
    discovery_policy: str | None = None

    @field_validator("health_check_interval", "stale_remove_days", "wol_port", "sol_port")
    @classmethod
    def validate_numeric_setting(cls, value, info):
        low, high = {"health_check_interval": (10, 86400), "stale_remove_days": (0, 36500),
                     "wol_port": (1, 65535), "sol_port": (1, 65535)}[info.field_name]
        if value is None or not low <= value <= high:
            raise ValueError(f"Введите значение от {low} до {high}")
        return value

    @field_validator("host_scan_ports")
    @classmethod
    def validate_host_ports(cls, value):
        if value is None or not value.strip():
            raise ValueError("Укажите список портов через запятую")
        if any(not p.strip().isdigit() or not 1 <= int(p) <= 65535 for p in value.split(",")):
            raise ValueError("Номера портов должны быть от 1 до 65535")
        return value

    @field_validator("wol_broadcast_ip")
    @classmethod
    def validate_broadcast(cls, value):
        from ipaddress import IPv4Address
        return str(IPv4Address(value))

    @field_validator("theme", "services_columns", "card_style", "pinned_card_size", "default_access_filter")
    @classmethod
    def validate_choice(cls, value, info):
        choices = {"theme": {"midnight", "ocean", "ember", "nord", "light", "homer"},
                   "services_columns": {"compact", "normal", "comfortable"},
                   "card_style": {"compact", "detailed"},
                   "pinned_card_size": {"classic", "classic-sm", "medium", "compact", "compact-big"},
                   "default_access_filter": {"all", "login", "public", "wol", "pinned"}}
        if value not in choices[info.field_name]:
            raise ValueError("Недопустимое значение параметра")
        return value

    @field_validator("discovery_policy")
    @classmethod
    def validate_discovery_policy(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        from app.discovery_policy import normalize_policy
        from app.discovery_policy import VALID_POLICIES
        if value not in VALID_POLICIES:
            raise ValueError("Неподдерживаемый режим обнаружения")
        return normalize_policy(value)

    @field_validator("scan_cidr_default")
    @classmethod
    def validate_scan_cidr_default(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        parse_scan_cidrs(value)
        return normalize_scan_cidr_list(value)


class PowerActionResult(BaseModel):
    ok: bool
    action: str
    message: str


class ArpScanRequest(BaseModel):
    cidr: str | None = Field(default=None, description="Необязательная подсеть CIDR; по умолчанию локальная сеть /24")


class ArpDeviceOut(BaseModel):
    ip: str
    mac: str
    hostname: str | None = None


class ArpLookupOut(BaseModel):
    ip: str
    mac: str | None = None
    found: bool = False


class ApiKeyCreate(BaseModel):
    name: str
    secret: str
    service: str = "Другое"
    username: str | None = None
    url: str | None = None
    notes: str | None = None
    pinned: bool = False


class ApiKeyUpdate(BaseModel):
    name: str | None = None
    secret: str | None = None
    service: str | None = None
    username: str | None = None
    url: str | None = None
    notes: str | None = None
    pinned: bool | None = None


class ApiKeyOut(BaseModel):
    id: int
    name: str
    service: str
    secret_masked: str
    secret_hint: str
    username: str | None
    url: str | None
    notes: str | None
    pinned: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ApiKeyReveal(BaseModel):
    secret: str


class NoteCreate(BaseModel):
    title: str
    content: str = ""
    color: str = "green"
    pinned: bool = False


class NoteUpdate(BaseModel):
    title: str | None = None
    content: str | None = None
    color: str | None = None
    pinned: bool | None = None


class NoteOut(BaseModel):
    id: int
    title: str
    content: str
    color: str
    pinned: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


BACKUP_FORMAT = "netdash-backup"
BACKUP_FORMAT_VERSION = 1


class ProtocolDetection(TypedDict, total=False):
    confidence: str
    evidence: str
    scanner: str
    nmap: dict[str, str]


class SettingsBackupService(BaseModel):
    links: list[ServiceLinkInput] = Field(default_factory=list, max_length=50)
    manual_group: str | None = Field(default=None, min_length=1, max_length=64)
    detection: ProtocolDetection = Field(default_factory=dict)
    primary_action: Literal["auto", "open", "copy"] = "auto"
    name: str
    url: str
    host: str | None = None
    port: int | None = None
    protocol: str = "http"
    icon: str = "globe"
    icon_url: str | None = None
    description: str | None = None
    auto_discovered: bool = False
    has_login: bool = False
    pinned: bool = False
    service_notes: str | None = None
    mac_address: str | None = None
    wol_enabled: bool = False
    wol_port: int | None = None
    sol_port: int | None = None
    broadcast_ip: str | None = None


class SettingsBackupApiKey(BaseModel):
    public_key: str | None = None
    kind: Literal["password", "token", "api_key", "ssh"] = "token"
    passphrase: str | None = None
    service_urls: list[str] = Field(default_factory=list)
    name: str
    secret: str
    service: str = "Другое"
    username: str | None = None
    url: str | None = None
    notes: str | None = None
    pinned: bool = False


class SettingsBackupNote(BaseModel):
    title: str
    content: str = ""
    color: str = "green"
    pinned: bool = False


from app.hosts import HostNameSpec


class SettingsBackupOut(BaseModel):
    host_names: list[HostNameSpec] = Field(default_factory=list)
    service_groups: list[str] = Field(default_factory=list)
    service_group_parents: dict[str, str] = Field(default_factory=dict)
    devices: list[DeviceSpec] = Field(default_factory=list)
    format: str = BACKUP_FORMAT
    format_version: int = BACKUP_FORMAT_VERSION
    app_version: str
    exported_at: datetime
    settings: AppSettingsOut
    services: list[SettingsBackupService]
    api_keys: list[SettingsBackupApiKey]
    notes: list[SettingsBackupNote]


class SettingsImportRequest(BaseModel):
    host_names: list[HostNameSpec] = Field(default_factory=list)
    service_groups: list[str] = Field(default_factory=list)
    service_group_parents: dict[str, str] = Field(default_factory=dict)
    devices: list[DeviceSpec] | None = None
    format: str
    format_version: int
    settings: AppSettingsOut
    services: list[SettingsBackupService] = Field(default_factory=list)
    api_keys: list[SettingsBackupApiKey] = Field(default_factory=list)
    notes: list[SettingsBackupNote] = Field(default_factory=list)


class UpdateCheckOut(BaseModel):
    checked_at: str | None = None
    phase: str | None = None
    automation: dict = Field(default_factory=dict)
    last_auto: dict = Field(default_factory=dict)
    current_version: str
    current_commit: str | None = None
    latest_commit: str | None = None
    update_available: bool = False
    update_apply_available: bool = False
    operation: str = "idle"


class UpdateApplyIn(BaseModel):
    backup: bool
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")


class UpdateApplyOut(BaseModel):
    ok: bool
    message: str
