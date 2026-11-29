"""Единый формат шаблона, экспорта, предпросмотра и импорта."""

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.group_hierarchy import has_group_cycle
from app.protocols import PROTOCOLS
from app.schemas import ServiceLinkInput
from app.vault_records import MAX_MANUAL_LINKS, CredentialFields, address_endpoint

MAX_TRANSFER_BYTES = 5_000_000
DEFAULT_PORTS = {"http": 80, "https": 443, "ssh": 22, "smb": 445,
                 "ftp": 21, "sftp": 22, "rdp": 3389}

class TransferValidationError(ValueError):
    """Ошибка правила без содержимого импортируемых полей."""


def card_endpoint(url):
    try:
        address = urlsplit(url)
        port = address.port if address.port is not None else DEFAULT_PORTS.get(address.scheme, 0)
    except ValueError:
        raise TransferValidationError("Некорректный адрес или порт") from None
    if (not address.hostname or len(address.hostname) > 64
            or address.username is not None or address.password is not None
            or address.scheme not in PROTOCOLS | {"tcp", "udp", "sftp"}
            or any(char.isspace() or ord(char) < 32 for char in url)
            or not ((address.scheme == "host" and port == 0) or 1 <= port <= 65535)):
        raise TransferValidationError("Укажите адрес с допустимым протоколом и портом, без логина и пароля")
    return address.hostname, port


class TransferModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class EncryptedTransferDocument(TransferModel):
    format: Literal["netdash-encrypted"]
    version: Literal[1]
    salt: str
    payload: str


class TransferGroup(TransferModel):
    ref: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=64)
    parent: str | None = None

    @field_validator("ref", "name")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise TransferValidationError("Пустое значение")
        return value

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        return value.strip()


class TransferCard(TransferModel):
    ref: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)
    url: str = Field(min_length=1, max_length=512)
    protocol: str | None = Field(default=None, max_length=16)
    icon: str | None = Field(default=None, max_length=64)
    icon_url: str | None = Field(default=None, max_length=512)
    description: str | None = Field(default=None, max_length=10000)
    group: str | None = None
    primary_action: Literal["auto", "open", "copy"] = "auto"
    pinned: bool = False
    links: list[ServiceLinkInput] = Field(default_factory=list, max_length=50)
    service_notes: str | None = Field(default=None, max_length=10000)
    mac_address: str | None = Field(default=None, max_length=17)
    has_login: bool = False
    wol_enabled: bool = False
    wol_port: int | None = Field(default=None, ge=1, le=65535)
    sol_port: int | None = Field(default=None, ge=1, le=65535)
    broadcast_ip: str | None = Field(default=None, max_length=64)
    order: dict[Literal["ip", "manual"], int] = Field(default_factory=dict)

    @field_validator("ref", "name")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise TransferValidationError("Пустое значение")
        return value

    @field_validator("name")
    @classmethod
    def trim_name(cls, value):
        return value.strip()

    @field_validator("url")
    @classmethod
    def valid_url(cls, value):
        card_endpoint(value)
        return value

    @field_validator("order")
    @classmethod
    def valid_order(cls, value):
        if any(not 0 <= position < 10000 for position in value.values()):
            raise TransferValidationError("Позиция должна быть от 0 до 9999")
        return value


class TransferCredential(CredentialFields):
    model_config = ConfigDict(extra="forbid", strict=True)
    cards: list[str] = Field(max_length=10000)
    manual_cards: list[str] | None = Field(default=None, max_length=MAX_MANUAL_LINKS)

    @model_validator(mode="after")
    def links_match(self):
        if self.kind != "ssh" and (self.public_key or self.passphrase):
            raise TransferValidationError("public_key и passphrase допустимы только для SSH-ключа")
        if self.manual_cards is None:
            self.manual_cards = list(self.cards)
        if len(self.manual_cards) > MAX_MANUAL_LINKS:
            raise TransferValidationError(f"Допустимо не более {MAX_MANUAL_LINKS} ручных связей")
        if len(set(self.cards)) != len(self.cards) or len(set(self.manual_cards)) != len(self.manual_cards):
            raise TransferValidationError("Повторяющиеся ссылки на карточки")
        if not set(self.manual_cards) <= set(self.cards):
            raise TransferValidationError("manual_cards должны входить в cards")
        return self


class TransferDocument(TransferModel):
    format: Literal["netdash-cards"]
    version: Literal[1]
    groups: list[TransferGroup] = Field(default_factory=list, max_length=10000)
    cards: list[TransferCard] = Field(max_length=10000)
    credentials: list[TransferCredential] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="after")
    def references_match(self):
        groups = {group.ref: group for group in self.groups}
        cards = {card.ref: card for card in self.cards}
        if len(groups) != len(self.groups) or len(cards) != len(self.cards):
            raise TransferValidationError("Повторяющийся ref группы или карточки")
        if len({group.name for group in self.groups}) != len(self.groups):
            raise TransferValidationError("Названия групп должны быть уникальны")
        for index, group in enumerate(self.groups, 1):
            if group.parent is not None and group.parent not in groups:
                raise TransferValidationError(f"Группа №{index}: родитель отсутствует в groups")
        if has_group_cycle({group.ref: group.parent for group in self.groups}):
            raise TransferValidationError("Цикл групп в файле переноса")
        for index, card in enumerate(self.cards, 1):
            if card.group is not None and card.group not in groups:
                raise TransferValidationError(f"Карточка №{index}: group отсутствует в groups")
        for index, credential in enumerate(self.credentials, 1):
            if any(ref not in cards for ref in credential.cards):
                raise TransferValidationError(f"Доступ №{index}: cards ссылается на отсутствующую карточку")
            automatic = set(credential.cards) - set(credential.manual_cards)
            endpoint = address_endpoint(credential.url)
            if automatic and (not endpoint or any(address_endpoint(cards[ref].url) != endpoint for ref in automatic)):
                raise TransferValidationError(f"Доступ №{index}: автоматическая связь требует совпадения IP и порта")
        return self
