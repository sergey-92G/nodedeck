import asyncio
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import devices
from app.database import Base
from app.models import Device, DeviceAction
from sqlalchemy import select


def test_monitor_updates_availability_without_power_commands(tmp_path):
    async def run():
        engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path / "monitor.db"}')
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as db:
            device = Device(name='server', host='192.0.2.20', mac_address='00:11:22:33:44:55')
            db.add(device)
            await db.commit()
        with patch.object(devices, 'async_session', factory), patch.object(devices, 'send_magic_packet') as send:
            for reachable, expected in [(True, 'online'), (False, 'unreachable')]:
                with patch.object(devices, 'reachable', AsyncMock(return_value=reachable)):
                    await devices.refresh_device_statuses()
                async with factory() as db:
                    current = await db.get(Device, device.id)
                    assert current.status == expected
                    assert current.last_checked is not None
            # An action beginning during a probe must retain ownership of status.
            async def concurrent_action(_):
                async with factory() as db:
                    current = await db.get(Device, device.id)
                    current.status = 'waking'
                    await db.commit()
                return False
            with patch.object(devices, 'reachable', concurrent_action):
                await devices.refresh_device_statuses()
            with patch.object(devices, 'reachable', AsyncMock()) as probe:
                await devices.refresh_device_statuses()
                probe.assert_not_called()
            async with factory() as db:
                assert (await db.get(Device, device.id)).status == 'waking'
                assert not (await db.execute(select(DeviceAction))).scalars().all()
            send.assert_not_called()
        await engine.dispose()
    asyncio.run(run())
