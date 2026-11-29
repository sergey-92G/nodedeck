"""MCP contract and access regression tests. Only synthetic, temporary data."""

from contextlib import asynccontextmanager
import asyncio
import importlib
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from jsonschema import Draft202012Validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import mcp_access as access, mcp_logging as audit, mcp_server as rpc
from app.database import Base, get_db
from app.models import Service, ServiceMcpAccess
from app.validation import request_validation_handler

TOKEN = "ndmcp_" + "a" * 43


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch, registered_models):
    importlib.reload(rpc)  # Each SDK session manager has a single lifespan.
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(rpc, "async_session", sessions)
    monkeypatch.setattr(audit, "async_session", sessions)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        db.add(access.McpSettings(id=1, enabled=True, public_url="http://testserver/mcp/"))
        db.add(access.McpClient(id=1, name="Test agent", token_hash=access.token_hash(TOKEN),
                               scopes=list(access.SCOPES), expires_at=datetime.utcnow() + timedelta(days=1)))
        db.add_all([Service(id=i, name=f"card{i}", url=f"http://host{i}", host=f"host{i}", port=80)
                    for i in (1, 2)])
        db.add(ServiceMcpAccess(service_id=1, enabled=True))
        db.add(access.McpClientCards(client_id=1, service_ids=[1]))
        await db.commit()

    @asynccontextmanager
    async def lifespan(app):
        ready, stop = asyncio.Event(), asyncio.Event()

        async def serve():
            async with rpc.server.session_manager.run():
                ready.set()
                await stop.wait()

        task = asyncio.create_task(serve())
        try:
            await ready.wait()
            yield
        finally:
            stop.set()
            await task

    app = FastAPI(lifespan=lifespan)
    app.include_router(access.router)
    from app.vault_records import router as vault_router
    app.include_router(vault_router)
    from app.transfer import router as transfer_router
    from app.service_groups import router as groups_router
    app.include_router(transfer_router)
    app.include_router(groups_router)
    app.add_exception_handler(RequestValidationError, request_validation_handler)
    app.mount("/mcp", rpc.McpEndpoint())

    async def database():
        async with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[access.admin_actor] = lambda: SimpleNamespace(id=1)
    try:
        async with lifespan(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                                         headers={"Authorization": f"Bearer {TOKEN}",
                                                  "Accept": "application/json, text/event-stream"}) as client:
                yield client, sessions
    finally:
        await engine.dispose()


async def call(client, method, params=None, ident=1):
    params = {**(params or {}), "_meta": {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
              "io.modelcontextprotocol/clientInfo": {"name": "audit", "version": "1"},
              "io.modelcontextprotocol/clientCapabilities": {}}}
    headers = {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method}
    if method == "tools/call" and isinstance(params.get("name"), str):
        headers["Mcp-Name"] = params["name"]
    return await client.post("/mcp/", headers=headers,
                             json={"jsonrpc": "2.0", "id": ident, "method": method, "params": params})


@pytest.mark.asyncio
@pytest.mark.parametrize("host", ["host1", "host2"])
async def test_endpoint_conflict_explains_rule_without_disclosing_card(harness, host):
    client, sessions = harness
    response = await call(client, "tools/call", {
        "name": "nodedeck_save_card",
        "arguments": {"data": {"name": "guest", "url": f"http://{host}:80/guest/123"}},
    })
    result = response.json()["result"]
    assert result["isError"]
    assert json.loads(result["content"][0]["text"]) == {
        "ok": False,
        "error": "endpoint_conflict",
        "message": "Карточка с таким адресом и портом уже существует",
    }
    async with sessions() as db:
        cards = (await db.scalars(select(Service).order_by(Service.id))).all()
        assert [(card.id, card.name, card.url) for card in cards] == [
            (1, "card1", "http://host1"), (2, "card2", "http://host2"),
        ]


@pytest.mark.asyncio
async def test_catalog_schemas(harness):
    client, _ = harness
    response = await call(client, "tools/list")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "result" in payload, payload
    tools = payload["result"]["tools"]
    assert len(tools) == 17
    for tool in tools:
        schema = tool["inputSchema"]
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        assert not validator.is_valid({})
        assert not validator.is_valid({"data": [], "extra": True})
        assert not validator.is_valid({"data": {"unexpected": "canary"}})


@pytest.mark.asyncio
@pytest.mark.parametrize("scope", list(access.SCOPES))
async def test_catalog_filters_scopes(harness, scope):
    client, sessions = harness
    async with sessions() as db:
        (await db.get(access.McpClient, 1)).scopes = [scope]
        await db.commit()
    response = await call(client, "tools/list")
    actual = {t["name"] for t in response.json()["result"]["tools"]}
    assert actual == {"nodedeck_" + name for name, (required, _) in rpc.TOOLS.items() if required == scope}


@pytest.mark.asyncio
async def test_edit_permissions_same_token_immediately(harness):
    client, sessions = harness
    async with sessions() as db:
        before = access.client_output(await db.get(access.McpClient, 1))
    args = {"name": "nodedeck_get_card", "arguments": {"data": {"id": 1}}}
    assert not (await call(client, "tools/call", args)).json()["result"].get("isError")
    response = await client.patch('/api/mcp/clients/1', json={'scopes': []})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert response.json()['scopes'] == []
    assert 'token' not in response.json() and 'token_hash' not in response.json()
    assert (await call(client, 'tools/list')).json()['result']['tools'] == []
    for action in rpc.TOOLS:
        denied = await call(client, 'tools/call', {'name': 'nodedeck_' + action, 'arguments': {'data': {}}})
        assert denied.json()['result']['isError']
        assert 'permission_denied' in denied.text
    response = await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:read', 'cards:read']})
    assert response.json()['scopes'] == ['cards:read']
    assert not (await call(client, 'tools/call', args)).json()['result'].get('isError')
    tools = (await call(client, 'tools/list')).json()['result']['tools']
    assert {t['name'] for t in tools} == {'nodedeck_list_cards', 'nodedeck_get_card', 'nodedeck_list_groups'}
    async with sessions() as db:
        row = await db.get(access.McpClient, 1)
        assert row.token_hash == access.token_hash(TOKEN)
        after = access.client_output(row)
        for key in ('id', 'name', 'created_at', 'expires_at', 'revoked_at'):
            assert after[key] == before[key]
        events = (await db.scalars(select(access.McpAudit).where(access.McpAudit.operation == 'client.permissions.update'))).all()
        assert len(events) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize('payload', [{}, {'scopes': ['unknown']}, {'scopes': 'cards:read'},
    {'scopes': [True]}, {'scopes': [], 'token_hash': 'invalid'}, {'scopes': [], 'expires_days': 365}])
async def test_edit_permissions_invalid_preserves_client(harness, payload):
    client, sessions = harness
    assert (await client.patch('/api/mcp/clients/1', json=payload)).status_code == 422
    async with sessions() as db:
        assert (await db.get(access.McpClient, 1)).scopes == list(access.SCOPES)


@pytest.mark.asyncio
@pytest.mark.parametrize('state', ['missing', 'expired', 'revoked'])
async def test_edit_permissions_inactive_client(harness, state):
    client, sessions = harness
    async with sessions() as db:
        row = await db.get(access.McpClient, 1)
        if state == 'expired':
            row.expires_at = datetime.utcnow() - timedelta(seconds=1)
        elif state == 'revoked':
            row.revoked_at = datetime.utcnow()
        await db.commit()
    response = await client.patch('/api/mcp/clients/' + ('999' if state == 'missing' else '1'), json={'scopes': []})
    assert response.status_code == (404 if state == 'missing' else 409)


