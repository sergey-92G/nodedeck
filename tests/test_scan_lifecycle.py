import asyncio
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import main, nmap_scanner, scanner
from app.database import Base, get_db
from app.models import ScanJob, User


def test_scan_auth_and_cancellation_wait_for_cleanup(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "scan.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async def session():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = session
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://localhost') as client:
                for method, path in [('POST','/api/scan'),('POST','/api/scan/1/cancel'),('GET','/api/scans')]:
                    response = await client.request(method, path, json={} if method=='POST' else None)
                    assert response.status_code == 401
                main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test', password_hash='unused')
                async with factory() as db:
                    job = ScanJob(cidr='192.0.2.1/32', status='running')
                    db.add(job)
                    await db.commit()
                started, cleaned = asyncio.Event(), asyncio.Event()
                async def work():
                    started.set()
                    try:
                        await asyncio.Event().wait()
                    finally:
                        await asyncio.sleep(.03)
                        cleaned.set()
                task = asyncio.create_task(work())
                main.scan_tasks[job.id] = task
                await started.wait()
                responses = await asyncio.gather(*[client.post(f'/api/scan/{job.id}/cancel') for _ in range(2)])
                assert cleaned.is_set() and task.done()
                assert all(r.status_code == 200 and r.json()['status']=='cancelled' for r in responses)
                with patch.object(main, 'async_session', factory):
                    await main._update_scan_progress(job.id, 'ports', 55, 100, 7)
                async with factory() as db:
                    saved = await db.get(ScanJob, job.id)
                    assert saved.found_count == 0
        finally:
            main.scan_tasks.clear()
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())


def test_nmap_emits_progress_before_process_exit():
    async def run():
        progress = AsyncMock()
        async def execute(*args, **kwargs):
            consume = kwargs['on_output']
            await consume(b'<nmaprun><taskprogress task="Connect Scan" percent="42.5"/>')
            assert progress.await_args.args == ('ports', 42.5)
            await consume(b'<taskprogress task="Service scan" percent="10"/></nmaprun>')
            return b'<nmaprun/>'
        with patch.object(nmap_scanner.shutil,'which',return_value='nmap'), patch.object(nmap_scanner,'run_process',execute):
            await nmap_scanner.probe(['192.0.2.1'],[80],progress)
        assert progress.await_args.args == ('identify',10)
    asyncio.run(run())


def test_first_services_persist_before_remaining_ports_and_survive_cancel():
    async def run():
        saved, progress = [], []
        async def probe(hosts, ports, **kwargs):
            if 80 in ports:
                return [(hosts[0],80,{})]
            assert saved and progress
            raise asyncio.CancelledError()
        async def save(item):
            saved.append(item)
        async def report(*args):
            progress.append(args)
        with patch.object(nmap_scanner,'probe',probe), patch.object(scanner,'resolve_manual_scan_ports',return_value=list(range(1,65536))), patch.object(scanner,'_identify_service',AsyncMock(return_value=scanner._tcp_fallback_service('192.0.2.1',80,protocol='tcp'))):
            try:
                await nmap_scanner.scan('192.0.2.1/32',full_scan=True,host_scan_ports=None,host_only_entries=False,progress_callback=report,service_callback=save,manual_scan=True)
            except asyncio.CancelledError:
                pass
            else:
                raise AssertionError('Cancellation lost')
        assert len(saved)==1
        assert any(0 < current < total for _,current,total in progress)
    asyncio.run(run())


def test_targeted_scan_preserves_other_hosts_and_uses_requested_ports(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "target.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with factory() as db:
            job = ScanJob(cidr='192.0.2.1/32', status='pending')
            db.add(job)
            await db.commit()
        try:
            with patch.object(main, 'is_likely_docker_bridge', return_value=False), patch.object(main, 'async_session', factory), patch.object(main, 'scan_networks', AsyncMock(return_value=[])) as scan, patch.object(main, '_finalize_scan', AsyncMock()) as finalize, patch.object(main, 'enrich_all_services', AsyncMock()) as enrich, patch.object(main, '_upsert_service', AsyncMock()) as upsert:
                await main._run_scan(job.id, ['192.0.2.1/32'], ports=[443,45678])
                assert scan.await_args.kwargs['ports']==[443,45678]
                assert scan.await_args.args[0]==['192.0.2.1/32']
                finalize.assert_not_awaited()
                enrich.assert_not_awaited()
                upsert.assert_not_awaited()
            async with factory() as db:
                assert (await db.get(ScanJob,job.id)).status=='completed'
        finally:
            await engine.dispose()
    asyncio.run(run())


def test_custom_port_validation_and_nmap_scope():
    import pytest
    from pydantic import ValidationError
    from app.schemas import ScanRequest
    assert ScanRequest(ports='80,443,8000-8002,80').ports==[80,443,8000,8001,8002]
    assert len(ScanRequest(ports='1-65535').ports)==65535
    for invalid in ['', '0', '65536', '90-80', '80;echo', [True], [-1], []]:
        with pytest.raises(ValidationError):
            ScanRequest(ports=invalid)
    async def run():
        with patch.object(nmap_scanner,'probe',AsyncMock(return_value=[])) as probe, patch.object(nmap_scanner,'discover_hosts',AsyncMock()) as discover:
            await scanner.scan_networks(['192.0.2.1/32'],ports=[443,45678],manual_scan=True,host_only_entries=False)
            assert set(port for call in probe.await_args_list for port in call.args[1])=={443,45678}
            assert all(call.args[0]==['192.0.2.1'] for call in probe.await_args_list)
            discover.assert_not_awaited()
    asyncio.run(run())
