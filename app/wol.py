"""Standard Wake-on-LAN magic packets."""

import re
import socket

MAC_RE = re.compile(r"^([0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}$")


def normalize_mac(mac: str) -> str:
    cleaned = mac.strip().replace("-", ":").upper()
    if not MAC_RE.match(cleaned):
        raise ValueError("Некорректный MAC-адрес (ожидается формат AA:BB:CC:DD:EE:FF)")
    return cleaned


def _mac_bytes(mac: str) -> bytes:
    parts = normalize_mac(mac).split(":")
    raw = bytes(int(part, 16) for part in parts)
    return raw


def build_magic_packet(mac: str) -> bytes:
    """Build a standard Wake-on-LAN magic packet."""
    mac_raw = _mac_bytes(mac)
    return b"\xff" * 6 + mac_raw * 16


def send_magic_packet(
    mac: str,
    *,
    broadcast_ip: str = "255.255.255.255",
    port: int = 9,
) -> None:
    packet = build_magic_packet(mac)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast_ip, port))
