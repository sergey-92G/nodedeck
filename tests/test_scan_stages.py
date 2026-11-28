import asyncio
from unittest.mock import AsyncMock, patch

from app import nmap_scanner, scanner


def test_discovery_filters_down_and_foreign_hosts_and_bounds_load():
    async def run():
        xml=b'''<nmaprun><host><status state="up"/><address addrtype="ipv4" addr="192.0.2.1"/></host>
        <host><status state="down"/><address addrtype="ipv4" addr="192.0.2.2"/></host>
        <host><status state="up"/><address addrtype="ipv4" addr="203.0.113.1"/></host></nmaprun>'''
        progress=AsyncMock()
        with patch.object(nmap_scanner.shutil,'which',return_value='nmap'), patch.object(nmap_scanner,'run_process',AsyncMock(return_value=xml)) as execute:
            assert await nmap_scanner.discover_hosts(['192.0.2.1','192.0.2.2'],[80,443],progress)==['192.0.2.1']
            args=execute.call_args.args
            assert '-sn' in args and '-Pn' not in args
            assert '--max-parallelism' in args and '--max-rate' in args
            assert progress.await_args.args==('discovery',2,2)
    asyncio.run(run())


def test_live_hosts_only_popular_first_full_coverage_monotonic_progress():
    async def run():
        calls, reports=[],[]
        async def probe(hosts,ports,progress_callback,activity=None):
            calls.append((hosts,ports))
            for phase,percent in [('ports',50),('identify',0),('identify',90),('ports',0)]:
                await progress_callback(phase,percent)
            return []
        async def report(*args):reports.append(args)
        with patch.object(nmap_scanner,'discover_hosts',AsyncMock(return_value=['192.0.2.1'])), patch.object(nmap_scanner,'probe',probe), patch.object(scanner,'resolve_manual_scan_ports',return_value=list(range(1,65536))):
            await nmap_scanner.scan('192.0.2.0/29',full_scan=True,host_scan_ports=None,host_only_entries=False,progress_callback=report,service_callback=None,manual_scan=True)
        assert all(hosts==['192.0.2.1'] for hosts,ports in calls)
        assert 80 in calls[0][1] and 443 in calls[0][1]
        ports=[port for hosts,ports in calls for port in ports]
        assert sorted(ports)==list(range(1,65536))
        values=[current for phase,current,total in reports]
        assert values==sorted(values)
        assert reports[-1]==('remaining',10000,10000)
        assert any(phase=='popular' and current==2000 for phase,current,total in reports)
    asyncio.run(run())


def test_empty_discovery_does_not_scan_dead_addresses():
    async def run():
        with patch.object(nmap_scanner,'discover_hosts',AsyncMock(return_value=[])), patch.object(nmap_scanner,'probe',AsyncMock()) as probe:
            result=await nmap_scanner.scan('192.0.2.0/29',full_scan=True,host_scan_ports=None,host_only_entries=True,progress_callback=None,service_callback=None,manual_scan=True)
        assert result==[]
        probe.assert_not_awaited()
    asyncio.run(run())

def test_runtime_batch_change_does_not_skip_hosts():
    async def run():
        hosts = [f'192.0.2.{i}' for i in range(1, 7)]
        seen = []
        reports = []
        async def probe(batch, ports, progress_callback, activity=None):
            seen.extend(batch)
            nmap_scanner.settings.nmap_batch_size = 1
            await progress_callback('ports', 0)
            return []
        async def report(*event):
            reports.append(event)
        with patch.object(nmap_scanner.settings, 'nmap_batch_size', 3), patch.object(nmap_scanner, 'discover_hosts', AsyncMock(return_value=hosts)), patch.object(nmap_scanner, 'probe', probe):
            await nmap_scanner.scan('192.0.2.0/29', full_scan=False, host_scan_ports=None, host_only_entries=False, progress_callback=report, service_callback=None, manual_scan=True, ports=[65432])
        assert seen == hosts
        assert reports[0] == ('remaining', 500, 10000)
        assert reports[-1] == ('remaining', 10000, 10000)
    asyncio.run(run())


def test_identification_pressure_reaches_scan_progress():
    async def run():
        reports = []
        async def capacity(progress):
            await progress("pressure", 0)
            await progress("resumed", 0)
        async def report(*event):
            reports.append(event)
        service = scanner._tcp_fallback_service("192.0.2.1", 80, protocol="tcp")
        with patch.object(nmap_scanner, "probe", AsyncMock(return_value=[("192.0.2.1", 80, {})])), patch.object(nmap_scanner, "wait_for_capacity", capacity), patch.object(scanner, "_identify_service", AsyncMock(return_value=service)):
            await nmap_scanner.scan("192.0.2.1/32", full_scan=False, host_scan_ports=None,
                host_only_entries=False, progress_callback=report, service_callback=None,
                manual_scan=True, ports=[80])
        phases = [event[0] for event in reports]
        index = phases.index("pressure")
        assert phases[index + 1] == "identify"
        assert reports[index][1] == reports[index + 1][1]
        assert reports[-1][1:] == (10000, 10000)
    asyncio.run(run())
