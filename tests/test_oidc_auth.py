"""Native login plus optional OIDC, using a signed mock provider (no LAN)."""
import base64
import hashlib
import time
from urllib.parse import parse_qs, urlsplit

import httpx2 as httpx
import pytest
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import RSAKey
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import auth, main, oidc_auth as oidc
from app.config import settings
from app.database import Base, get_db
from app.models import User

PREFIX = oidc.PREFIX
ISSUER = 'https://portal.test/application/o/netdash/'
PASSWORD = 'local-test-password'


@pytest.fixture
def portal(tmp_path, monkeypatch, request):
    sdk_required = request.node.name not in {
        "test_default_disabled_and_local_api", "test_missing_sdk_keeps_local_login",
    }
    if sdk_required:
        pytest.importorskip("access_portal_sso_fastapi")
    monkeypatch.setattr(settings, 'public_origin', 'https://app.test')
    monkeypatch.setattr(settings, 'access_portal_origin', 'https://portal.test')
    monkeypatch.setattr(settings, 'access_portal_cookie_key', 'isolated-test-cookie-key')
    auth._LOGIN_FAILURES.clear()
    engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path}/oidc.db')
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def db():
        async with sessions() as session:
            yield session

    async def initialize():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(User(username='operator', password_hash=auth.hash_password(PASSWORD)))
            session.add(User(username='other', password_hash=auth.hash_password(PASSWORD)))
            await session.commit()

    app = FastAPI()
    app.add_middleware(oidc.PortalSessionMiddleware)
    app.include_router(oidc.router)
    for route in main.app.routes:
        if getattr(route, 'path', '') in ('/api/auth/login', '/api/auth/logout', '/api/auth/me'):
            app.add_api_route(route.path, route.endpoint, methods=route.methods, response_model=route.response_model, status_code=route.status_code)
    app.add_exception_handler(RequestValidationError, main.request_validation_handler)
    app.dependency_overrides[get_db] = db
    key = RSAKey.generate_key(2048, private=True, parameters={'kid': 'test'})
    provider = {'calls': 0, 'exchanges': 0, 'claims': {}, 'sessions': sessions}

    async def send(request):
        assert request.url.host == 'portal.test'
        provider['calls'] += 1
        stage = ('discovery' if request.url.path.endswith('/.well-known/openid-configuration')
                 else request.url.path.strip('/'))
        if provider.get('failure_stage') == stage:
            mode = provider['failure_mode']
            if mode == '503':
                return httpx.Response(503, text='private-provider-failure', request=request)
            error = httpx.ReadTimeout if mode == 'timeout' else httpx.ConnectError
            raise error('private-provider-failure', request=request)
        if provider.get('down'):
            raise httpx.ConnectError('unavailable', request=request)
        if request.url.path.endswith('/.well-known/openid-configuration'):
            payload = {'issuer': ISSUER, 'authorization_endpoint': 'https://portal.test/authorize',
                       'token_endpoint': 'https://portal.test/token', 'jwks_uri': 'https://portal.test/jwks',
                       'id_token_signing_alg_values_supported': ['RS256']}
        elif request.url.path == '/jwks':
            payload = {'keys': [key.as_dict(private=False)]}
        else:
            assert request.url.path == '/token'
            assert request.headers['authorization'] == 'Basic ' + base64.b64encode(b'netdash:private-client-secret').decode()
            fields = parse_qs(request.content.decode())
            assert fields['redirect_uri'] == ['https://app.test' + PREFIX + '/callback']
            challenge = base64.urlsafe_b64encode(hashlib.sha256(fields['code_verifier'][0].encode()).digest()).rstrip(b'=')
            assert challenge.decode() == provider['request']['code_challenge'][0]
            provider['exchanges'] += 1
            if provider.get('hook'):
                await provider['hook']()
            claims = {'iss': ISSUER, 'aud': 'netdash', 'sub': 'portal-user', 'iat': int(time.time()),
                      'exp': int(time.time()) + 60, 'nonce': provider['request']['nonce'][0]}
            claims.update(provider['claims'])
            payload = {'access_token': 'private-provider-token', 'token_type': 'Bearer',
                       'id_token': jwt.encode({'alg': 'RS256', 'kid': 'test'}, claims, key)}
        return httpx.Response(200, json=payload, request=request)

    transport = httpx.MockTransport(send)
    monkeypatch.setattr(httpx.AsyncClient, '_transport_for_url', lambda self, url: transport)
    with TestClient(app, base_url='https://app.test', follow_redirects=False,
                    headers={'Origin': 'https://app.test'}) as client:
        client.portal.call(initialize)
        yield client, provider
        client.portal.call(engine.dispose)
    auth._LOGIN_FAILURES.clear()


