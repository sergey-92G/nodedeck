"""Tests must never probe LAN/Internet; use mocks for network boundaries."""
import socket

import pytest


@pytest.fixture(autouse=True)
def block_external_network(monkeypatch):
    original_connect = socket.socket.connect
    original_connect_ex = socket.socket.connect_ex
    original_getaddrinfo = socket.getaddrinfo
    original_sendto = socket.socket.sendto

    def check(address):
        # Windows asyncio uses a loopback socket pair internally.
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"External network is disabled in tests: {address[0]}")

    def connect(sock, address):
        check(address)
        return original_connect(sock, address)

    def connect_ex(sock, address):
        check(address)
        return original_connect_ex(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        check((host,))
        return original_getaddrinfo(host, *args, **kwargs)

    def sendto(sock, data, *args):
        check(args[-1])
        return original_sendto(sock, data, *args)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "sendto", sendto)


@pytest.fixture(scope="session")
def registered_models():
    """Register models used by isolated SQLite integration tests."""
    from importlib import import_module

    for module in ("app.analytics", "app.browser_access", "app.mcp_access"):
        import_module(module)
