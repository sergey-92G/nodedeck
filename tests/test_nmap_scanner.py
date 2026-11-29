import asyncio
import sys
from unittest.mock import AsyncMock, patch

import pytest

from app import nmap_scanner, scanner, processes


XML = b'''<nmaprun><host><address addr="192.0.2.1" addrtype="ipv4"/><ports>
<port protocol="tcp" portid="45678"><state state="open"/><service name="http" method="probed"/></port>
<port protocol="tcp" portid="22"><state state="closed"/></port>
</ports></host></nmaprun>'''


def test_xml_scope_and_states():
    assert nmap_scanner.parse_results(XML, {"192.0.2.1"}) == [("192.0.2.1", 45678, {"name": "http", "method": "probed"})]
    assert nmap_scanner.parse_results(XML, {"192.0.2.2"}) == []


def test_full_range_no_ping_and_no_shell():
    async def run():
        with patch.object(nmap_scanner.shutil, "which", return_value="nmap"), patch.object(nmap_scanner, "run_process", AsyncMock(return_value=XML)) as execute:
            result = await nmap_scanner.probe(["192.0.2.1"], list(range(1, 65536)))
            assert result[0][1] == 45678
            args = execute.call_args.args
            assert args[args.index("-p") + 1] == "1-65535"
            assert "-Pn" in args and "-sV" in args
            assert "--max-rate" in args
            assert "--max-parallelism" in args
            assert execute.call_args.kwargs["terminal"] is True
            with pytest.raises(ValueError):
                await nmap_scanner.probe(["192.0.2.1; echo bad"], [80])
    asyncio.run(run())


def test_missing_scanner_fails_without_fallback():
    async def run():
        with patch.object(nmap_scanner.shutil, "which", return_value=None):
            with pytest.raises(scanner.ScanError):
                await nmap_scanner.probe(["192.0.2.1"], [80])
    asyncio.run(run())


def test_subprocess_cancel_timeout_and_output_limit():
    async def run():
        real = asyncio.create_subprocess_exec
        started = asyncio.Event()
        children = []
        async def launch(*args, **kwargs):
            child = await real(*args, **kwargs)
            children.append(child)
            started.set()
            return child
        with patch.object(processes.asyncio, "create_subprocess_exec", launch):
            task = asyncio.create_task(processes.run_process(sys.executable, "-c", "import time; time.sleep(60)"))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert children[-1].returncode is not None
            with pytest.raises(TimeoutError):
                await processes.run_process(sys.executable, "-c", "import time; time.sleep(60)", timeout=.1)
            assert children[-1].returncode is not None
            with pytest.raises(RuntimeError):
                await processes.run_process(sys.executable, "-c", "print('x'*1000)", limit=100)
            assert children[-1].returncode is not None
    asyncio.run(run())


def test_manual_chunks_cover_all_original_hosts():
    async def run():
        visited = []
        async def probe(hosts, ports, **kwargs):
            visited.extend(hosts)
            return []
        with patch.object(nmap_scanner, 'discover_hosts', AsyncMock(side_effect=lambda hosts, ports, progress: hosts)), patch.object(nmap_scanner, 'probe', probe), patch.object(scanner.asyncio, 'sleep', AsyncMock()):
            await scanner.scan_networks(['192.0.2.0/24'], manual_scan=True, host_only_entries=False)
        assert len(set(visited)) == 254
        assert '192.0.2.15' in visited and '192.0.2.16' in visited
    asyncio.run(run())


def test_background_chunks_cover_every_host():
    import ipaddress
    from app.discovery_pipeline import chunk_hosts
    hosts = [host for chunk in ipaddress.ip_network('192.0.2.0/24').subnets(new_prefix=28)
             for host in chunk_hosts(str(chunk), '192.0.2.0/24')]
    assert len(hosts) == len(set(hosts)) == 254
    assert '192.0.2.15' in hosts and '192.0.2.16' in hosts
    assert scanner.count_hosts_in_cidrs(['192.0.2.0/31', '192.0.2.2/32']) == 3