@pytest.mark.asyncio
async def test_mcp_token_cannot_edit_own_permissions(harness):
    client, _ = harness
    app = client._transport.app
    del app.dependency_overrides[access.admin_actor]
    response = await client.patch('/api/mcp/clients/1', json={'scopes': []})
    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [{"id": True}, {"id": "1"}, {"id": 1.0}, {"id": 2**63},
                                      {"id": 0}, {"id": -1}, {"id": None}, {}, {"id": 1, "x": 1}])
async def test_identity_rejects_invalid(harness, data):
    response = await call(harness[0], "tools/call", {"name": "nodedeck_get_card", "arguments": {"data": data}})
    assert response.json()["result"]["isError"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("arguments", [{}, {"data": {}, "extra": "CANARY_SECRET"}, {"data": []}, {"data": None}])
async def test_wrapper_errors_are_safe(harness, arguments):
    response = await call(harness[0], "tools/call", {"name": "nodedeck_list_cards", "arguments": arguments})
    assert response.json()["result"]["isError"] is True
    assert "CANARY_SECRET" not in response.text


@pytest.mark.asyncio
async def test_unknown_tool_protocol_error(harness):
    response = await call(harness[0], "tools/call", {"name": "missing_CANARY_SECRET", "arguments": {}})
    assert response.json()["error"]["code"] == -32602
    assert "CANARY_SECRET" not in response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("headers,status", [
    ({"Origin": "http://TESTSERVER:80"}, 200),
    ({"Host": "TESTSERVER:80"}, 200),
    ({"Origin": "http://evil"}, 403), ({"Origin": ""}, 403),
    ({"Origin": "null"}, 403), ({"Host": "evil"}, 403),
    ({"Authorization": "Bearer   " + TOKEN}, 200),
    ({"Authorization": "Basic " + TOKEN}, 401), ({"Authorization": ""}, 401),
])
async def test_transport_headers(harness, headers, status):
    response = await harness[0].post("/mcp/", headers=headers,
                                      json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("field,values,status", [("host", ["testserver", "evil"], 403),
    ("origin", ["http://testserver", "http://evil"], 403),
    ("authorization", ["Bearer " + TOKEN, "Bearer invalid"], 401)])
async def test_duplicate_headers(harness, field, values, status):
    response = await harness[0].post("/mcp/", headers=[(field, value) for value in values],
                                      json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert response.status_code == status


@pytest.mark.asyncio
async def test_visibility_and_revocation(harness):
    client, sessions = harness
    response = await call(client, "tools/call", {"name": "nodedeck_get_card", "arguments": {"data": {"id": 2}}})
    assert response.json()["result"]["isError"] is True
    first = await client.delete("/api/mcp/clients/1")
    assert first.status_code == 200
    async with sessions() as db:
        revoked = (await db.get(access.McpClient, 1)).revoked_at
    await client.delete("/api/mcp/clients/1")
    async with sessions() as db:
        assert (await db.get(access.McpClient, 1)).revoked_at == revoked
    assert (await call(client, "ping")).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/mcp/clients/9223372036854775808",
    "/api/mcp/logs?before=9223372036854775808", "/api/mcp/logs?client_id=9223372036854775808"])
async def test_admin_integer_overflow(harness, path):
    response = await harness[0].request("DELETE" if "/clients/" in path else "GET", path)
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://bad host/mcp/", "http://host:/mcp/", "http://host:0/mcp/",
    "http://-host/mcp/", "http://host../mcp/", "http://host\\evil/mcp/", "http://host/mcp/?", "http://host/mcp/#",
    "http://[::1]evil/mcp/", "http://[::1]:/mcp/"])
async def test_invalid_public_endpoint(harness, url):
    response = await harness[0].put("/api/mcp/settings", json={"enabled": True, "public_url": url})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_audit_redaction(harness, capsys):
    client, sessions = harness
    await call(client, "tools/call", {"name": "nodedeck_save_credential",
        "arguments": {"data": {"name": "CANARY_SECRET", "secret": {"CANARY_SECRET": True}}}})
    async with sessions() as db:
        details = (await db.scalars(select(audit.McpAuditDetail))).all()
        assert details
        assert "CANARY_SECRET" not in str([row.details for row in details])
    assert "CANARY_SECRET" not in capsys.readouterr().out


@pytest.mark.asyncio
@pytest.mark.parametrize("action", list(rpc.TOOLS))
async def test_missing_scope_blocks_each_tool(harness, action):
    client, sessions = harness
    async with sessions() as db:
        (await db.get(access.McpClient, 1)).scopes = []
        await db.commit()
    response = await call(client, "tools/call", {"name": "nodedeck_" + action, "arguments": {"data": {}}})
    result = response.json()["result"]
    assert result["isError"] is True
    assert 'permission_denied' in result["content"][0]["text"]


@pytest.mark.asyncio
@pytest.mark.parametrize("params", [{"name": {"CANARY_SECRET": 1}}, {"name": "nodedeck_list_cards", "arguments": "CANARY_SECRET"}])
async def test_malformed_call_is_safe_protocol_error(harness, params, caplog):
    response = await call(harness[0], "tools/call", params)
    # Non-string names fail the HTTP/body consistency check before dispatch.
    assert response.json()["error"]["code"] == (-32602 if isinstance(params["name"], str) else -32020)
    assert "CANARY_SECRET" not in response.text
    assert "CANARY_SECRET" not in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [True, "90", 1.0])
async def test_client_expiry_strict(harness, value):
    response = await harness[0].post("/api/mcp/clients", json={"name": "agent", "scopes": ["cards:read"], "expires_days": value})
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["false", 0, "true"])
async def test_settings_enabled_strict(harness, value):
    response = await harness[0].put("/api/mcp/settings", json={"enabled": value, "public_url": "http://testserver/mcp/"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_expired_and_disabled(harness):
    client, sessions = harness
    async with sessions() as db:
        (await db.get(access.McpClient, 1)).expires_at = datetime.utcnow() - timedelta(seconds=1)
        await db.commit()
    assert (await call(client, "ping")).status_code == 401
    async with sessions() as db:
        (await db.get(access.McpSettings, 1)).enabled = False
        await db.commit()
    assert (await call(client, "ping")).status_code == 404


@pytest.mark.asyncio
async def test_rate_limit(harness, monkeypatch):
    monkeypatch.setattr(rpc, "perf_counter", lambda: 100.0)
    monkeypatch.setattr(audit, "perf_counter", lambda: 100.0)
    client, _ = harness
    for _ in range(120):
        assert (await call(client, "tools/list")).status_code == 200
    response = await call(client, "tools/list")
    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_creation_private_and_secret_roundtrip(harness, monkeypatch):
    import json
    from app.config import settings
    from app.models import CredentialMcpAccess
    monkeypatch.setattr(settings, "secret_key", "test-only-key-never-production-123456789")
    client, sessions = harness
    response = await call(client, "tools/call", {"name": "nodedeck_save_credential", "arguments": {"data": {
        "name": "test credential", "kind": "ssh", "secret": " secret with spaces ", "passphrase": " pass ",
        "public_key": "ssh-test-public", "service_ids": [1]}}})
    result = json.loads(response.json()["result"]["content"][0]["text"])
    assert result["ok"] is True, result
    ident = result["result"]["id"]
    assert result["result"]["approval_required"] is True
    args = {"name": "nodedeck_reveal_credential", "arguments": {"data": {"id": ident}}}
    assert (await call(client, "tools/call", args)).json()["result"]["isError"] is True
    async with sessions() as db:
        db.add(CredentialMcpAccess(key_id=ident, enabled=True))
        db.add(access.McpClientCredentials(client_id=1, credential_ids=[ident]))
        await db.commit()
    result = json.loads((await call(client, "tools/call", args)).json()["result"]["content"][0]["text"])
    assert result["result"] == {"id": ident, "secret": " secret with spaces ", "passphrase": " pass "}
    edit = await call(client, "tools/call", {"name": "nodedeck_save_credential", "arguments": {"data": {"id": ident, "notes": "changed"}}})
    assert not edit.json()["result"].get("isError", False)
    again = json.loads((await call(client, "tools/call", args)).json()["result"]["content"][0]["text"])
    assert again == result


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["auto", "legacy", "2026-07-28"])
async def test_official_sdk_http_client(harness, mode):
    import httpx2
    from mcp.client import Client
    from mcp.client.streamable_http import streamable_http_client
    client, _ = harness
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=client._transport.app),
                                  headers={"Authorization": f"Bearer {TOKEN}"}) as http:
        transport = streamable_http_client("http://testserver/mcp/", http_client=http)
        async with Client(transport, mode=mode, read_timeout_seconds=5) as sdk:
            catalog = await sdk.list_tools()
            assert len(catalog.tools) == 17
            result = await sdk.call_tool("nodedeck_get_card", {"data": {"id": 1}})
            assert not result.is_error
            assert 'card1' in result.content[0].text


