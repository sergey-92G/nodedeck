"""Native device availability and power action state machine."""
import asyncio
import ipaddress
import logging
from weakref import WeakValueDictionary
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import get_current_user
from app.database import async_session, get_db
from app.device_schemas import DeviceSpec, DeviceOut, DeviceActionOut
from app.models import Device, DeviceAction
from app.wol import send_magic_packet
from app.power import PowerProfile, PowerConfig, decode, encode, public_config, send_shutdown

mutation_locks = WeakValueDictionary()


class DeviceRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()
        async def handle(request):
            try:
                device_id = request.path_params.get("device_id")
                if device_id is not None and request.method in {"POST", "PUT", "DELETE"}:
                    lock = mutation_locks.setdefault(str(device_id), asyncio.Lock())
                    async with lock:
                        return await handler(request)
                return await handler(request)
            except RequestValidationError:
                # Validation input may contain plaintext credentials.
                return JSONResponse(status_code=422, content={"detail": "Некорректные параметры устройства или выключения"})
        return handle


router = APIRouter(prefix="/api/devices", dependencies=[Depends(get_current_user)], route_class=DeviceRoute)
tasks: dict[int, asyncio.Task] = {}
logger = logging.getLogger(__name__)


async def refresh_device_statuses():
    """Probe independently of discovery; never replace an active action's state."""
    async with async_session() as db:
        devices = (await db.execute(select(Device).where(
            Device.status.not_in(["checking", "waking", "shutting_down"])
        ))).scalars().all()
    semaphore = asyncio.Semaphore(4)

    async def probe(device):
        async with semaphore:
            try:
                online = await asyncio.wait_for(reachable(device), timeout=10)
                status = "online" if online else "unreachable"
            except asyncio.TimeoutError:
                status = "unreachable"
            except Exception:
                status = "unknown"
                logger.warning("Device availability check failed for device %s", device.id)
            async with async_session() as db:
                # Configuration edits and actions invalidate this probe's snapshot.
                await db.execute(update(Device).where(
                    Device.id == device.id,
                    Device.status == device.status,
                    Device.host == device.host,
                    Device.check_ports == device.check_ports,
                    Device.last_action_at == device.last_action_at,
                    Device.last_checked == device.last_checked,
                ).values(status=status, last_checked=datetime.now(timezone.utc)))
                await db.commit()

    await asyncio.gather(*(probe(device) for device in devices))


async def monitor_devices():
    while True:
        try:
            await refresh_device_statuses()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Device monitor failed")
        await asyncio.sleep(30)


def broadcast_address(host: str, mask: str) -> str:
    return str(ipaddress.IPv4Network(f"{host}/{mask}", strict=False).broadcast_address)


async def reachable(device) -> bool:
    # Configured TCP endpoints are checked without sending application commands.
    if device.check_ports:
        from app.health import _check_tcp_port
        return any(await asyncio.gather(*(_check_tcp_port(device.host, p) for p in device.check_ports)))
    from app.scanner import _ping_host
    return await _ping_host(device.host)


async def find_device(db, device_id):
    device = await db.get(Device, device_id)
    if device is None:
        raise HTTPException(404, "Устройство не найдено")
    return device


@router.get("", response_model=list[DeviceOut])
async def list_devices(db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(Device).order_by(Device.name))).scalars().all()


@router.get("/actions", response_model=list[DeviceActionOut])
async def list_actions(db: AsyncSession = Depends(get_db)):
    return (await db.execute(select(DeviceAction).order_by(DeviceAction.id.desc()).limit(100))).scalars().all()


@router.post("", response_model=DeviceOut)
async def create_device(data: DeviceSpec, db: AsyncSession = Depends(get_db)):
    device = Device(**data.model_dump())
    db.add(device)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Устройство с таким IP или MAC уже существует")
    await db.refresh(device)
    return device


@router.put("/{device_id}", response_model=DeviceOut)
async def edit_device(device_id: int, data: DeviceSpec, db: AsyncSession = Depends(get_db)):
    device = await find_device(db, device_id)
    if device.status in {"checking", "waking", "shutting_down"}:
        raise HTTPException(409, "Дождитесь завершения текущего действия")
    if data.host != device.host:
        profile = await db.get(PowerProfile, device_id)
        if profile:
            await db.delete(profile)
    for key, value in data.model_dump().items():
        setattr(device, key, value)
    device.status, device.last_checked = "unknown", None
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Устройство с таким IP или MAC уже существует")
    await db.refresh(device)
    return device


@router.delete("/{device_id}")
async def delete_device(device_id: int, db: AsyncSession = Depends(get_db)):
    device = await find_device(db, device_id)
    if device.status in {"checking", "waking", "shutting_down"}:
        raise HTTPException(409, "Дождитесь завершения текущего действия")
    profile = await db.get(PowerProfile, device_id)
    if profile:
        await db.delete(profile)
    await db.delete(device)
    await db.commit()
    return {"ok": True}


async def finish(action_id: int, status: str, message: str, device_status: str):
    async with async_session() as db:
        action = await db.get(DeviceAction, action_id)
        if action is None:
            return
        action.status, action.message, action.finished_at = status, message, datetime.now(timezone.utc)
        device = await db.get(Device, action.device_id)
        if device:
            device.status, device.action_message = device_status, message
            device.last_checked = action.finished_at
        await db.commit()