def local(client, username='operator'):
    result = client.post('/api/auth/login', json={'username': username, 'password': PASSWORD})
    assert result.status_code == 200, result.text
    assert result.json()['access_token']
    assert client.get('/api/auth/me').json()['username'] == username
    return result.json()['access_token']


def configure(client, **changes):
    current = client.get(PREFIX + '/settings').json()
    body = {'enabled': True, 'issuer': ISSUER, 'client_id': 'netdash', 'client_secret': 'private-client-secret',
            'revision': current['revision'], 'password': PASSWORD}
    body.update(changes)
    return client.put(PREFIX + '/settings', json=body)


def start(client, provider, link=True):
    result = client.post(PREFIX + ('/link' if link else '/login'), json={'password': PASSWORD} if link else {})
    assert result.status_code == 200, result.text
    assert 'private-client-secret' not in result.text
    provider['request'] = parse_qs(urlsplit(result.json()['authorization_url']).query)
    cookie = result.headers['set-cookie'].lower()
    assert all(flag in cookie for flag in ('httponly', 'secure', 'samesite=lax', 'max-age=300', 'path=/api/auth/oidc'))
    return {'state': provider['request']['state'][0], 'code': 'private-authorization-code'}


def callback(client, params, expected='/?access_portal=linked'):
    result = client.get(PREFIX + '/callback', params=params)
    assert result.status_code == 303
    assert result.headers['location'] == expected
    assert result.headers['cache-control'] == 'no-store'
    assert 'private-' not in result.text
    return result


def setup(client):
    local(client)
    result = configure(client)
    assert result.status_code == 200, result.text


def test_default_disabled_and_local_api(portal):
    client, provider = portal
    assert client.get(PREFIX + '/status').json() == {'visible': False}
    assert client.get(PREFIX + '/settings').status_code == 401
    assert client.post(PREFIX + '/login', json={}).status_code == 409
    token = local(client)
    client.cookies.clear()
    assert client.get('/api/auth/me', headers={'Authorization': f'Bearer {token}'}).status_code == 200
    client.cookies.clear()
    assert client.get(PREFIX + '/settings', headers={'Authorization': f'Bearer {token}'}).status_code == 401
    assert provider['calls'] == 0


def test_missing_sdk_keeps_local_login(portal, monkeypatch):
    client, provider = portal
    monkeypatch.setattr(oidc, "OidcConfig", None)
    local(client)
    assert client.get(PREFIX + "/settings").json()["trusted_origins_configured"] is False
    assert configure(client).status_code == 400
    assert client.get(PREFIX + "/status").json() == {"visible": False}
    assert provider["calls"] == 0


def test_link_login_replay_logout(portal):
    client, provider = portal
    setup(client)
    params = start(client, provider)
    callback(client, params)
    assert client.get(PREFIX + '/settings').json()['bound']
    assert client.post('/api/auth/logout').status_code == 204
    assert client.get('/api/auth/me').status_code == 401
    params = start(client, provider, False)
    old_cookie = client.cookies.get(oidc.COOKIE)
    callback(client, params, '/')
    assert client.get('/api/auth/me').json()['username'] == 'operator'
    client.cookies.set(oidc.COOKIE, old_cookie, domain='app.test', path=PREFIX)
    callback(client, params, '/?access_portal=error')
    assert provider['exchanges'] == 2
    client.post('/api/auth/logout')
    assert client.get('/api/auth/me').status_code == 401


