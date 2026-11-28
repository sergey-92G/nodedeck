import ipaddress
from datetime import datetime
from pydantic import BaseModel, Field, field_validator, model_validator
from app.wol import normalize_mac


class DeviceSpec(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    host: str
    mac_address: str
    netmask: str = "255.255.255.0"
    wol_port: int = Field(default=9, ge=1, le=65535)
    check_ports: list[int] = Field(default_factory=list, max_length=16)
    wake_timeout: int = Field(default=120, ge=5, le=600)
    description: str = Field(default="", max_length=4000)
    source: str = Field(default="manual", max_length=64)

    @field_validator("mac_address")
    @classmethod
    def mac(cls, value):
        return normalize_mac(value)

    @field_validator("host")
    @classmethod
    def host_ip(cls, value):
        address = ipaddress.IPv4Address(value.strip())
        if address.is_multicast or address.is_unspecified or int(address) == 0xffffffff:
            raise ValueError("Укажите индивидуальный IPv4-адрес устройства")
        return str(address)

    @field_validator("check_ports")
    @classmethod
    def ports(cls, value):
        if any(p < 1 or p > 65535 for p in value):
            raise ValueError("Номера TCP-портов должны быть от 1 до 65535")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def subnet(self):
        network = ipaddress.IPv4Network(f"{self.host}/{self.netmask}", strict=False)
        if not 1 <= network.prefixlen <= 30:
            raise ValueError("Для Wake-on-LAN нужна маска подсети от /1 до /30")
        if self.host in {str(network.network_address), str(network.broadcast_address)}:
            raise ValueError("Адрес устройства не должен совпадать с адресом сети или широковещательным адресом")
        self.netmask = str(network.netmask)
        return self


class DeviceOut(DeviceSpec):
    id: int
    status: str
    last_checked: datetime | None = None
    last_action_at: datetime | None = None
    action_message: str | None = None
    model_config = {"from_attributes": True}


class DeviceActionOut(BaseModel):
    id: int
    device_id: int
    device_name: str
    action: str
    status: str
    message: str
    created_at: datetime
    finished_at: datetime | None = None
    model_config = {"from_attributes": True}