@pytest.mark.asyncio
async def test_database_failure_is_safe(harness, monkeypatch, caplog, capsys):
    def fail():
        raise RuntimeError("CANARY_SECRET database path and parameters")
    monkeypatch.setattr(rpc, "async_session", fail)
    response = await call(harness[0], "tools/list")
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-request-id"]
    assert "CANARY_SECRET" not in response.text + caplog.text + capsys.readouterr().out


@pytest.mark.asyncio
async def test_tool_failure_rolls_back(harness, monkeypatch, caplog, capsys):
    async def fail(db, action, data):
        db.add(Service(id=99, name="rollback", host="rollback", port=80, url="http://rollback"))
        await db.flush()
        raise RuntimeError("CANARY_SECRET SQL parameters")
    monkeypatch.setattr(rpc, "perform", fail)
    client, sessions = harness
    response = await call(client, "tools/call", {"name": "nodedeck_get_card", "arguments": {"data": {"id": 1}}})
    assert response.json()["result"]["isError"] is True
    assert "CANARY_SECRET" not in response.text + caplog.text + capsys.readouterr().out
    async with sessions() as db:
        assert await db.get(Service, 99) is None
        assert (await db.get(access.McpClient, 1)).last_used_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("body,status", [("{", 400), ("[]", 400), ("x" * (256 * 1024 + 1), 413)], ids=["invalid-json", "batch", "oversized"])
async def test_bad_wire_body(harness, body, status):
    response = await harness[0].post("/mcp/", content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == status
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.asyncio
async def test_current_unknown_method(harness):
    response = await call(harness[0], "nonexistent")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == -32601


@pytest.mark.asyncio
async def test_log_correlation_and_pagination(harness):
    client, _ = harness
    response = await call(client, "tools/call", {"name": "nodedeck_get_card", "arguments": {"data": {"id": 1}}})
    logs = (await client.get("/api/mcp/logs", params={"request_id": response.headers["x-request-id"]})).json()
    assert {item["operation"] for item in logs["items"]} == {"http.request", "get_card"}
    first = (await client.get("/api/mcp/logs?limit=1")).json()
    assert first["next_before"] == first["items"][0]["id"]
    second = (await client.get("/api/mcp/logs", params={"before": first["next_before"], "limit": 1})).json()
    assert second["items"][0]["id"] < first["items"][0]["id"]
    assert second["next_before"] is None

@pytest.mark.asyncio
async def test_endpoint_edit_invalidates_health_but_rename_preserves(harness):
    client, sessions = harness
    checked = datetime.utcnow()
    async with sessions() as db:
        row = await db.get(Service, 1)
        row.last_checked, row.health_fail_streak, row.health_detail = checked, 3, 'old endpoint failed'
        await db.commit()
    async def edit(data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_save_card', 'arguments': {'data': {'id': 1, **data}}})
        assert not response.json()['result'].get('isError', False)
    await edit({'name': 'renamed'})
    async with sessions() as db:
        assert (await db.get(Service, 1)).last_checked == checked
    await edit({'url': 'https://replacement.invalid:8443/'})
    async with sessions() as db:
        row = await db.get(Service, 1)
        assert row.last_checked is None
        assert row.health_fail_streak == 0
        assert row.health_detail is None
        assert (row.host, row.port, row.protocol) == ('replacement.invalid', 8443, 'https')


@pytest.mark.asyncio
async def test_serialization_failure_does_not_commit(harness, monkeypatch):
    async def fail_serialization(db, action, data):
        db.add(Service(id=99, name='rollback', host='rollback', port=80, url='http://rollback'))
        await db.flush()
        return {'not_json': object()}
    monkeypatch.setattr(rpc, 'perform', fail_serialization)
    client, sessions = harness
    result = await call(client, 'tools/call', {'name': 'nodedeck_get_card', 'arguments': {'data': {'id': 1}}})
    assert result.json()['result']['isError'] is True
    async with sessions() as db:
        assert await db.get(Service, 99) is None


@pytest.mark.asyncio
async def test_admin_database_failure_is_safe(harness, caplog, capsys):
    client, _ = harness
    async def failing_db():
        raise RuntimeError('CANARY_SECRET database parameters')
        yield
    app = client._transport.app
    app.dependency_overrides[get_db] = failing_db
    response = await client.get('/api/mcp/settings')
    assert response.status_code == 500
    assert response.headers['cache-control'] == 'no-store'
    assert response.headers['x-request-id']
    assert 'CANARY_SECRET' not in response.text + caplog.text + capsys.readouterr().out


@pytest.mark.asyncio
@pytest.mark.parametrize('value', ['0001-01-01T00:00:00+14:00', '9999-12-31T23:59:59-14:00'])
async def test_log_timezone_overflow(harness, value):
    response = await harness[0].get('/api/mcp/logs', params={'since': value})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_host_header_cannot_contain_path(harness):
    response = await call_with_host(harness[0], 'testserver/')
    assert response.status_code == 403


async def call_with_host(client, host):
    return await client.post('/mcp/', headers={'Host': host}, json={'jsonrpc': '2.0', 'id': 1, 'method': 'ping'})


@pytest.mark.asyncio
@pytest.mark.parametrize('cursor', ['', 'CANARY_SECRET'])
async def test_catalog_rejects_unknown_cursor(harness, cursor):
    response = await call(harness[0], 'tools/list', {'cursor': cursor})
    assert response.json()['error']['code'] == -32602
    assert 'CANARY_SECRET' not in response.text


@pytest.mark.asyncio
async def test_tool_session_open_failure_is_redacted(harness, monkeypatch, caplog, capsys):
    client, sessions = harness
    count = 0
    def fail_second():
        nonlocal count
        count += 1
        if count == 2:
            raise RuntimeError('CANARY_SECRET session open failure')
        return sessions()
    monkeypatch.setattr(rpc, 'async_session', fail_second)
    response = await call(client, 'tools/call', {'name': 'nodedeck_get_card', 'arguments': {'data': {'id': 1}}})
    assert response.json()['result']['isError'] is True
    assert 'CANARY_SECRET' not in response.text + caplog.text + capsys.readouterr().out


@pytest.mark.asyncio
async def test_failed_rollback_is_redacted(harness, monkeypatch, caplog, capsys):
    async def fail(db, action, data):
        async def broken_rollback():
            raise RuntimeError('CANARY_SECRET rollback connection details')
        monkeypatch.setattr(db, 'rollback', broken_rollback)
        raise RuntimeError('original failure')
    monkeypatch.setattr(rpc, 'perform', fail)
    response = await call(harness[0], 'tools/call', {'name': 'nodedeck_get_card', 'arguments': {'data': {'id': 1}}})
    assert response.json()['result']['isError'] is True
    assert 'CANARY_SECRET' not in response.text + caplog.text + capsys.readouterr().out


@pytest.mark.asyncio
async def test_private_credential_links_survive_public_edit(harness, monkeypatch):
    import json
    from app.config import settings
    from app.models import ApiKey, CredentialMcpAccess
    from app.vault_records import CredentialLink
    monkeypatch.setattr(settings, "secret_key", "synthetic-local-audit-key")
    client, sessions = harness
    async with sessions() as db:
        key = ApiKey(name="synthetic", secret_encrypted="unused", secret_hint="")
        db.add(key)
        await db.flush()
        ident = key.id
        db.add(CredentialMcpAccess(key_id=ident, enabled=True))
        db.add(access.McpClientCredentials(client_id=1, credential_ids=[ident]))
        db.add_all([CredentialLink(key_id=ident, service_id=i) for i in (1, 2)])
        await db.commit()
    async def invoke(name, data):
        response = await call(client, "tools/call", {"name": "nodedeck_" + name, "arguments": {"data": data}})
        return json.loads(response.json()["result"]["content"][0]["text"])
    result = await invoke("get_credential", {"id": ident})
    assert result["result"]["service_ids"] == [1]
    assert result["result"]["manual_service_ids"] == [1]
    result = await invoke("save_credential", {"id": ident, "service_ids": []})
    assert result["ok"], result
    async with sessions() as db:
        assert list((await db.scalars(select(CredentialLink.service_id).where(CredentialLink.key_id == ident))).all()) == [2]
    result = await invoke("save_credential", {"id": ident, "service_ids": [2]})
    assert result["error"] == "not_found_or_not_allowed"


@pytest.mark.asyncio
@pytest.mark.parametrize("occupied", ["private_card", "child"])
async def test_group_delete_preserves_private_members_and_children(harness, occupied):
    from app.service_groups import ServiceGroup, GroupMember, GroupParent
    client, sessions = harness
    async with sessions() as db:
        db.add_all([ServiceGroup(id=1, name="parent"), ServiceGroup(id=2, name="child")])
        await db.flush()
        db.add(GroupMember(service_id=2, group_id=1) if occupied == "private_card" else GroupParent(group_id=2, parent_id=1))
        await db.commit()
    result = await call(client, "tools/call", {"name": "nodedeck_delete_group", "arguments": {"data": {"id": 1}}})
    assert result.json()["result"]["isError"] is True
    async with sessions() as db:
        assert await db.get(ServiceGroup, 1) is not None


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["mcp_enabled", "scopes", "token_hash"])
async def test_tool_cannot_change_access_controls(harness, field):
    client, sessions = harness
    response = await call(client, "tools/call", {"name": "nodedeck_save_card", "arguments": {"data": {"id": 1, field: True}}})
    assert response.json()["result"]["isError"] is True
    async with sessions() as db:
        assert (await db.get(ServiceMcpAccess, 1)).enabled is True
        assert (await db.get(access.McpClient, 1)).scopes == list(access.SCOPES)


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [
    {"jsonrpc": "CANARY_SECRET", "id": 1, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 1, "method": {"secret": "CANARY_SECRET"}},
    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": ["CANARY_SECRET"]},
])
async def test_invalid_envelope_does_not_log_input(harness, payload, caplog, capsys):
    response = await harness[0].post("/mcp/", json=payload)
    assert response.status_code >= 400 or "error" in response.json()
    assert "CANARY_SECRET" not in caplog.text + capsys.readouterr().out


