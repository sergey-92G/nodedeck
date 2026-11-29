"""Account operations use native authentication and the existing backup manager."""
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import auth, main
from app.database import Base, get_db
from app.models import User


@pytest.fixture
def account(tmp_path, monkeypatch):
    engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/account.db')
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def db():
        async with sessions() as session:
            yield session

    async def initialize():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(User(username='account-test', password_hash=auth.hash_password('old-password')))
            await session.commit()

    app = FastAPI()
    for route in main.app.routes:
        if getattr(route, 'path', '').startswith(('/api/auth/', '/api/updates/backups')):
            if 'oidc' not in route.path:
                app.add_api_route(route.path, route.endpoint, methods=route.methods, status_code=route.status_code)
    app.add_exception_handler(RequestValidationError, main.request_validation_handler)
    app.dependency_overrides[get_db] = db
    auth._LOGIN_FAILURES.clear()
    with TestClient(app, base_url='https://account.test') as client:
        client.portal.call(initialize)
        yield client
        client.portal.call(engine.dispose)
    auth._LOGIN_FAILURES.clear()


def login(client, password='old-password'):
    return client.post('/api/auth/login', json={'username': 'account-test', 'password': password})


def test_password_change_and_login(account):
    assert login(account).status_code == 200
    body = {'current_password': 'wrong', 'new_password': 'new-password'}
    assert account.patch('/api/auth/password', json=body).status_code == 401
    body['current_password'] = 'old-password'
    assert account.patch('/api/auth/password', json=body).status_code == 204
    account.cookies.clear()
    assert login(account).status_code == 401
    assert login(account, 'new-password').status_code == 200


@pytest.mark.parametrize('password', ['short', ' ' * 8, 'я' * 37, 'a' * 73])
def test_password_validation(account, password):
    assert login(account).status_code == 200
    response = account.patch('/api/auth/password', json={'current_password': 'old-password', 'new_password': password})
    assert response.status_code == 422
    assert login(account).status_code == 200


def test_account_requires_authentication(account):
    assert account.patch('/api/auth/password', json={'current_password': 'old-password', 'new_password': 'new-password'}).status_code == 401
    assert account.get('/api/updates/backups').status_code == 401
    assert account.post('/api/updates/backups', json={}).status_code == 401
    assert account.get('/api/updates/backups/test.tar.gz').status_code == 401


def test_backup_unavailable_does_not_break_password(account, monkeypatch):
    async def unavailable(*args, **kwargs):
        raise RuntimeError('Backup manager unavailable')

    monkeypatch.setattr(main, 'manager_request', unavailable)
    assert login(account).status_code == 200
    assert account.get('/api/updates/backups').status_code == 503
    assert account.patch('/api/auth/password', json={'current_password': 'old-password', 'new_password': 'new-password'}).status_code == 204
