"""Native power providers. Commands are sent only by an explicit device action."""
import os
import tempfile
from pathlib import Path
from typing import Literal

import httpx
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.processes import run_process
from app.vault import encrypt_secret, decrypt_secret


class PowerProfile(Base):
    __tablename__ = "device_power_profiles"
    device_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    configuration: Mapped[str] = mapped_column(Text)


class PowerConfig(BaseModel):
    method: Literal["disabled", "ssh", "windows_rpc", "proxmox"] = "disabled"
    username: str = Field(default="", max_length=128)
    password: str = Field(default="", max_length=4096)
    private_key: str = Field(default="", max_length=16384)
    host_key: str = Field(default="", max_length=4096)
    port: int = Field(default=22, ge=1, le=65535)
    ssh_system: Literal["linux", "windows", "macos"] = "linux"
    domain: str = Field(default="", max_length=128)
    node: str = Field(default="", max_length=128, pattern=r"^[a-zA-Z0-9_.-]*$")
    verify_tls: bool = True
    shutdown_timeout: int = Field(default=120, ge=10, le=600)
    clear_credentials: bool = False

    @model_validator(mode="after")
    def validate_lines(self):
        for value in (self.username, self.password, self.domain, self.host_key):
            if any(char in value for char in ("\r", "\n", "\x00")):
                raise ValueError("Введите значение в одну строку")
        if self.username.startswith("-"):
            raise ValueError("Некорректное имя пользователя")
        if self.host_key and not self.host_key.startswith(("ssh-", "ecdsa-")):
            raise ValueError("Укажите открытый ключ сервера в формате OpenSSH")
        return self

    def require_ready(self):
        if self.method == "disabled":
            raise ValueError("Выключение не настроено")
        if not self.username:
            raise ValueError("Укажите пользователя или идентификатор API-токена")
        if self.method == "ssh" and (not self.host_key or not (self.password or self.private_key)):
            raise ValueError("Для SSH нужны ключ сервера и пароль либо закрытый ключ")
        if self.method in {"windows_rpc", "proxmox"} and not self.password:
            raise ValueError("Укажите пароль или секрет API-токена")
        if self.method == "proxmox" and not self.node:
            raise ValueError("Укажите имя узла Proxmox")


def decode(profile):
    return PowerConfig.model_validate_json(decrypt_secret(profile.configuration)) if profile else PowerConfig()


def public_config(config):
    data = config.model_dump(exclude={"password", "private_key", "clear_credentials"})
    data.update(has_password=bool(config.password), has_private_key=bool(config.private_key))
    return data


def encode(config):
    return encrypt_secret(config.model_dump_json(exclude={"clear_credentials"}))


def private_file(directory, name, value):
    path = Path(directory) / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(value)
    return str(path)


async def send_shutdown(host: str, config: PowerConfig):
    config.require_ready()
    if config.method == "proxmox":
        async with httpx.AsyncClient(verify=config.verify_tls, timeout=20, trust_env=False) as client:
            response = await client.post(
                f"https://{host}:{config.port}/api2/json/nodes/{config.node}/status",
                headers={"Authorization": f"PVEAPIToken={config.username}={config.password}"},
                data={"command": "shutdown"},
            )
            response.raise_for_status()
        return
    with tempfile.TemporaryDirectory(prefix="netdash-power-") as directory:
        if config.method == "windows_rpc":
            credentials = private_file(directory, "credentials", f"username = {config.username}\npassword = {config.password}\ndomain = {config.domain}\n")
            await run_process("net", "rpc", "shutdown", "-I", host, "-A", credentials, "-t", "0", timeout=30)
            return
        known_hosts = private_file(directory, "known_hosts", f"[{host}]:{config.port} {config.host_key}\n{host} {config.host_key}\n")
        args = ["ssh", "-F", "none", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}",
                "-o", "GlobalKnownHostsFile=/dev/null", "-o", "ConnectTimeout=10", "-o", "IdentitiesOnly=yes",
                "-p", str(config.port), "-l", config.username]
        if config.private_key:
            args += ["-i", private_file(directory, "key", config.private_key.strip() + "\n"), "-o", "BatchMode=yes"]
        else:
            args = ["sshpass", "-f", private_file(directory, "password", config.password), *args]
        commands = {"linux": "sudo -n /sbin/shutdown -h now", "macos": "sudo -n /sbin/shutdown -h now", "windows": "shutdown /s /t 0"}
        await run_process(*args, host, commands[config.ssh_system], timeout=30)
