"""Automatic recognition is endpoint-scoped, bounded and preserves known data."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app import incremental_discovery as inc
from app.config import settings
from app import nmap_scanner
from app.runtime_options import RuntimeOptions


@pytest.fixture
def context(monkeypatch):
    monkeypatch.setattr(inc, '_lock', asyncio.Lock())
    monkeypatch.setattr(inc, '_attempts', {})
    from collections import OrderedDict
    monkeypatch.setattr(inc, '_attempts', OrderedDict())
    monkeypatch.setattr(inc, 'baseline', AsyncMock(return_value={('192.0.2.1', 80): {'scanner': 'nmap'}}))
    monkeypatch.setattr(inc, 'resolve_manual_scan_ports', lambda **kw: [80, 443])
    monkeypatch.setattr(inc, 'open_endpoints', AsyncMock(return_value=[('192.0.2.1', 80)]))
    monkeypatch.setattr(nmap_scanner, 'scan', AsyncMock(return_value=[]))
    monkeypatch.setattr(settings, 'discovery_nmap_mode', 'new_endpoints')
    return AsyncMock()


def run(callback):
    return asyncio.run(inc.scan(['192.0.2.1'], SimpleNamespace(tcp_parallel=4), callback))


def test_known_endpoint_never_recognized_or_overwritten(context):
    assert len(run(context)) == 1
    nmap_scanner.scan.assert_not_awaited()
    context.assert_not_awaited()


def test_new_port_is_targeted_and_failure_keeps_card(context):
    inc.open_endpoints.return_value.append(('192.0.2.1', 443))
    assert len(run(context)) == 2
    assert nmap_scanner.scan.call_args.kwargs['hosts'] == ['192.0.2.1']
    assert nmap_scanner.scan.call_args.kwargs['ports'] == [443]
    assert context.call_args.args[0].detection['recognition_pending']
    run(context)
    assert nmap_scanner.scan.await_count == 1


def test_manual_mode_discovers_without_nmap(context, monkeypatch):
    monkeypatch.setattr(settings, 'discovery_nmap_mode', 'manual_only')
    inc.open_endpoints.return_value = [('192.0.2.1', 443)]
    run(context)
    context.assert_awaited_once()
    nmap_scanner.scan.assert_not_awaited()


def test_pending_card_recognized_after_reenable_without_fallback_overwrite(context):
    inc.baseline.return_value = {('192.0.2.1', 80): {'recognition_pending': True}}
    nmap_scanner.scan.return_value = [SimpleNamespace(host='192.0.2.1', port=80)]
    run(context)
    nmap_scanner.scan.assert_awaited_once()
    context.assert_not_awaited()
    assert not inc._attempts


def test_closed_known_port_is_not_removed_or_rescanned(context):
    inc.open_endpoints.return_value = []
    assert run(context) == []
    nmap_scanner.scan.assert_not_awaited()
    context.assert_not_awaited()


def test_recognition_exception_preserves_basic_discovery(context):
    inc.baseline.return_value = {}
    nmap_scanner.scan.side_effect = RuntimeError('probe failed')
    assert len(run(context)) == 1
    context.assert_awaited_once()


def test_cancel_propagates(context):
    inc.baseline.return_value = {}
    nmap_scanner.scan.side_effect = asyncio.CancelledError()
    with pytest.raises(asyncio.CancelledError):
        run(context)
    context.assert_not_awaited()


def test_known_nonprofile_port_still_checked(context):
    inc.baseline.return_value = {('192.0.2.1', 12345): {}}
    run(context)
    assert 12345 in inc.open_endpoints.call_args.args[1]


@pytest.mark.parametrize('values', [dict(discovery_tcp_rate=0), dict(discovery_tcp_rate=501),
                                 dict(discovery_nmap_retry_sec=1), dict(discovery_nmap_mode='always')])
def test_invalid_settings_rejected(values):
    with pytest.raises(ValueError):
        RuntimeOptions(**values)


def test_workers_are_bounded_and_cancelled(monkeypatch):
    async def scenario():
        active = 0
        maximum = 0
        async def check(host, port):
            nonlocal active, maximum
            active += 1
            maximum = max(maximum, active)
            try:
                await asyncio.sleep(100)
            finally:
                active -= 1
        monkeypatch.setattr(inc, '_check_port_raw', check)
        monkeypatch.setattr(inc, 'wait_for_capacity', AsyncMock())
        monkeypatch.setattr(settings, 'discovery_tcp_rate', 500)
        task = asyncio.create_task(inc.open_endpoints(['192.0.2.1'], range(65535), 2))
        await asyncio.sleep(.03)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert maximum == 2
        assert active == 0
    asyncio.run(scenario())
