"""Settings API integration, isolated SQLite and mocked schedulers; no LAN access."""
import asyncio
from unittest.mock import AsyncMock, patch
import httpx
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import select
from app import main
from app.database import Base,get_db
from app.models import AppSettings,User
from app.runtime_options import effective_options,apply_options

def test_settings_roundtrip_and_validation(tmp_path):
 async def run():
  original=effective_options()
  engine=create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "settings.db"}')
  factory=async_sessionmaker(engine,expire_on_commit=False)
  async with engine.begin() as conn: await conn.run_sync(Base.metadata.create_all)
  async def db():
   async with factory() as session: yield session
  main.app.dependency_overrides[get_db]=db
  main.app.dependency_overrides[main.get_current_user]=lambda:User(username='test',password_hash='unused')
  try:
   with patch.object(main,'_apply_discovery_schedulers',new_callable=AsyncMock) as scheduler,patch.object(main,'_scan_in_progress',return_value=False),patch.object(main,'policy_env_locked',return_value=False):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app),base_url='http://test') as client:
     r=await client.get('/api/settings');assert r.status_code==200,r.text
     async with factory() as session:
      stored=(await session.execute(select(AppSettings))).scalar_one()
      stored.runtime_options={'removed_setting_from_another_version':123}
      await session.commit()
     r=await client.get('/api/settings');assert r.status_code==200,r.text
     assert 'removed_setting_from_another_version' not in r.json()['runtime_options']
     r=await client.patch('/api/settings',json={'title':'Test dashboard','runtime_options':{'scan_port_profile':'all_tcp','scan_concurrency':37,'discovery_schedule':'06:30'}})
     assert r.status_code==200,r.text
     assert r.json()['runtime_options']['scan_concurrency']==37
     assert main.settings.scan_concurrency==37
     assert scheduler.await_count==1
     # A partial update preserves other overrides and a fresh session restores runtime.
     r=await client.patch('/api/settings',json={'runtime_options':{'http_timeout':4.5}});assert r.status_code==200
     main.settings.scan_concurrency=80
     r=await client.get('/api/settings');assert r.json()['runtime_options']['scan_concurrency']==37
     async with factory() as session:
      stored=(await session.execute(select(AppSettings))).scalar_one()
      assert stored.runtime_options['scan_port_profile']=='all_tcp'
      assert stored.runtime_options['http_timeout']==4.5
     catalog={'custom_test':{'name':'Мой список','ports':'443,8000-8002,443'},'safe':{'name':'Минимум','ports':[22,443]}}
     r=await client.patch('/api/settings',json={'runtime_options':{'scan_port_profile':'custom_test','scan_port_catalog':catalog}})
     assert r.status_code==200,r.text
     assert r.json()['runtime_options']['scan_port_catalog']['custom_test']['ports']==[443,8000,8001,8002]
     from app.port_catalog import resolve_profile
     from app.scanner import resolve_manual_scan_ports
     assert resolve_manual_scan_ports()==[443,8000,8001,8002]
     snapshot=resolve_profile('custom_test');snapshot.append(999)
     assert 999 not in resolve_profile('custom_test')
     async with factory() as session:
      stored=(await session.execute(select(AppSettings))).scalar_one()
      apply_options(stored.runtime_options)
      assert resolve_manual_scan_ports()==[443,8000,8001,8002]
     assert (await client.get('/api/scan/port-catalog')).json()['profiles']['safe']['ports']==[22,443]
     assert (await client.patch('/api/settings',json={'runtime_options':{'scan_port_catalog':{}}})).status_code==422
     for ports in ['', '0', '65536','90-80','22,,80',[True],[]]:
      r=await client.patch('/api/settings',json={'runtime_options':{'scan_port_catalog':{'bad':{'name':'Bad','ports':ports}}}})
      assert r.status_code==422,(ports,r.text)
     for body in [{'runtime_options':{'scan_concurrency':0}},{'runtime_options':{'secret_key':'no'}},{'runtime_options':{'discovery_schedule':'25:00'}},{'runtime_options':None},{'host_scan_ports':'99999'},{'wol_port':0},{'health_check_interval':0},{'theme':'invalid'},{'discovery_policy':'invalid'}]:
      r=await client.patch('/api/settings',json=body);assert r.status_code==422,(body,r.text)
     with patch.object(main,'_scan_in_progress',return_value=True):
      assert (await client.patch('/api/settings',json={'runtime_options':{'scan_concurrency':12}})).status_code==409
      assert (await client.patch('/api/settings',json={'discovery_policy':'off'})).status_code==409
      assert (await client.patch('/api/settings',json={'title':'Appearance still editable'})).status_code==200
     schema=(await client.get('/api/settings/schema')).json()
     assert set(schema['runtime']['properties'])==set(effective_options())
     assert 'secret_key' not in schema['runtime']['properties']
     main.app.dependency_overrides.pop(main.get_current_user)
     assert (await client.get('/api/settings/schema')).status_code==401
  finally:
   main.app.dependency_overrides.clear();apply_options(original);await engine.dispose()
 asyncio.run(run())
