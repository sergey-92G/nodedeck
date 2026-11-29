"""Локальный канал к менеджеру поставки на хосте."""
import contextlib
import asyncio
import json

from pathlib import Path

SOCKET_PATH = Path('/run/nodedeck-control/control.sock')
SOCKET = str(SOCKET_PATH)

async def manager_request(action: str, **payload) -> dict:
    writer = None
    try:
        async with asyncio.timeout(18):
            reader, writer = await asyncio.open_unix_connection(SOCKET)
            writer.write((json.dumps(dict(action=action, **payload)) + '\n').encode())
            await writer.drain()
            response = json.loads(await reader.readline())
            if response.get('error'):
                raise RuntimeError(response['error'])
            return response
    except (OSError, TimeoutError, ValueError) as error:
        raise RuntimeError('Сервис обновлений недоступен. Повторите проверку позже.') from error
    finally:
        if writer:
            writer.close()
            with contextlib.suppress(OSError):
                await writer.wait_closed()


async def manager_download(name):
    """Open an authenticated export; never accept a filesystem path from HTTP."""
    writer = None
    try:
        async with asyncio.timeout(120):
            reader, writer = await asyncio.open_unix_connection(SOCKET)
            writer.write((json.dumps({'action': 'download', 'name': name}) + '\n').encode())
            await writer.drain()
            header = json.loads(await reader.readline())
            if header.get('error') or type(header.get('size')) is not int or header['size'] <= 0:
                raise RuntimeError('Архив недоступен или повреждён')
        async def chunks():
            try:
                remaining = header['size']
                while remaining:
                    async with asyncio.timeout(30):
                        block = await reader.read(min(65536, remaining))
                    if not block:
                        raise RuntimeError('Скачивание архива прервано')
                    remaining -= len(block)
                    yield block
            finally:
                writer.close()
                with contextlib.suppress(OSError):
                    await writer.wait_closed()
        return header['size'], chunks()
    except (OSError, TimeoutError, ValueError, RuntimeError):
        if writer:
            writer.close()
        raise RuntimeError('Не удалось открыть проверенный архив') from None
