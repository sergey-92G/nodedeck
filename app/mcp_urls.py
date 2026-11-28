"""Strict endpoint parsing shared by MCP configuration and card writes."""

import ipaddress
import re
from urllib.parse import urlsplit, urlunsplit

DEFAULT_PORTS = {"http": 80, "https": 443, "ssh": 22, "rdp": 3389, "smb": 445}


def endpoint(value, *, public=False):
    if not isinstance(value, str) or any(ord(c) <= 32 or ord(c) == 127 for c in value) or "\\" in value:
        raise ValueError("invalid_endpoint")
    parsed = urlsplit(value)
    schemes = {"http", "https"} if public else {*DEFAULT_PORTS, "tcp"}
    if (parsed.scheme not in schemes or not parsed.hostname or "@" in parsed.netloc
            or "?" in value or "#" in value or "%" in parsed.netloc):
        raise ValueError("invalid_endpoint")
    host = parsed.hostname
    # urlsplit accepts suffixes such as [::1]evil; do not silently discard them.
    if parsed.netloc.startswith("["):
        if not re.fullmatch(r"\[[^\]]+\](?::[0-9]+)?", parsed.netloc):
            raise ValueError("invalid_endpoint")
    elif not re.fullmatch(r"[^:\[\]]+(?::[0-9]+)?", parsed.netloc):
        raise ValueError("invalid_endpoint")
    try:
        host = str(ipaddress.ip_address(host))
    except ValueError:
        host = host.encode("idna").decode("ascii").lower().rstrip(".")
        if len(host) > 253 or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                                      for label in host.split(".")):
            raise ValueError("invalid_endpoint")
    port = parsed.port if parsed.port is not None else DEFAULT_PORTS.get(parsed.scheme)
    if port is None or not 1 <= port <= 65535 or (not public and len(host) > 64):
        raise ValueError("invalid_endpoint")
    if parsed.netloc.endswith(":") or (public and parsed.path != "/mcp/"):
        raise ValueError("invalid_endpoint")
    authority = f"[{host}]" if ":" in host else host
    if port != DEFAULT_PORTS.get(parsed.scheme):
        authority += f":{port}"
    return urlunsplit((parsed.scheme, authority, parsed.path, "", "")), host, port


def origin_key(value):
    """Compare origins by scheme, normalized host and effective port."""
    parsed = urlsplit(value)
    if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
        raise ValueError("invalid_origin")
    normalized, host, port = endpoint(value.rstrip("/") + "/mcp/", public=True)
    return urlsplit(normalized).scheme, host, port
