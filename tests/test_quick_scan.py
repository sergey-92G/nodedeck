import asyncio
from unittest.mock import AsyncMock, patch
import pytest
import httpx
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from app import main, scanner
from app.database import Base, get_db
from app.models import User, ScanJob
from app.schemas import ScanRequest


def test_explicit_range_preserves_all_boundaries():
    request = ScanRequest(cidr='192.0.2.10-192.0.2.30,192.0.2.40')
    hosts = [h for c in scanner.parse_scan_cidrs(request.cidr) for h in scanner.parse_cidr(c)]
    assert set(hosts) == {f'192.0.2.{i}' for i in range(10,31)} | {'192.0.2.40'}
    assert len(hosts) == 22
    assert scanner.parse_scan_cidrs('192.0.2.0/28') == ['192.0.2.0/28']


@pytest.mark.parametrize('value', ['192.0.2.30-192.0.2.10','192.0.2.1-::1','bad','192.0.2.1-192.0.2.2-192.0.2.3'])
def test_invalid_targets_rejected(value):
    with pytest.raises(ValueError):
        ScanRequest(cidr=value)


def test_quick_scan_forwards_saved_catalog_without_changing_defaults(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "quick.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async def session():
            async with factory() as db:
                yield db
        main.app.dependency_overrides[get_db] = session
        main.app.dependency_overrides[main.get_current_user] = lambda: User(username='test',password_hash='unused')
        try:
            with patch.object(main,'_run_scan',new_callable=AsyncMock) as run_scan, patch.object(main,'icmp_ping_available',new_callable=AsyncMock,return_value=True), patch.object(main,'is_likely_docker_bridge',return_value=False), patch.object(scanner,'is_likely_docker_bridge',return_value=False), patch.object(main.settings,'scan_disabled',False), patch.object(main.settings,'manual_scan_allow_full_cidr',True), patch.object(main.settings,'scan_port_catalog',{'custom_test':{'name':'Test','ports':[22,8443]}}):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
                    response = await client.post('/api/scan',json={'cidr':'192.0.2.10-192.0.2.14','port_profile':'custom_test'})
                    assert response.status_code == 200,response.text
                    await asyncio.gather(*main.scan_tasks.values())
                    assert run_scan.await_args.args[-1] == [22,8443]
                    assert set(h for c in run_scan.await_args.args[1] for h in scanner.parse_cidr(c)) == {f'192.0.2.{i}' for i in range(10,15)}
                    assert main.settings.scan_port_profile != 'custom_test'
                    job_id = response.json()['id']
                    async with factory() as db:
                        job = await db.get(ScanJob, job_id)
                        job.status = 'completed'
                        await db.commit()
                    main.settings.scan_port_catalog['custom_test']['ports'] = [443]
                    response = await client.post(f'/api/scans/{job_id}/repeat')
                    assert response.status_code == 200, response.text
                    await asyncio.gather(*main.scan_tasks.values())
                    assert run_scan.await_args.args[-1] == [22,8443]
                    assert set(h for c in run_scan.await_args.args[1] for h in scanner.parse_cidr(c)) == {f'192.0.2.{i}' for i in range(10,15)}
                    response = await client.post('/api/scans/999999/repeat')
                    assert response.status_code == 404
                    async with factory() as db:
                        old = ScanJob(cidr='192.0.2.1/32', status='completed')
                        db.add(old)
                        await db.commit()
                        old_id = old.id
                    response = await client.post(f'/api/scans/{old_id}/repeat')
                    assert response.status_code == 409

                    response = await client.post('/api/scan',json={'cidr':'192.0.2.1','port_profile':'missing'})
                    assert response.status_code == 422
        finally:
            main.scan_tasks.clear()
            main.app.dependency_overrides.clear()
            await engine.dispose()
    asyncio.run(run())
