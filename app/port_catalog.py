"""Editable TCP port profiles, stored in the existing runtime settings JSON."""
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


def parse_ports(value):
    if isinstance(value, str):
        result = set()
        if len(value) > 65536:
            raise ValueError("Список портов слишком длинный")
        for item in value.split(','):
            if not re.fullmatch(r'\s*\d{1,5}\s*(?:-\s*\d{1,5}\s*)?', item):
                raise ValueError("Укажите порты и диапазоны: 22,80,443,8000-8100")
            bounds = item.split('-')
            first, last = int(bounds[0]), int(bounds[-1])
            if not 1 <= first <= last <= 65535:
                raise ValueError("Порты должны быть в диапазоне 1–65535")
            result.update(range(first, last + 1))
        return sorted(result)
    if not isinstance(value, list) or not value or len(value) > 65535 or any(type(p) is not int or not 1 <= p <= 65535 for p in value):
        raise ValueError("Укажите непустой список портов от 1 до 65535")
    return sorted(set(value))


class PortProfile(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=80)
    ports: list[int] = Field(min_length=1, max_length=65535)

    @field_validator('name')
    @classmethod
    def name_not_blank(cls, value):
        if not value.strip():
            raise ValueError("Укажите название справочника")
        return value.strip()

    @field_validator('ports', mode='before')
    @classmethod
    def ports_valid(cls, value):
        return parse_ports(value)


def default_profiles():
    from app.scanner import SAFE_WEB_PORTS, SAFE_HOST_DISCOVERY_PORTS, POPULAR_HOMELAB_PORTS, HOST_DISCOVERY_PORTS, SERVICE_PORTS
    return {
        'safe': {'name': 'Безопасный список', 'ports': sorted(set(SAFE_WEB_PORTS + SAFE_HOST_DISCOVERY_PORTS))},
        'popular': {'name': 'Популярные', 'ports': sorted(set(POPULAR_HOMELAB_PORTS + HOST_DISCOVERY_PORTS))},
        'all_listed': {'name': 'Все известные TCP-порты', 'ports': sorted(set(SERVICE_PORTS + HOST_DISCOVERY_PORTS))},
    }


def profiles():
    from app.config import settings
    return {**default_profiles(), **settings.scan_port_catalog}


def resolve_profile(profile):
    if profile == 'all_tcp':
        return list(range(1, 65536))
    catalog = profiles()
    if profile not in catalog:
        raise ValueError("Справочник портов не найден")
    return list(catalog[profile]['ports'])
