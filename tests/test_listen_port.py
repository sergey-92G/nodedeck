import pytest

from app.config import resolve_listen_port


@pytest.mark.parametrize("value, expected", [("", 18787), ("80", 80), ("8080", 8080), ("8787", 8787), ("65535", 65535)])
def test_selected_listen_port(monkeypatch, value, expected):
    monkeypatch.setenv("NETDASH_LISTEN_PORT", value)
    assert resolve_listen_port() == expected


@pytest.mark.parametrize("value", ["0", "65536", "-1", "abc"])
def test_invalid_listen_port(monkeypatch, value):
    monkeypatch.setenv("NETDASH_LISTEN_PORT", value)
    with pytest.raises(ValueError):
        resolve_listen_port()


def test_server_uses_selected_port(monkeypatch):
    import runpy
    from unittest.mock import patch

    monkeypatch.setenv("NETDASH_LISTEN_PORT", "8080")
    with patch("uvicorn.run") as start:
        runpy.run_path("run.py", run_name="__main__")
    assert start.call_args.kwargs["port"] == 8080