def test_unbound_and_unlinked_refused(portal):
    client, provider = portal
    setup(client)
    callback(client, start(client, provider))
    assert client.post(PREFIX + '/unlink', json={'password': PASSWORD}).status_code == 200
    assert not client.get(PREFIX + '/settings').json()['bound']
    client.post('/api/auth/logout')
    callback(client, start(client, provider, False), '/?access_portal=error')
    assert client.get('/api/auth/me').status_code == 401
    local(client)


@pytest.mark.parametrize('mode', ['disabled', 'down', 'enabled'])
def test_native_login_independent(portal, mode):
    client, provider = portal
    setup(client)
    if mode == 'disabled':
        assert configure(client, enabled=False).status_code == 200
    provider['down'] = mode == 'down'
    client.post('/api/auth/logout')
    if mode == 'down':
        assert client.post(PREFIX + '/login', json={}).status_code == 503
    local(client)


def test_config_confirmation_secret_and_origin(portal):
    client, provider = portal
    local(client)
    assert configure(client, password='wrong').status_code == 403
    assert configure(client, issuer='https://evil.test/').status_code == 400
    assert provider['calls'] == 0
    assert configure(client).status_code == 200
    result = client.get(PREFIX + '/settings')
    assert result.json()['has_secret']
    assert 'private-client-secret' not in result.text
    assert 'client_secret' not in result.json()
    async def ciphertext():
        async with provider['sessions']() as db:
            return (await db.get(oidc.PortalConfig, 1)).secret
    assert client.portal.call(ciphertext) != 'private-client-secret'
    assert client.post(PREFIX + '/link', json={'password': PASSWORD}, headers={'Origin': 'https://evil.test'}).status_code == 403
    assert client.post(PREFIX + '/link', data={'password': PASSWORD}).status_code in (403, 422)
    assert client.get(PREFIX + '/status').json() == {'visible': True}
    assert client.get(PREFIX + '/settings', headers={'Host': 'evil.test'}).json()['callback'] == 'https://app.test' + PREFIX + '/callback'


@pytest.mark.parametrize('mode', ['disable', 'revision', 'unlink', 'logout', 'other-user', 'expired'])
def test_cancel_before_callback(portal, mode):
    client, provider = portal
    setup(client)
    params = start(client, provider)
    if mode in ('disable', 'revision'):
        assert configure(client, enabled=mode != 'disable').status_code == 200
    elif mode == 'unlink':
        client.post(PREFIX + '/unlink', json={'password': PASSWORD})
    elif mode == 'logout':
        client.post('/api/auth/logout')
    elif mode == 'other-user':
        local(client, 'other')
    else:
        async def expire():
            async with provider['sessions']() as db:
                await db.execute(update(oidc.PortalFlow).values(expires=1))
                await db.commit()
        client.portal.call(expire)
    callback(client, params, '/?access_portal=error')
    assert provider['exchanges'] == 0


@pytest.mark.parametrize('mode', ['disable', 'unlink', 'delete-user', 'password'])
def test_changes_during_exchange(portal, mode):
    client, provider = portal
    setup(client)
    params = start(client, provider)
    async def mutate():
        async with provider['sessions']() as db:
            if mode == 'disable':
                await db.execute(update(oidc.PortalConfig).values(enabled=False, revision='new'))
            elif mode == 'unlink':
                await db.execute(delete(oidc.PortalFlow))
            elif mode == 'delete-user':
                await db.execute(delete(User).where(User.username == 'operator'))
            else:
                await db.execute(update(User).values(password_hash=auth.hash_password('changed')))
            await db.commit()
    provider['hook'] = mutate
    callback(client, params, '/?access_portal=error')


@pytest.mark.parametrize('claim,value', [('nonce', 'bad'), ('aud', 'bad'), ('iss', 'https://evil.test'), ('exp', 1)])
def test_invalid_signed_claims(portal, claim, value):
    client, provider = portal
    setup(client)
    params = start(client, provider)
    provider['claims'][claim] = value
    callback(client, params, '/?access_portal=error')