async def perform(action_id: int, device_id: int, action: str):
    try:
        async with async_session() as db:
            device = await db.get(Device, device_id)
        if not device:
            await finish(action_id, "failed", "Устройство удалено", "unknown")
            return
        if action == "shutdown":
            await perform_shutdown(action_id, device)
            return
        if await reachable(device):
            await finish(action_id, "completed", "Устройство отвечает; WOL не отправлялся", "online")
            return
        if action == "check":
            await finish(action_id, "completed", "Ответа нет. Питание устройства неизвестно", "unreachable")
            return
        # Adaptation of UpSnap: calculate directed broadcast, send, then await reachability.
        await asyncio.to_thread(send_magic_packet, device.mac_address, broadcast_ip=broadcast_address(device.host, device.netmask), port=device.wol_port)
        async with async_session() as db:
            record = await db.get(DeviceAction, action_id)
            record.message = "WOL отправлен; ожидаем ответ устройства"
            await db.execute(update(Device).where(Device.id == device_id).values(action_message=record.message))
            await db.commit()
        deadline = asyncio.get_running_loop().time() + device.wake_timeout
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(min(2, max(0, deadline - asyncio.get_running_loop().time())))
            if await reachable(device):
                await finish(action_id, "completed", "Устройство отвечает после WOL", "online")
                return
        await finish(action_id, "timeout", "WOL отправлен, но доступность не подтверждена за отведённое время", "unreachable")
    except asyncio.CancelledError:
        await finish(action_id, "interrupted", "Ожидание прервано перезапуском NodeDeck", "unknown")
        raise
    except Exception:
        await finish(action_id, "failed", "Ошибка отправки или проверки. Проверьте сетевые параметры", "unknown")


@router.get("/{device_id}/power")
async def get_power(device_id: int, db: AsyncSession = Depends(get_db)):
    await find_device(db, device_id)
    return public_config(decode(await db.get(PowerProfile, device_id)))


@router.put("/{device_id}/power")
async def save_power(device_id: int, data: PowerConfig, db: AsyncSession = Depends(get_db)):
    device = await find_device(db, device_id)
    if device.status in {"checking", "waking", "shutting_down"}:
        raise HTTPException(409, "Дождитесь завершения действия")
    profile = await db.get(PowerProfile, device_id)
    old = decode(profile)
    same_identity = (old.method, old.username, old.domain) == (data.method, data.username, data.domain)
    if same_identity and not data.clear_credentials and not (data.password or data.private_key):
        data.password = data.password or old.password
        data.private_key = data.private_key or old.private_key
    if data.method != "disabled":
        try:
            data.require_ready()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    if profile is None:
        profile = PowerProfile(device_id=device_id)
        db.add(profile)
    profile.configuration = encode(data)
    await db.commit()
    return public_config(data)


async def perform_shutdown(action_id, device):
    async with async_session() as db:
        config = decode(await db.get(PowerProfile, device.id))
    config.require_ready()
    if not await reachable(device):
        await finish(action_id, "completed", "Устройство недоступно; команда выключения не отправлялась", "unreachable")
        return
    await send_shutdown(device.host, config)
    deadline = asyncio.get_running_loop().time() + config.shutdown_timeout
    misses = 0
    while asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(2)
        misses = 0 if await reachable(device) else misses + 1
        if misses >= 3:
            await finish(action_id, "completed", "Команда принята; устройство перестало отвечать (3 проверки). Физическое питание не измеряется", "unreachable")
            return
    await finish(action_id, "timeout", "Команда принята, но выключение не подтверждено за отведённое время", "unknown" if misses else "online")


@router.post("/{device_id}/{action}", response_model=DeviceActionOut, status_code=202)
async def start_action(device_id: int, action: str, db: AsyncSession = Depends(get_db)):
    if action not in {"wake", "check", "shutdown"}:
        raise HTTPException(404, "Неизвестное действие")
    device = await find_device(db, device_id)
    if action == "shutdown":
        try:
            decode(await db.get(PowerProfile, device_id)).require_ready()
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
    now = datetime.now(timezone.utc)
    # Conditional DB reservation prevents duplicate clicks, including concurrent requests.
    query = update(Device).where(Device.id == device_id, Device.status.not_in(["checking", "waking", "shutting_down"]))
    if action in {"wake", "shutdown"}:
        query = query.where((Device.last_action_at.is_(None)) | (Device.last_action_at < now - timedelta(seconds=30)))
    reserved = await db.execute(query.values(status={"wake": "waking", "shutdown": "shutting_down", "check": "checking"}[action], last_action_at=now, action_message="Проверяем доступность").execution_options(synchronize_session=False))
    if not reserved.rowcount:
        raise HTTPException(409, "Действие уже выполняется или действует пауза 30 секунд")
    record = DeviceAction(device_id=device_id, device_name=device.name, action=action, message="Проверяем доступность")
    db.add(record)
    await db.commit()
    await db.refresh(record)
    task = asyncio.create_task(perform(record.id, device_id, action))
    tasks[record.id] = task
    task.add_done_callback(lambda _: tasks.pop(record.id, None))
    return record


async def recover_actions():
    async with async_session() as db:
        await db.execute(update(DeviceAction).where(DeviceAction.status == "pending").values(status="interrupted", message="NodeDeck перезапущен; команда не повторяется", finished_at=datetime.now(timezone.utc)))
        await db.execute(update(Device).where(Device.status.in_(["checking", "waking", "shutting_down"])).values(status="unknown", action_message="Проверка прервана перезапуском"))
        await db.commit()


async def stop_actions():
    pending = list(tasks.values())
    for task in pending:
        task.cancel()
    await asyncio.gather(*pending, return_exceptions=True)