def test_failed_identification_drains_siblings():
    async def run():
        started, stopped = asyncio.Event(), asyncio.Event()
        async def identify(host, port):
            if port == 80:
                await started.wait()
                raise RuntimeError('recognition failed')
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        with patch.object(nmap_scanner, 'probe', AsyncMock(return_value=[('192.0.2.1', 80, {}), ('192.0.2.1', 81, {})])), patch.object(scanner, '_identify_service', identify):
            with pytest.raises(RuntimeError):
                await nmap_scanner.scan('192.0.2.1/32', full_scan=False, host_scan_ports=None, host_only_entries=True, progress_callback=None, service_callback=None, manual_scan=True)
        assert stopped.is_set()
    asyncio.run(run())


def test_http_fingerprint_stops_reading_large_response():
    import httpx
    async def run():
        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'<html><title>Test application</title>' + b'x' * 8192
                raise AssertionError('Scanner read beyond fingerprint budget')
        real_client = httpx.AsyncClient
        def respond(request):
            return httpx.Response(200, headers={'Content-Type': 'text/html'}, stream=Stream())
        with patch.object(scanner.httpx, 'AsyncClient', side_effect=lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(respond))):
            service, status = await scanner._probe_http_detailed('192.0.2.1', 45678, schemes=['http'])
        assert status == 200 and service.protocol == 'http'
    asyncio.run(run())


def test_raw_ssl_failure_tries_next_scheme():
    import ssl
    import httpx
    async def run():
        visited = []
        real_client = httpx.AsyncClient
        def respond(request):
            visited.append(request.url.scheme)
            if request.url.scheme == 'https':
                raise ssl.SSLError('TLSV1_ALERT_INTERNAL_ERROR')
            return httpx.Response(200, text='<html><title>Grafana</title></html>')
        with patch.object(scanner.httpx, 'AsyncClient', side_effect=lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(respond))):
            service, status = await scanner._probe_http_detailed('192.0.2.1', 45678, schemes=['https','http'])
        assert visited == ['https','http']
        assert status == 200 and service.protocol == 'http'
    asyncio.run(run())


def test_ssl_failure_does_not_abort_scan_or_lose_nmap_evidence():
    import ssl
    async def run():
        saved = []
        async def identify(host, port):
            if port == 443:
                raise ssl.SSLError('TLSV1_ALERT_INTERNAL_ERROR')
            return scanner._tcp_fallback_service(host, port, protocol='http')
        async def found(service):
            saved.append(service)
        evidence = {'name':'http','tunnel':'ssl','method':'probed','conf':'10'}
        with patch.object(nmap_scanner, 'probe', AsyncMock(return_value=[('192.0.2.1',443,evidence),('192.0.2.1',80,{})])), patch.object(scanner, '_identify_service', identify):
            await nmap_scanner.scan('192.0.2.1/32', full_scan=False, host_scan_ports=None, host_only_entries=False, progress_callback=None, service_callback=found, manual_scan=True)
        assert {s.port for s in saved} == {80,443}
        failed = next(s for s in saved if s.port == 443)
        assert failed.detection['nmap'] == evidence
        assert failed.protocol == 'https'
        assert failed.health_detail
    asyncio.run(run())


@pytest.mark.parametrize("ports", [[], [True], [80.5], ["80"], [0], [65536]])
def test_invalid_ports_rejected_before_discovery(ports):
    async def run():
        with patch.object(nmap_scanner, "discover_hosts", AsyncMock()) as discover:
            with pytest.raises(ValueError):
                await nmap_scanner.scan("192.0.2.0/29", full_scan=False, host_scan_ports=None,
                    host_only_entries=False, progress_callback=None, service_callback=None,
                    manual_scan=True, ports=ports)
            discover.assert_not_awaited()
    asyncio.run(run())


def test_results_reject_unrequested_malformed_and_duplicate_ports():
    xml = b'<nmaprun><host><address addr="192.0.2.1" addrtype="ipv4"/><ports>'
    for port in ("80", "80", "443", "bad", "0", "65536"):
        xml += f'<port protocol="tcp" portid="{port}"><state state="open"/></port>'.encode()
    xml += b'</ports></host></nmaprun>'
    assert nmap_scanner.parse_results(xml, {"192.0.2.1"}, {80}) == [("192.0.2.1", 80, {})]


def test_probe_filters_ports_outside_requested_scope():
    async def run():
        with patch.object(nmap_scanner.shutil, "which", return_value="nmap"), patch.object(nmap_scanner, "run_process", AsyncMock(return_value=XML)):
            assert await nmap_scanner.probe(["192.0.2.1"], [80]) == []
    asyncio.run(run())
