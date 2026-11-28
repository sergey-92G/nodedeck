"""HTTP contract with the local manager; no Docker or network calls."""
import asyncio

import pytest
from fastapi import HTTPException
from app import main
from app.schemas import UpdateApplyIn

COMMIT = 'a' * 40


def test_check_delegates_to_manager(monkeypatch):
    async def request(action, **kwargs):
        assert action == 'check' and not kwargs
        return dict(current_commit='b' * 40, latest_commit=COMMIT,
                    update_available=True, update_apply_available=True, operation='idle')
    monkeypatch.setattr(main, 'manager_request', request)
    result = asyncio.run(main.check_updates(None))
    assert result['latest_commit'] == COMMIT
    assert result['current_version'] == main.VERSION
    assert result['update_apply_available'] is True


def test_check_unavailable_is_503(monkeypatch):
    async def request(*args, **kwargs):
        raise RuntimeError('Manager unavailable')
    monkeypatch.setattr(main, 'manager_request', request)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.check_updates(None))
    assert error.value.status_code == 503


def test_update_requires_backup_before_contacting_manager(monkeypatch):
    async def request(*args, **kwargs):
        pytest.fail('Manager must not be contacted without backup confirmation')
    monkeypatch.setattr(main, 'manager_request', request)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.apply_update(UpdateApplyIn(backup=False, commit=COMMIT), None))
    assert error.value.status_code == 400


def test_update_passes_exact_commit(monkeypatch):
    async def request(action, **kwargs):
        assert action == 'update' and kwargs == {'commit': COMMIT}
        return {'ok': True}
    monkeypatch.setattr(main, 'manager_request', request)
    result = asyncio.run(main.apply_update(UpdateApplyIn(backup=True, commit=COMMIT), None))
    assert result['ok'] is True


def test_update_rejected_is_409(monkeypatch):
    async def request(*args, **kwargs):
        raise RuntimeError('Channel changed')
    monkeypatch.setattr(main, 'manager_request', request)
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.apply_update(UpdateApplyIn(backup=True, commit=COMMIT), None))
    assert error.value.status_code == 409
