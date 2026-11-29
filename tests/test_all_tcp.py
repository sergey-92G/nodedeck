"""Complete TCP discovery; every network boundary is replaced with a fake."""
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from app import scanner, nmap_scanner, incremental_discovery, discovery_pipeline as pipeline
from app.config import Settings, settings


class FullPortTests(unittest.IsolatedAsyncioTestCase):
    def test_explicit_profile_uses_current_names(self):
        self.assertEqual(Settings._scan_port_profile("all_tcp"), "all_tcp")
        self.assertEqual(Settings._scan_port_profile("all"), "safe")
        with patch.object(settings, "scan_port_profile", "all_tcp"):
            ports = scanner.resolve_manual_scan_ports()
        self.assertEqual(ports, list(range(1, 65536)))

    async def test_background_finds_host_with_only_custom_port(self):
        service = scanner.DiscoveredService(
            host="192.0.2.1", port=45678, name="Example", url="http://192.0.2.1:45678",
            protocol="http", icon="globe",
        )
        profile = pipeline.get_profile_config("normal")
        with patch.object(settings, "scan_port_profile", "all_tcp"), patch.object(
            pipeline, "chunk_hosts", return_value=["192.0.2.1"]
        ), patch.object(nmap_scanner, "probe", AsyncMock(side_effect=lambda hosts, ports, **kw: [("192.0.2.1",45678,{})] if 45678 in ports else [])) as probe, patch.object(
            scanner, "_identify_service", AsyncMock(return_value=service)
        ), patch.object(incremental_discovery, "baseline", AsyncMock(return_value={})), patch.object(
            incremental_discovery, "open_endpoints", AsyncMock(return_value=[("192.0.2.1", 45678)])
        ) as tcp, patch.object(settings, "discovery_nmap_mode", "new_endpoints"
        ), patch("app.main._upsert_service", new_callable=AsyncMock) as save:
            live, ports, count = await pipeline._tier1_tcp_discovery("192.0.2.1/32", profile)
        self.assertEqual(tcp.call_args.args[1], list(range(1, 65536)))
        self.assertEqual(sorted(p for call in probe.call_args_list for p in call.args[1]), [45678])
        self.assertEqual(live, {"192.0.2.1"})
        self.assertEqual(count, 1)
        save.assert_awaited_once_with(service)

    async def test_manual_does_not_require_ping_or_standard_port(self):
        with patch.object(settings, "scan_port_profile", "all_tcp"), patch.object(
            scanner, "discover_live_hosts", AsyncMock(side_effect=AssertionError("must not prefilter"))
        ), patch.object(nmap_scanner, "probe", AsyncMock(return_value=[])) as probe:
            await scanner.scan_network("192.0.2.1/32", manual_scan=True, host_only_entries=False)
        self.assertEqual(probe.call_args.args[0], ["192.0.2.1"])
        self.assertEqual(sorted(p for call in probe.call_args_list for p in call.args[1]), list(range(1, 65536)))

    async def test_unresponsive_candidate_does_not_become_host_card(self):
        with patch.object(settings, "scan_port_profile", "all_tcp"), patch.object(
            nmap_scanner, "probe", AsyncMock(return_value=[])
        ), patch.object(scanner, "get_local_ip", return_value="192.0.2.254"), patch.object(
            scanner, "_create_host_only_service_async", AsyncMock()
        ) as host_card:
            result = await scanner.scan_network("192.0.2.1/32", manual_scan=True, host_only_entries=True)
        self.assertEqual(result, [])
        host_card.assert_not_awaited()

    async def test_http_and_https_on_arbitrary_port(self):
        real_client = httpx.AsyncClient
        for scheme in ("http", "https"):
            def respond(request):
                if request.url.scheme != scheme:
                    raise httpx.ConnectError("wrong protocol", request=request)
                return httpx.Response(200, text="<html><title>Custom App</title></html>",
                                      headers={"content-type": "text/html"})

            def client(**kwargs):
                return real_client(**kwargs, transport=httpx.MockTransport(respond))

            with patch.object(scanner.httpx, "AsyncClient", side_effect=client):
                service = await scanner._identify_service("192.0.2.1", 45678)
            self.assertEqual(service.name, "Custom App")
            self.assertEqual(service.protocol, scheme)
            self.assertTrue(scanner._is_dashboard_worthy(service))

    async def test_open_nonweb_port_is_not_mislabelled_http(self):
        with patch.object(scanner, "_probe_http", AsyncMock(return_value=None)), patch.object(scanner.asyncio, "open_connection", AsyncMock(side_effect=OSError("closed"))):
            service = await scanner._identify_service("192.0.2.1", 8080)
        self.assertEqual(service.protocol, "tcp")
        self.assertTrue(service.url.startswith("tcp://"))


class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovered_endpoint_is_saved_once_without_pinning(self):
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from app import main
        from app.database import Base
        from app.models import Service

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            item = scanner.DiscoveredService(host="192.0.2.1", port=45678,
                name="Custom App", url="https://192.0.2.1:45678", protocol="https",
                icon="globe")
            with patch.object(main, "async_session", sessions), patch.object(
                main, "lookup_mac_for_ip", AsyncMock(return_value=None)
            ):
                await main._upsert_service(item)
                await main._upsert_service(item)
            async with sessions() as db:
                rows = (await db.execute(select(Service))).scalars().all()
                self.assertEqual(len(rows), 1)
                self.assertTrue(rows[0].auto_discovered)
                self.assertFalse(rows[0].pinned)
                self.assertEqual(rows[0].protocol, "https")
        finally:
            await engine.dispose()

    async def test_current_schema_home_setting_roundtrip(self):
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from app import main
        from app.database import Base
        from app.models import AppSettings
        from app.schemas import AppSettingsUpdate

        engine = create_async_engine("sqlite+aiosqlite:///:memory:")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            sessions = async_sessionmaker(engine, expire_on_commit=False)
            async with sessions() as db:
                db.add(AppSettings())
                await db.commit()
            async with sessions() as db:
                current = await main._get_or_create_settings(db)
                self.assertTrue(main._settings_to_out(current).home_show_discovered_apps)
                result = await main.update_settings(AppSettingsUpdate(home_show_discovered_apps=False), db, None)
                self.assertFalse(result.home_show_discovered_apps)
            async with sessions() as db:
                current = await main._get_or_create_settings(db)
                self.assertFalse(current.home_show_discovered_apps)
        finally:
            await engine.dispose()