def test_identity_changes_require_explicit_reset(portal):
    client, provider = portal
    setup(client)
    callback(client, start(client, provider))
    assert configure(client, client_id='replacement').status_code == 409
    assert configure(client, client_id='replacement', reset_bindings=True).status_code == 200
    assert not client.get(PREFIX + '/settings').json()['bound']


def test_unique_binding(portal):
    client, provider = portal
    setup(client)
    callback(client, start(client, provider))
    local(client, 'other')
    callback(client, start(client, provider), '/?access_portal=error')
    assert not client.get(PREFIX + '/settings').json()['bound']


def test_callback_logs_redacted():
    import logging
    record = logging.LogRecord('uvicorn.access', 20, '', 0, '%s %s %s %s %s',
                               ('client', 'GET', PREFIX + '/callback?code=private', '1.1', 303), None)
    oidc.RedactCallback().filter(record)
    assert 'private' not in record.getMessage()

@pytest.mark.parametrize('mode', ['state', 'denied', 'cookie', 'down'])
def test_bad_callback_and_provider_failure(portal, mode):
    client, provider = portal
    setup(client)
    params = start(client, provider)
    if mode == 'state':
        params['state'] = 'wrong'
    elif mode == 'denied':
        params = {'state': params['state'], 'error': 'access_denied'}
    elif mode == 'cookie':
        client.cookies.clear()
    else:
        provider['down'] = True
    callback(client, params, '/?access_portal=error')
    local(client)


@pytest.mark.parametrize('mode', ['password', 'reused-id'])
def test_binding_does_not_survive_account_change(portal, mode):
    client, provider = portal
    setup(client)
    callback(client, start(client, provider))
    client.post('/api/auth/logout')
    async def mutate():
        async with provider['sessions']() as db:
            if mode == 'password':
                await db.execute(update(User).where(User.id == 1).values(password_hash=auth.hash_password('replacement')))
            else:
                await db.execute(delete(User).where(User.id == 1))
                db.add(User(id=1, username='replacement', password_hash=auth.hash_password(PASSWORD)))
            await db.commit()
    client.portal.call(mutate)
    callback(client, start(client, provider, False), '/?access_portal=error')
    assert client.get('/api/auth/me').status_code == 401


@pytest.mark.parametrize('stage', ['discovery', 'token', 'jwks'])
@pytest.mark.parametrize('mode', ['503', 'disconnect', 'timeout'])
def test_transport_failure_consumes_callback_and_preserves_binding(portal, stage, mode):
    client, provider = portal
    setup(client)
    callback(client, start(client, provider))
    saved = client.get(PREFIX + '/settings').json()
    client.post('/api/auth/logout')
    params = start(client, provider, False)
    old_cookie = client.cookies.get(oidc.COOKIE)
    provider.update(failure_stage=stage, failure_mode=mode)
    result = callback(client, params, '/?access_portal=error')
    assert 'private-' not in str(dict(result.headers))
    assert client.get('/api/auth/me').status_code == 401
    calls = provider['calls']
    client.cookies.set(oidc.COOKIE, old_cookie, domain='app.test', path=PREFIX)
    callback(client, params, '/?access_portal=error')
    assert provider['calls'] == calls
    local(client)
    assert client.get(PREFIX + '/settings').json() == saved
    client.post('/api/auth/logout')
    provider.pop('failure_stage')
    callback(client, start(client, provider, False), '/')
    assert client.get('/api/auth/me').json()['username'] == 'operator'


@pytest.mark.parametrize('mode', ['503', 'disconnect', 'timeout'])
def test_discovery_start_failure_keeps_local_login(portal, mode):
    client, provider = portal
    setup(client)
    client.post('/api/auth/logout')
    provider.update(failure_stage='discovery', failure_mode=mode)
    result = client.post(PREFIX + '/login', json={})
    assert result.status_code == 503
    assert 'private-' not in result.text
    assert not client.cookies.get(oidc.COOKIE)
    local(client)
    provider.pop('failure_stage')
    callback(client, start(client, provider))
