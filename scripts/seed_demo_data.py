"""Insert fake demo data for README screenshots (never use on production)."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEMO_NETWORK_IP = "192.0.2.5"
DEMO_NETWORK_CIDR = "192.0.2.0/24"

DEMO_SERVICES = [
    {
        "name": "Grafana Demo",
        "url": "http://grafana.example.test:3000",
        "host": "grafana.example.test",
        "port": 3000,
        "icon": "grafana",
        "pinned": True,
        "has_login": True,
        "protocol": "http",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "Home Assistant",
        "url": "http://ha.example.test:8123",
        "host": "ha.example.test",
        "port": 8123,
        "icon": "homeassistant",
        "pinned": True,
        "has_login": True,
        "protocol": "http",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "Proxmox",
        "url": "https://proxmox.example.test:8006",
        "host": "proxmox.example.test",
        "port": 8006,
        "icon": "proxmox",
        "pinned": True,
        "has_login": True,
        "protocol": "https",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "Jellyfin",
        "url": "http://192.0.2.20:8096",
        "host": "192.0.2.20",
        "port": 8096,
        "icon": "jellyfin",
        "pinned": True,
        "has_login": True,
        "protocol": "http",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "Portainer",
        "url": "http://192.0.2.30:9000",
        "host": "192.0.2.30",
        "port": 9000,
        "icon": "docker",
        "pinned": False,
        "has_login": True,
        "protocol": "http",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "n8n",
        "url": "http://automation.example.test:5678",
        "host": "automation.example.test",
        "port": 5678,
        "icon": "n8n",
        "pinned": False,
        "has_login": True,
        "protocol": "http",
        "is_online": True,
        "auto_discovered": True,
    },
    {
        "name": "Plex",
        "url": "http://192.0.2.21:32400",
        "host": "192.0.2.21",
        "port": 32400,
        "icon": "plex",
        "pinned": False,
        "has_login": True,
        "protocol": "http",
        "is_online": False,
        "auto_discovered": True,
    },
]

DEMO_KEYS = [
    {
        "name": "Demo API (standalone)",
        "secret": "demo-only-standalone",
        "service": "API",
        "username": "demo",
        "notes": "Read-only demo key",
        "pinned": True,
    },
    {
        "name": "Grafana API (demo)",
        "secret": "demo-only-grafana",
        "service": "Grafana",
        "url": "http://grafana.example.test:3000",
        "username": "admin",
        "notes": "Dashboard import token",
        "pinned": False,
    },
]

DEMO_NOTES = [
    {
        "title": "Demo network",
        "content": "**Gateway:** 192.0.2.1\n- VLAN 10: IoT\n- VLAN 20: Media",
        "color": "blue",
        "pinned": True,
    },
    {
        "title": "Backup schedule",
        "content": "Daily at 03:00 — demo NAS + cloud sync",
        "color": "green",
        "pinned": False,
    },
]


async def seed_demo_data() -> None:
    from sqlalchemy import select

    from app.database import async_session
    from app.models import ApiKey, AppSettings, Note, Service
    from app.vault import encrypt_secret

    async with async_session() as db:
        for model in (Service, ApiKey, Note):
            if await db.scalar(select(model.id).limit(1)) is not None:
                raise SystemExit("Заполнение демо отменено: в базе уже есть карточки, записи хранилища или заметки.")

        for svc in DEMO_SERVICES:
            db.add(Service(**svc))

        for key in DEMO_KEYS:
            secret = key["secret"]
            db.add(
                ApiKey(
                    name=key["name"],
                    secret_encrypted=encrypt_secret(secret),
                    secret_hint=secret[-4:] if len(secret) >= 4 else secret,
                    service=key["service"],
                    url=key.get("url"),
                    username=key.get("username"),
                    notes=key.get("notes"),
                    pinned=key.get("pinned", False),
                )
            )

        for note in DEMO_NOTES:
            db.add(Note(**note))

        row = await db.scalar(select(AppSettings).limit(1))
        if row:
            row.scan_cidr_default = DEMO_NETWORK_CIDR
            row.show_vault = True
            row.show_notes = True

        await db.commit()


def main() -> int:
    asyncio.run(seed_demo_data())
    print(f"Demo data seeded ({len(DEMO_SERVICES)} services, network {DEMO_NETWORK_CIDR})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
