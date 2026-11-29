from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String, Text, JSON, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.branding import PRODUCT_NAME, PROJECT_AUTHOR_NAME, PROJECT_AUTHOR_URL
from app.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class Service(Base):
    __tablename__ = "services"

    mcp_access: Mapped["ServiceMcpAccess | None"] = relationship(
        lazy="selectin", cascade="all, delete-orphan", uselist=False
    )

    @property
    def mcp_enabled(self):
        return bool(self.__dict__.get("mcp_access") and self.mcp_access.enabled)

    @mcp_enabled.setter
    def mcp_enabled(self, value):
        if self.__dict__.get("mcp_access") is None:
            self.mcp_access = ServiceMcpAccess(enabled=bool(value))
        else:
            self.mcp_access.enabled = bool(value)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(512))
    host: Mapped[str] = mapped_column(String(64), index=True)
    port: Mapped[int] = mapped_column(Integer)
    protocol: Mapped[str] = mapped_column(String(16), default="http")
    detection: Mapped[dict] = mapped_column(JSON, default=dict)

    action_preference: Mapped["ServiceActionPreference | None"] = relationship(
        lazy="selectin", cascade="all, delete-orphan", uselist=False
    )

    @property
    def primary_action(self):
        return self.action_preference.action if self.action_preference else "auto"

    @primary_action.setter
    def primary_action(self, value):
        self.action_preference = ServiceActionPreference(action=value)

    link_entries: Mapped[list["ServiceLink"]] = relationship(
        lazy="selectin", cascade="all, delete-orphan", order_by="ServiceLink.id"
    )

    @property
    def links(self):
        return [{"name": entry.name, "url": entry.url} for entry in self.link_entries]

    @links.setter
    def links(self, values):
        unique = {}
        for item in values:
            unique.setdefault(item["url"], item)
        self.link_entries = [ServiceLink(name=item["name"], url=item["url"]) for item in unique.values()]

    icon: Mapped[str] = mapped_column(String(64), default="globe")
    icon_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    auto_discovered: Mapped[bool] = mapped_column(Boolean, default=True)
    customized: Mapped[bool] = mapped_column(Boolean, default=False)
    has_login: Mapped[bool] = mapped_column(Boolean, default=False)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    is_online: Mapped[bool] = mapped_column(Boolean, default=True)
    health_fail_streak: Mapped[int] = mapped_column(Integer, default=0)
    health_detail: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    service_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    mac_address: Mapped[str | None] = mapped_column(String(17), nullable=True)
    wol_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    wol_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sol_port: Mapped[int | None] = mapped_column(Integer, nullable=True)
    broadcast_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class ServiceLink(Base):
    __tablename__ = "service_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(128))
    url: Mapped[str] = mapped_column(String(2048))


class ServiceActionPreference(Base):
    __tablename__ = "service_action_preferences"
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)
    action: Mapped[str] = mapped_column(String(8), default="auto")


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    host: Mapped[str] = mapped_column(String(64), unique=True)
    mac_address: Mapped[str] = mapped_column(String(17), unique=True)
    netmask: Mapped[str] = mapped_column(String(15), default="255.255.255.0")
    wol_port: Mapped[int] = mapped_column(Integer, default=9)
    check_ports: Mapped[list] = mapped_column(JSON, default=list)
    wake_timeout: Mapped[int] = mapped_column(Integer, default=120)
    description: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(64), default="manual")
    status: Mapped[str] = mapped_column(String(32), default="unknown")
    last_checked: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_action_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    action_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class DeviceAction(Base):
    __tablename__ = "device_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    device_id: Mapped[int] = mapped_column(Integer, index=True)
    device_name: Mapped[str] = mapped_column(String(128))
    action: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    message: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class ApiKey(Base):
    __tablename__ = "api_keys"

    mcp_access: Mapped["CredentialMcpAccess | None"] = relationship(
        lazy="selectin", cascade="all, delete-orphan", uselist=False
    )

    @property
    def mcp_enabled(self):
        return bool(self.__dict__.get("mcp_access") and self.mcp_access.enabled)

    @mcp_enabled.setter
    def mcp_enabled(self, value):
        if self.__dict__.get("mcp_access") is None:
            self.mcp_access = CredentialMcpAccess(enabled=bool(value))
        else:
            self.mcp_access.enabled = bool(value)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    service: Mapped[str] = mapped_column(String(64), default="Другое")
    secret_encrypted: Mapped[str] = mapped_column(Text)
    secret_hint: Mapped[str] = mapped_column(String(16))
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Note(Base):
    __tablename__ = "notes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    content: Mapped[str] = mapped_column(Text, default="")
    color: Mapped[str] = mapped_column(String(16), default="green")
    pinned: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


DEFAULT_ABOUT_PROJECT = (
    f"{PRODUCT_NAME} сканирует локальную сеть, распознаёт веб-приложения, "
    "подбирает значки сервисов (Jellyfin, Grafana, Plex…), определяет наличие формы входа "
    "и предоставляет зашифрованное хранилище API-ключей и заметки. "
    "Обнаруженные приложения появляются на панели автоматически."
)