@pytest.mark.asyncio
async def test_admin_bulk_card_visibility_immediate(harness):
    client, sessions = harness
    assert (await client.get('/api/mcp/clients/1/card-access')).json()['enabled'] == 1
    for enabled in (True, True, False, False, True):
        response = await client.put('/api/mcp/clients/1/card-access', json={"enabled": enabled})
        assert response.status_code == 200
        assert response.json()["enabled"] == (2 if enabled else 0)
        listed = await call(client, 'tools/call', {'name': 'nodedeck_list_cards', 'arguments': {'data': {}}})
        import json
        body = json.loads(listed.json()['result']['content'][0]['text'])
        assert len(body['result']['items']) == (2 if enabled else 0)
    async with sessions() as db:
        db.add(Service(id=3, name='new private', url='http://new', host='new', port=80))
        await db.commit()
        assert (await db.get(Service, 3)).mcp_enabled is False
        assert len((await db.scalars(select(access.McpAudit).where(
            access.McpAudit.operation == 'client.cards.update'))).all()) == 5
    assert (await client.get('/api/mcp/clients/1/card-access')).json()['service_ids'] == [1, 2]
    assert (await client.put('/api/mcp/clients/1/card-access', json={"enabled": "true"})).status_code == 422
    assert (await client.put('/api/mcp/clients/1/card-access', json={"enabled": True, "scopes": []})).status_code == 422


@pytest.mark.asyncio
async def test_bulk_visibility_requires_admin(harness):
    client, _ = harness
    app = client._transport.app
    override = app.dependency_overrides.pop(access.admin_actor)
    try:
        assert (await client.get('/api/mcp/clients/1/card-access')).status_code == 401
        assert (await client.put('/api/mcp/clients/1/card-access', json={"enabled": True})).status_code == 401
    finally:
        app.dependency_overrides[access.admin_actor] = override

