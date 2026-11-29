import asyncio
from unittest.mock import patch
import httpx
import pytest
from app import health

@pytest.mark.parametrize('status,compressed,stall', [(200,False,False),(401,False,False),(503,False,False),(500,True,False),(503,False,True)])
def test_health_body_is_bounded_and_closed(status,compressed,stall):
    class Body(httpx.AsyncByteStream):
        consumed=0
        closed=False
        async def __aiter__(self):
            if stall:
                raise httpx.ReadTimeout('body stalled')
            for _ in range(2048):
                self.consumed+=8192
                yield b'x'*8192
        async def aclose(self):
            self.closed=True
    async def run():
        body=Body()
        transport=httpx.MockTransport(lambda req:httpx.Response(status,stream=body,headers={'Content-Encoding':'gzip' if compressed else 'identity'}))
        real=httpx.AsyncClient
        with patch.object(health.httpx,'AsyncClient',side_effect=lambda **kw:real(**kw,transport=transport)):
            online,detail=await health._check_http_url('http://192.0.2.1')
        assert online
        assert detail==(f'HTTP {status}' if status>=400 and status not in (401,403) else None)
        assert body.closed
        assert body.consumed <= (8192 if status==503 and not stall else 0)
    asyncio.run(run())