class AppSettings(Base):
    runtime_options: Mapped[dict] = mapped_column(JSON, default=dict)
    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(64), default=PRODUCT_NAME)
    subtitle: Mapped[str] = mapped_column(String(256), default="Домашняя инфраструктура с автоматическим обнаружением сервисов")
    theme: Mapped[str] = mapped_column(String(16), default="midnight")
    accent_color: Mapped[str] = mapped_column(String(16), default="#22c55e")
    language: Mapped[str] = mapped_column(String(8), default="pl")
    author_name: Mapped[str] = mapped_column(String(64), default=PROJECT_AUTHOR_NAME)
    author_bio: Mapped[str] = mapped_column(Text, default="")
    author_url: Mapped[str] = mapped_column(String(256), default=PROJECT_AUTHOR_URL)
    about_project: Mapped[str] = mapped_column(Text, default=DEFAULT_ABOUT_PROJECT)
    footer_text: Mapped[str] = mapped_column(String(256), default="")
    scan_cidr_default: Mapped[str | None] = mapped_column(String(512), nullable=True)
    full_scan_default: Mapped[bool] = mapped_column(Boolean, default=False)
    host_scan_ports: Mapped[str] = mapped_column(String(128), default="22,445,3389,5900")
    host_only_entries: Mapped[bool] = mapped_column(Boolean, default=True)
    show_vault: Mapped[bool] = mapped_column(Boolean, default=True)
    show_notes: Mapped[bool] = mapped_column(Boolean, default=True)
    show_about: Mapped[bool] = mapped_column(Boolean, default=False)
    show_clock: Mapped[bool] = mapped_column(Boolean, default=True)
    show_stats: Mapped[bool] = mapped_column(Boolean, default=True)
    services_columns: Mapped[str] = mapped_column(String(16), default="normal")
    show_service_urls: Mapped[bool] = mapped_column(Boolean, default=True)
    show_ports: Mapped[bool] = mapped_column(Boolean, default=True)
    default_access_filter: Mapped[str] = mapped_column(String(16), default="all")
    card_style: Mapped[str] = mapped_column(String(16), default="detailed")
    home_show_discovered_apps: Mapped[bool] = mapped_column(Boolean, default=True)
    pinned_card_size: Mapped[str] = mapped_column(String(16), default="medium")
    custom_css: Mapped[str | None] = mapped_column(Text, nullable=True)
    favicon_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    use_custom_logo: Mapped[bool] = mapped_column(Boolean, default=False)
    custom_logo_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    wol_broadcast_ip: Mapped[str] = mapped_column(String(64), default="255.255.255.255")
    wol_port: Mapped[int] = mapped_column(Integer, default=9)
    sol_port: Mapped[int] = mapped_column(Integer, default=9)
    arp_scan_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    health_check_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    health_check_interval: Mapped[int] = mapped_column(Integer, default=60)
    stale_remove_days: Mapped[int] = mapped_column(Integer, default=0)
    discovery_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    discovery_policy: Mapped[str | None] = mapped_column(String(32), nullable=True)
    discovery_last_import_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    discovery_last_import_source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    discovery_last_import_hosts: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Set true after the admin changes their password in-app; blocks env password sync on restart.
    admin_password_user_set: Mapped[bool] = mapped_column(Boolean, default=False)
    # Optional "Network" tile (LAN/WAN/charts). Opt-in (WAN does an external GeoIP lookup).
    show_network: Mapped[bool] = mapped_column(Boolean, default=False)


class ScanJob(Base):
    __tablename__ = "scan_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cidr: Mapped[str] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    found_count: Mapped[int] = mapped_column(Integer, default=0)
    progress_phase: Mapped[str] = mapped_column(String(32), default="")
    progress_current: Mapped[int] = mapped_column(Integer, default=0)
    progress_total: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    parameters: Mapped["ScanParameters | None"] = relationship(lazy="selectin", cascade="all, delete-orphan", uselist=False)

    @property
    def can_repeat(self) -> bool:
        return self.parameters is not None


class ScanParameters(Base):
    __tablename__ = "scan_parameters"

    job_id: Mapped[int] = mapped_column(ForeignKey("scan_jobs.id", ondelete="CASCADE"), primary_key=True)
    cidrs: Mapped[list[str]] = mapped_column(JSON)
    ports: Mapped[list[int]] = mapped_column(JSON)
    full_scan: Mapped[bool] = mapped_column(Boolean)
    quick_scan: Mapped[bool] = mapped_column(Boolean)


class ScanFinding(Base):
    __tablename__ = "scan_findings"

    job_id: Mapped[int] = mapped_column(ForeignKey("scan_jobs.id", ondelete="CASCADE"), primary_key=True)
    host: Mapped[str] = mapped_column(String(255), primary_key=True)
    port: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    protocol: Mapped[str] = mapped_column(String(32))
    url: Mapped[str] = mapped_column(Text)


class ServiceMcpAccess(Base):
    __tablename__ = "service_mcp_access"
    service_id: Mapped[int] = mapped_column(ForeignKey("services.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)


class CredentialMcpAccess(Base):
    __tablename__ = "credential_mcp_access"
    key_id: Mapped[int] = mapped_column(ForeignKey("api_keys.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