@pytest.mark.asyncio
async def test_nested_groups_and_card_write_permissions(harness):
    client, sessions = harness

    async def tool(name, data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_' + name, 'arguments': {'data': data}})
        return json.loads(response.json()['result']['content'][0]['text'])

    parent = None
    ids = []
    for level in range(12):
        result = await tool('save_group', {'name': f'Level {level}', 'parent_id': parent})
        assert result['ok'], result
        assert result['result']['parent_id'] == parent
        parent = result['result']['id']
        ids.append(parent)
    for target in (ids[0], ids[-1]):
        result = await tool('save_group', {'id': ids[0], 'parent_id': target})
        assert result['error'] == 'group_cycle'
    assert (await tool('save_group', {'id': ids[0], 'parent_id': 999999}))['error'] == 'parent_not_found'
    renamed = await tool('save_group', {'id': ids[-1], 'name': 'Renamed'})
    assert renamed['result']['parent_id'] == ids[-2]
    assert (await tool('save_group', {'id': ids[-1], 'parent_id': None}))['result']['parent_id'] is None
    assert (await tool('save_card', {'id': 1, 'description': 'updated by MCP'}))['ok']
    assert (await tool('get_card', {'id': 1}))['result']['description'] == 'updated by MCP'
    assert (await tool('save_card', {'id': 2, 'description': 'private'}))['error'] == 'not_found_or_not_allowed'
    assert (await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:read']})).status_code == 200
    for name, data in [('save_card', {'id': 1, 'name': 'denied'}), ('save_group', {'name': 'denied', 'parent_id': ids[0]})]:
        assert (await tool(name, data))['error'] == 'permission_denied'
    assert (await client.patch('/api/mcp/clients/1', json={'scopes': list(access.SCOPES)})).status_code == 200
    assert (await tool('save_group', {'id': ids[-1], 'parent_id': ids[0]}))['ok']


@pytest.mark.asyncio
async def test_move_group_tool_contract(harness):
    client, sessions = harness
    async def tool(name, data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_' + name, 'arguments': {'data': data}})
        return json.loads(response.json()['result']['content'][0]['text'])
    a = (await tool('save_group', {'name': 'A'}))['result']['id']
    b = (await tool('save_group', {'name': 'B'}))['result']['id']
    assert (await tool('move_group', {'id': b, 'parent_id': a}))['result']['parent_id'] == a
    assert (await tool('move_group', {'id': a, 'parent_id': b}))['error'] == 'group_cycle'
    assert (await tool('move_group', {'id': b}))['error'] == 'invalid_input'
    assert (await tool('move_group', {'id': 9999, 'parent_id': a}))['error'] == 'not_found_or_not_allowed'
    assert (await tool('move_group', {'id': b, 'parent_id': None}))['result']['parent_id'] is None
    await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:read']})
    assert (await tool('move_group', {'id': b, 'parent_id': a}))['error'] == 'permission_denied'


@pytest.mark.asyncio
async def test_delete_credential_permission_visibility_cleanup_and_audit(harness):
    from app.models import ApiKey, CredentialMcpAccess
    from app.vault_records import CredentialDetails, CredentialPublicKey, CredentialLink
    client, sessions = harness
    async with sessions() as db:
        db.add_all([ApiKey(id=i, name='synthetic', secret_encrypted='unused', secret_hint='') for i in (1, 2)])
        await db.flush()
        db.add(CredentialMcpAccess(key_id=1, enabled=True))
        db.add(access.McpClientCredentials(client_id=1, credential_ids=[1]))
        db.add(CredentialDetails(key_id=1, kind='ssh', passphrase_encrypted='unused'))
        db.add(CredentialPublicKey(key_id=1, value='synthetic'))
        db.add_all([CredentialLink(key_id=1, service_id=i) for i in (1, 2)])
        await db.commit()
    async def remove(ident):
        response = await call(client, 'tools/call', {'name': 'nodedeck_delete_credential', 'arguments': {'data': {'id': ident}}})
        return json.loads(response.json()['result']['content'][0]['text'])
    await client.patch('/api/mcp/clients/1', json={'scopes': ['credentials:write']})
    listed = (await call(client, 'tools/list')).json()['result']['tools']
    assert 'nodedeck_delete_credential' not in {t['name'] for t in listed}
    assert (await remove(1))['error'] == 'permission_denied'
    async with sessions() as db:
        assert await db.get(ApiKey, 1) is not None
    await client.patch('/api/mcp/clients/1', json={'scopes': ['credentials:delete']})
    assert (await remove(2))['error'] == 'not_found_or_not_allowed'
    assert (await remove(1)) == {'ok': True, 'result': {'id': 1}}
    assert (await remove(1))['error'] == 'not_found_or_not_allowed'
    async with sessions() as db:
        assert await db.get(ApiKey, 1) is None
        assert await db.get(ApiKey, 2) is not None
        for model in (CredentialDetails, CredentialPublicKey, CredentialLink, CredentialMcpAccess):
            assert (await db.scalar(select(model).where(model.key_id == 1))) is None
        assert len((await db.scalars(select(Service))).all()) == 2
        event = await db.scalar(select(access.McpAudit).where(access.McpAudit.operation == 'delete_credential', access.McpAudit.outcome == 'ok'))
        assert event is not None

@pytest.mark.asyncio
async def test_card_move_delete_independent_permissions_and_cleanup(harness):
    from app.models import ApiKey, ServiceLink, ServiceActionPreference
    from app.vault_records import CredentialLink
    from app.service_groups import ServiceGroup, GroupMember
    client, sessions = harness
    async def tool(name, data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_' + name, 'arguments': {'data': data}})
        return json.loads(response.json()['result']['content'][0]['text'])
    async with sessions() as db:
        db.add(ServiceGroup(id=1, name='target'))
        db.add(ApiKey(id=1, name='keep secret', secret_encrypted='synthetic', secret_hint=''))
        await db.flush()
        db.add(CredentialLink(key_id=1, service_id=1))
        db.add(ServiceLink(service_id=1, name='link', url='http://example.test'))
        db.add(ServiceActionPreference(service_id=1, action='auto'))
        await db.commit()
    await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:write', 'groups:write']})
    for action in ('move_card', 'set_group'):
        assert (await tool(action, {'service_id': 1, 'group_id': 1}))['error'] == 'permission_denied'
    assert (await tool('delete_card', {'id': 1}))['error'] == 'permission_denied'
    assert (await tool('delete_group', {'id': 1}))['error'] == 'permission_denied'
    await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:move']})
    assert (await tool('move_card', {'service_id': 2, 'group_id': 1}))['error'] == 'not_found_or_not_allowed'
    assert (await tool('move_card', {'service_id': 1, 'group_id': 1}))['ok']
    assert (await tool('move_card', {'service_id': 1, 'group_id': 99999}))['error'] == 'not_found_or_not_allowed'
    async with sessions() as db:
        assert (await db.get(GroupMember, 1)).group_id == 1
    assert (await tool('set_group', {'service_id': 1, 'group_id': None}))['ok']
    assert (await tool('move_card', {'service_id': 1}))['error'] == 'invalid_input'
    assert (await tool('move_card', {'service_id': 1, 'group_id': 1}))['ok']
    await client.patch('/api/mcp/clients/1', json={'scopes': ['cards:delete', 'groups:delete']})
    assert (await tool('move_card', {'service_id': 1, 'group_id': None}))['error'] == 'permission_denied'
    assert (await tool('delete_card', {'id': 2}))['error'] == 'not_found_or_not_allowed'
    assert (await tool('delete_group', {'id': 1}))['error'] == 'group_not_empty'
    assert (await tool('delete_card', {'id': 1}))['ok']
    assert (await tool('delete_card', {'id': 1}))['error'] == 'not_found_or_not_allowed'
    assert (await tool('delete_group', {'id': 1}))['ok']
    async with sessions() as db:
        assert await db.get(Service, 1) is None
        assert await db.get(Service, 2) is not None
        assert (await db.get(ApiKey, 1)).secret_encrypted == 'synthetic'
        for model in (CredentialLink, GroupMember, ServiceLink, ServiceActionPreference, ServiceMcpAccess):
            assert await db.scalar(select(model).where(model.service_id == 1)) is None
        assert await db.scalar(select(access.McpAudit).where(access.McpAudit.operation == 'delete_card', access.McpAudit.outcome == 'ok')) is not None

@pytest.mark.asyncio
async def test_individual_card_selection_immediate_and_isolated(harness):
    client, sessions = harness
    second = (await client.post('/api/mcp/clients', json={
        'name': 'Second', 'scopes': ['cards:read'], 'allow_existing_cards': True})).json()
    second_id = second['client']['id']
    async def listed(token):
        client.headers['Authorization'] = f'Bearer {token}'
        response = await call(client, 'tools/call', {'name': 'nodedeck_list_cards', 'arguments': {'data': {}}})
        return [x['id'] for x in json.loads(response.json()['result']['content'][0]['text'])['result']['items']]
    assert sorted(await listed(second['token'])) == [1, 2]
    assert await listed(TOKEN) == [1]
    response = await client.put('/api/mcp/clients/1/card-access', json={'service_ids': [2, 2]})
    assert response.status_code == 200
    assert response.json()['service_ids'] == [2]
    assert response.headers['cache-control'] == 'no-store'
    assert await listed(TOKEN) == [2]
    assert sorted(await listed(second['token'])) == [1, 2]
    await client.put('/api/mcp/clients/1/card-access', json={'enabled': False})
    assert await listed(TOKEN) == []
    assert (await client.get(f'/api/mcp/clients/{second_id}/card-access')).json()['enabled'] == 2
    async with sessions() as db:
        assert (await db.get(ServiceMcpAccess, 1)).enabled
        db.add(Service(id=3, name='private', url='http://host3', host='host3', port=80))
        await db.commit()
    assert sorted(await listed(second['token'])) == [1, 2]


@pytest.mark.asyncio
@pytest.mark.parametrize('body', [{'service_ids': [999]}, {'service_ids': [True]}, {'service_ids': ['1']},
                                  {'service_ids': [-1]}, {'service_ids': [1], 'enabled': True}])
async def test_individual_card_selection_invalid(harness, body):
    client, _ = harness
    assert (await client.put('/api/mcp/clients/1/card-access', json=body)).status_code == 422
    assert (await client.get('/api/mcp/clients/1/card-access')).json()['service_ids'] == [1]


@pytest.mark.asyncio
async def test_new_client_cards_private_and_deleted_grants_removed(harness):
    from app.browser_access import remove_service_data
    client, sessions = harness
    result = (await client.post('/api/mcp/clients', json={'name': 'Private', 'scopes': ['cards:read']})).json()
    ident = result['client']['id']
    assert (await client.get(f'/api/mcp/clients/{ident}/card-access')).json()['service_ids'] == []
    await client.put(f'/api/mcp/clients/{ident}/card-access', json={'service_ids': [2]})
    async with sessions() as db:
        await remove_service_data(db, 2)
        await db.delete(await db.get(Service, 2))
        await db.commit()
        db.add(Service(id=2, name='replacement', url='http://replacement', host='replacement', port=80))
        await db.commit()
    assert (await client.get(f'/api/mcp/clients/{ident}/card-access')).json()['service_ids'] == []
    await client.delete(f'/api/mcp/clients/{ident}')
    assert (await client.put(f'/api/mcp/clients/{ident}/card-access', json={'enabled': True})).status_code == 409


@pytest.mark.asyncio
async def test_client_card_migration_preserves_snapshot(harness):
    client, sessions = harness
    async with sessions() as db:
        await db.delete(await db.get(access.McpClientCards, 1))
        await db.commit()
        assert await access.client_card_ids(db, 1) == []
        await access.migrate_client_cards(db)
        await db.commit()
        assert await access.client_card_ids(db, 1) == [1]
        db.add(ServiceMcpAccess(service_id=2, enabled=True))
        await db.commit()
        await access.migrate_client_cards(db)
        await db.commit()
        assert await access.client_card_ids(db, 1) == [1]
    assert (await client.put('/api/mcp/card-access', json={'enabled': True})).status_code in (404, 405)


@pytest.mark.asyncio
async def test_vault_visibility_persists_and_applies_to_existing_mcp_client(harness, monkeypatch):
    from app.auth import get_current_user
    harness[0]._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    from app.config import settings
    monkeypatch.setattr(settings, "secret_key", "synthetic-local-audit-key")
    client, sessions = harness
    response = await client.post("/api/keys", json={"name": "visibility regression", "secret": "synthetic"})
    assert response.status_code == 200
    ident = response.json()["id"]
    assert (await client.put("/api/mcp/clients/1/credential-access", json={"credential_ids": [ident]})).status_code == 200
    assert response.json()["mcp_enabled"] is False

    async def visible():
        response = await call(client, "tools/call", {
            "name": "nodedeck_get_credential", "arguments": {"data": {"id": ident}}})
        return json.loads(response.json()["result"]["content"][0]["text"])["ok"]

    assert await visible() is False
    for enabled in (True, False, True):
        response = await client.patch(f"/api/keys/{ident}", json={"name": "visibility regression", "mcp_enabled": enabled})
        assert response.status_code == 200
        assert response.json()["mcp_enabled"] is enabled
        rows = (await client.get("/api/keys")).json()
        assert next(row for row in rows if row["id"] == ident)["mcp_enabled"] is enabled
        assert await visible() is enabled
        # A metadata edit without an explicit visibility change must preserve it.
        response = await client.patch(f"/api/keys/{ident}", json={"name": "renamed", "service_ids": [1]})
        assert response.status_code == 200
        assert response.json()["mcp_enabled"] is enabled
        assert await visible() is enabled
    # A rejected save must not partially revoke access.
    response = await client.patch(f"/api/keys/{ident}", json={
        "name": "invalid link", "service_ids": [999999], "mcp_enabled": False})
    assert response.status_code in (404, 422)
    assert await visible() is True
    # MCP metadata updates cannot reset the owner's permission.
    response = await call(client, "tools/call", {
        "name": "nodedeck_save_credential", "arguments": {"data": {"id": ident, "name": "MCP rename"}}})
    assert not response.json()["result"].get("isError", False)
    assert await visible() is True


@pytest.mark.asyncio
@pytest.mark.parametrize("value", ["false", "true", 0, 1, None, [], {}])
async def test_vault_visibility_rejects_non_boolean_values(harness, value):
    from app.auth import get_current_user
    harness[0]._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    response = await harness[0].post("/api/keys", json={
        "name": "invalid visibility", "secret": "synthetic", "mcp_enabled": value})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_mcp_bearer_does_not_authorize_vault_visibility_edit(harness):
    response = await harness[0].patch("/api/keys/1", json={"name": "forbidden", "mcp_enabled": True})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_visibility_only_patch_preserves_ssh_and_revokes_every_operation(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings
    client, _ = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, "secret_key", "synthetic-local-audit-key")
    original = {"name": "SSH audit", "kind": "ssh", "secret": "synthetic-private",
                "public_key": "synthetic-public", "passphrase": "synthetic-pass",
                "username": "audit", "url": "ssh://example.test", "notes": "keep",
                "pinned": True, "service_ids": [1, 2]}
    created = await client.post("/api/keys", json=original)
    assert created.status_code == 200
    ident = created.json()["id"]
    assert (await client.put("/api/mcp/clients/1/credential-access", json={"credential_ids": [ident]})).status_code == 200

    async def tool(action, data):
        response = await call(client, "tools/call", {
            "name": "nodedeck_" + action, "arguments": {"data": data}})
        return json.loads(response.json()["result"]["content"][0]["text"])

    for enabled in (True, False, True):
        response = await client.patch(f"/api/keys/{ident}", json={"mcp_enabled": enabled})
        assert response.status_code == 200
        saved = response.json()
        for field in ("name", "kind", "public_key", "username", "url", "notes", "pinned"):
            assert saved[field] == original[field]
        assert sorted(saved["manual_service_ids"]) == [1, 2]
        assert saved["has_passphrase"] is True
        reveal = (await client.get(f"/api/keys/{ident}/reveal")).json()
        assert reveal == {"secret": original["secret"], "passphrase": original["passphrase"]}
        assert (await tool("get_credential", {"id": ident}))["ok"] is enabled
        assert (await tool("reveal_credential", {"id": ident}))["ok"] is enabled
        items = (await tool("list_credentials", {}))["result"]["items"]
        assert (ident in [row["id"] for row in items]) is enabled
        if not enabled:
            for action in ("save_credential", "delete_credential"):
                assert (await tool(action, {"id": ident}))["error"] == "not_found_or_not_allowed"
    # Explicit removal still works, while omitted fields remain intact.
    response = await client.patch(f"/api/keys/{ident}", json={
        "notes": None, "service_ids": [], "public_key": "", "passphrase": ""})
    assert response.status_code == 200
    assert response.json()["notes"] is None
    assert response.json()["manual_service_ids"] == []
    assert response.json()["public_key"] is None
    assert response.json()["has_passphrase"] is False
    assert response.json()["mcp_enabled"] is True


@pytest.mark.asyncio
async def test_revoking_secret_scope_keeps_metadata_but_blocks_reveal(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings
    client, _ = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, "secret_key", "synthetic-local-audit-key")
    created = await client.post("/api/keys", json={
        "name": "scope audit", "secret": "synthetic-private", "mcp_enabled": True})
    ident = created.json()["id"]
    assert (await client.put("/api/mcp/clients/1/credential-access", json={"credential_ids": [ident]})).status_code == 200
    for scopes, allowed in ((["credentials:read", "secrets:read"], True),
                            (["credentials:read"], False)):
        assert (await client.patch("/api/mcp/clients/1", json={"scopes": scopes})).status_code == 200
        for action in ("get_credential", "reveal_credential"):
            response = await call(client, "tools/call", {
                "name": "nodedeck_" + action, "arguments": {"data": {"id": ident}}})
            result = json.loads(response.json()["result"]["content"][0]["text"])
            assert result["ok"] is (allowed or action == "get_credential")
            if action == "reveal_credential" and not allowed:
                assert result["error"] == "permission_denied"

@pytest.mark.asyncio
async def test_network_analysis_policy_permissions_and_inventory(harness, monkeypatch):
    from app import ip_analysis as network
    client, sessions = harness
    probes = []

    async def fake_probe(ip):
        probes.append(ip)
        return "responding" if ip.endswith('.4') else "candidate"

    monkeypatch.setattr(network, 'probe', fake_probe)

    async def invoke(action, data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_' + action, 'arguments': {'data': data}})
        return json.loads(response.json()['result']['content'][0]['text'])

    assert (await invoke('check_ip', {'ip': '192.168.1.3'}))['ok'] is False
    policy = {'enabled': True, 'allowed_cidrs': ['192.168.1.0/24'], 'exclusions': ['192.168.1.1'], 'max_hosts': 4}
    assert (await client.put('/api/mcp/network-settings', json=policy)).status_code == 200
    async with sessions() as db:
        row = await db.get(Service, 2)
        row.host = '192.168.1.2'
        row.name = 'PRIVATE_CANARY'
        await db.commit()
    result = await invoke('find_available_ips', {'network': '192.168.1.0/24'})
    assert result['ok']
    assert 'PRIVATE_CANARY' not in json.dumps(result)
    result = result['result']
    assert [r['status'] for r in result['results']] == ['excluded', 'known_in_use', 'candidate', 'responding']
    assert result['candidates'] == ['192.168.1.3']
    assert result['next_offset'] == 4 and not result['reserved']
    assert probes == ['192.168.1.3', '192.168.1.4']
    for data in [{'ip': '8.8.8.8'}, {'ip': 'localhost'}, {'ip': '::1'}, {'ip': '192.168.1.3;id'}]:
        assert not (await invoke('check_ip', data))['ok']
    for data in [{'network': '192.168.0.0/16'}, {'network': '192.168.1.0/24', 'offset': 254}, {'network': '192.168.1.0/24', 'offset': True}]:
        assert not (await invoke('find_available_ips', data))['ok']
    for scope in ([], ['network:analyze'], []):
        response = await client.patch('/api/mcp/clients/1', json={'scopes': scope})
        assert response.status_code == 200
        result = await invoke('check_ip', {'ip': '192.168.1.3'})
        assert result['ok'] == bool(scope)
        names = [t['name'] for t in (await call(client, 'tools/list')).json()['result']['tools']]
        assert ('nodedeck_check_ip' in names) == bool(scope)


@pytest.mark.asyncio
@pytest.mark.parametrize('policy', [
    {'enabled': True}, {'allowed_cidrs': ['0.0.0.0/0']}, {'allowed_cidrs': ['127.0.0.0/8']},
    {'allowed_cidrs': ['192.168.1.1/24']}, {'allowed_cidrs': ['::/0']}, {'exclusions': ['hostname']},
    {'max_hosts': 65}, {'max_hosts': True}, {'enabled': 'true'}, {'unknown': 1},
])
async def test_invalid_network_policy(harness, policy):
    client, _ = harness
    assert (await client.put('/api/mcp/network-settings', json=policy)).status_code == 422
    assert (await client.get('/api/mcp/network-settings')).json()['enabled'] is False

@pytest.mark.asyncio
async def test_independent_credential_selection_and_immediate_revocation(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings
    client, sessions = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, 'secret_key', 'synthetic-only')
    ids = []
    for name, links in [('standalone', []), ('linked', [1])]:
        response = await client.post('/api/keys', json={'name': name, 'secret': 'synthetic-value',
                                                      'service_ids': links, 'mcp_enabled': True})
        assert response.status_code == 200
        ids.append(response.json()['id'])
    async def tool(action, data):
        response = await call(client, 'tools/call', {'name': 'nodedeck_' + action, 'arguments': {'data': data}})
        return json.loads(response.json()['result']['content'][0]['text'])
    # Existing card permission cannot grant its credential, and no policy fails closed.
    for ident in ids:
        assert (await tool('get_credential', {'id': ident}))['error'] == 'not_found_or_not_allowed'
    path = '/api/mcp/clients/1/credential-access'
    response = await client.put(path, json={'credential_ids': [ids[0], ids[0]]})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    assert response.json()['credential_ids'] == [ids[0]]
    assert all(set(row) == {'id', 'name', 'mcp_enabled', 'metadata_blocked_by', 'secret_blocked_by'}
               for row in response.json()['credentials'])
    assert 'synthetic-value' not in response.text
    assert (await tool('get_credential', {'id': ids[0]}))['ok']
    assert (await tool('reveal_credential', {'id': ids[0]}))['ok']
    assert [row['id'] for row in (await tool('list_credentials', {}))['result']['items']] == [ids[0]]
    for action in ['get_credential', 'reveal_credential', 'save_credential', 'delete_credential']:
        assert (await tool(action, {'id': ids[1]}))['error'] == 'not_found_or_not_allowed'
    # New clients start empty, even with every scope and all cards.
    second = (await client.post('/api/mcp/clients', json={'name': 'second', 'scopes': list(access.SCOPES),
                                                       'allow_existing_cards': True})).json()
    assert (await client.get(f"/api/mcp/clients/{second['client']['id']}/credential-access")).json()['credential_ids'] == []
    original = client.headers['Authorization']
    client.headers['Authorization'] = 'Bearer ' + second['token']
    assert not (await tool('get_credential', {'id': ids[0]}))['ok']
    client.headers['Authorization'] = original
    assert (await client.put(path, json={'enabled': False})).status_code == 200
    for action in ['get_credential', 'reveal_credential', 'save_credential', 'delete_credential']:
        assert (await tool(action, {'id': ids[0]}))['error'] == 'not_found_or_not_allowed'
    assert (await tool('list_credentials', {}))['result']['items'] == []
    # Card grant is unchanged by credential selection.
    assert (await client.get('/api/mcp/clients/1/card-access')).json()['service_ids'] == [1]


@pytest.mark.asyncio
@pytest.mark.parametrize('body', [{'credential_ids': [True]}, {'credential_ids': ['1']},
    {'credential_ids': [0]}, {'credential_ids': [-1]}, {'credential_ids': [2**63]},
    {'credential_ids': [99999]}, {'credential_ids': None}, {'enabled': 'true'},
    {'credential_ids': [], 'enabled': True}, {'credential_ids': [], 'secret': 'private'}])
async def test_credential_selection_rejects_invalid_input(harness, body):
    assert (await harness[0].put('/api/mcp/clients/1/credential-access', json=body)).status_code == 422


@pytest.mark.asyncio
async def test_credential_selection_requires_admin_and_active_client(harness):
    client, sessions = harness
    assert (await client.get('/api/mcp/clients/999/credential-access')).status_code == 404
    assert (await client.delete('/api/mcp/clients/1')).status_code == 200
    assert (await client.put('/api/mcp/clients/1/credential-access', json={'enabled': True})).status_code == 409
    del client._transport.app.dependency_overrides[access.admin_actor]
    for method in ['get', 'put']:
        response = await client.request(method, '/api/mcp/clients/1/credential-access',
                                        json={'enabled': True} if method == 'put' else None)
        assert response.status_code == 401


@pytest.mark.asyncio
async def test_credential_migration_snapshot_and_delete_cleanup(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings
    client, sessions = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, 'secret_key', 'synthetic-only')
    async def create(name):
        return (await client.post('/api/keys', json={'name': name, 'secret': 'synthetic', 'mcp_enabled': True})).json()['id']
    first = await create('first')
    async with sessions() as db:
        assert await access.client_credential_ids(db, 1) == []
        await access.migrate_client_credentials(db)
        await db.commit()
        assert await access.client_credential_ids(db, 1) == [first]
    second = await create('second')
    async with sessions() as db:
        await access.migrate_client_credentials(db)
        await db.commit()
        assert await access.client_credential_ids(db, 1) == [first]
    assert (await client.delete(f'/api/keys/{first}')).status_code == 200
    assert (await client.get('/api/mcp/clients/1/credential-access')).json()['credential_ids'] == []
    assert (await client.put('/api/mcp/clients/1/credential-access', json={'credential_ids': [second]})).status_code == 200
    response = await call(client, 'tools/call', {'name': 'nodedeck_delete_credential', 'arguments': {'data': {'id': second}}})
    assert not response.json()['result'].get('isError', False)
    reused = await create('replacement')
    assert reused in [first, second]  # SQLite reuses IDs; grants must not follow them.
    assert (await client.get('/api/mcp/clients/1/credential-access')).json()['credential_ids'] == []

    assert (await client.put('/api/mcp/clients/1/credential-access', json={'credential_ids': [reused]})).status_code == 200
    assert (await client.post('/api/keys/clear', json={'confirmation': 'ОЧИСТИТЬ'})).status_code == 200
    replacement = await create('after clear')
    assert replacement == reused
    assert (await client.get('/api/mcp/clients/1/credential-access')).json()['credential_ids'] == []


@pytest.mark.asyncio
async def test_concurrent_credential_pair_updates_preserve_links(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings

    client, sessions = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, "secret_key", "synthetic-only")
    async with sessions() as db:
        service = await db.get(Service, 1)
        service.host = "192.0.2.1"
        service.port = 80
        service.url = "http://192.0.2.1:80"
        db.add_all([Service(id=i, name=f"card{i}", url=f"http://host{i}", host=f"host{i}", port=80)
                    for i in (3, 4)])
        await db.commit()
    created = await client.post("/api/keys", json={
        "name": "record", "secret": "synthetic-value", "service_ids": [1], "url": "http://192.0.2.1:80",
    })
    assert created.status_code == 200
    path = f"/api/keys/{created.json()['id']}"
    results = await asyncio.gather(client.put(f"{path}/links/2"), client.put(f"{path}/links/3"))
    assert [result.status_code for result in results] == [200, 200]
    assert (await client.put(f"{path}/links/2")).status_code == 200
    stale = await client.patch(path, json={"service_ids": [2], "expected_service_ids": [1]})
    assert stale.status_code == 409
    results = await asyncio.gather(client.delete(f"{path}/links/1"), client.put(f"{path}/links/4"))
    assert [result.status_code for result in results] == [200, 200]
    updated = (await client.patch(path, json={"name": "renamed", "mcp_enabled": True})).json()
    assert sorted(updated["manual_service_ids"]) == [2, 3, 4]
    assert updated["auto_service_ids"] == [1]


@pytest.mark.asyncio
async def test_transfer_and_editor_share_group_tree_rules(harness):
    from app.auth import get_current_user

    client, _ = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    document = {
        "format": "netdash-cards", "version": 1,
        "groups": [
            {"ref": "g1", "name": "Root"},
            {"ref": "g2", "name": "Branch", "parent": "g1"},
            {"ref": "g3", "name": "Subbranch", "parent": "g2"},
            {"ref": "g4", "name": "Leaf", "parent": "g3"},
        ],
        "cards": [{"ref": "x", "name": "Card", "url": "https://demo.example.test", "group": "g4"}],
    }
    body = {"document": document, "selected_refs": ["x"]}
    preview = await client.post("/api/transfer/preview", json=body)
    assert preview.status_code == 200 and preview.json()["merge_warning"] is None
    assert (await client.post("/api/transfer/import", json=body)).status_code == 200
    path = "/api/service-groups"
    groups = {row["name"]: row for row in (await client.get(path)).json()}
    for name, parent in [("Leaf", "Subbranch"), ("Subbranch", "Branch"), ("Branch", "Root")]:
        assert groups[name]["parent_id"] == groups[parent]["id"]
    assert len(groups["Leaf"]["service_ids"]) == 1

    no_groups = {**document, "groups": [], "cards": [
        {"ref": "y", "name": "Standalone", "url": "https://other.example.test"},
    ]}
    for operation in ["preview", "import"]:
        response = await client.post(f"/api/transfer/{operation}", json={"document": no_groups})
        assert response.status_code == 200
    before = (await client.get(path)).json()

    cycle = {**document, "groups": [
        {"ref": "g1", "name": "Root", "parent": "g4"},
        {"ref": "g4", "name": "Leaf", "parent": "g1"},
    ]}
    assert (await client.post("/api/transfer/preview", json={"document": cycle})).status_code == 422
    cycle["groups"][1].pop("parent")
    cycle["cards"][0] = {**cycle["cards"][0], "group": "g1"}
    cycle_body = {"document": cycle, "include_all_groups": True}
    preview = await client.post("/api/transfer/preview", json=cycle_body)
    assert preview.status_code == 200 and preview.json()["merge_warning"]
    assert (await client.post("/api/transfer/import", json=cycle_body)).status_code == 409
    assert (await client.put(f"{path}/{groups['Root']['id']}", json={
        "name": "Root", "parent_id": groups["Leaf"]["id"],
    })).status_code == 422
    assert (await client.get(path)).json() == before


@pytest.mark.asyncio
async def test_effective_credential_access_matches_mcp(harness, monkeypatch):
    from app.auth import get_current_user
    from app.config import settings

    client, sessions = harness
    client._transport.app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(id=1)
    monkeypatch.setattr(settings, "secret_key", "synthetic-only")
    ids = []
    for index, enabled in enumerate([True, False, True, False]):
        result = await client.post("/api/keys", json={
            "name": f"record {index}", "secret": "synthetic-value", "mcp_enabled": enabled,
        })
        assert result.status_code == 200
        ids.append(result.json()["id"])
    path = "/api/mcp/clients/1/credential-access"
    assert (await client.put(path, json={"credential_ids": ids[:2]})).status_code == 200

    for scopes in [["credentials:read", "secrets:read"], ["credentials:read"], ["secrets:read"]]:
        async with sessions.begin() as db:
            (await db.get(access.McpClient, 1)).scopes = scopes
        response = (await client.get(path)).json()
        rows = {row["id"]: row for row in response["credentials"]}
        assert response["enabled"] == 2
        assert response["effective_metadata"] == int("credentials:read" in scopes)
        assert response["effective_secrets"] == int("secrets:read" in scopes)
        for ident, base in zip(ids, [[], ["record_disabled"], ["not_selected"],
                                     ["not_selected", "record_disabled"]]):
            for channel, scope, operation in [
                ("metadata", "credentials:read", "get_credential"),
                ("secret", "secrets:read", "reveal_credential"),
            ]:
                blockers = rows[ident][f"{channel}_blocked_by"]
                assert blockers == base + ([] if scope in scopes else ["scope_missing"])
                result = await call(client, "tools/call", {
                    "name": f"nodedeck_{operation}", "arguments": {"data": {"id": ident}},
                })
                assert bool(result.json()["result"].get("isError")) == bool(blockers)
    async with sessions.begin() as db:
        (await db.get(access.McpSettings, 1)).enabled = False
    assert "server_disabled" in (await client.get(path)).json()["credentials"][0]["secret_blocked_by"]
    assert (await client.delete("/api/mcp/clients/1")).status_code == 200
    response = (await client.get(path)).json()
    assert response["effective_secrets"] == response["effective_metadata"] == 0
    assert "client_inactive" in response["credentials"][0]["secret_blocked_by"]
