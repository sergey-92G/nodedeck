"""Use the same host configuration as run.py; never print response or secrets."""
import os
import urllib.request
from dotenv import load_dotenv

load_dotenv('/config/netdash.env', override=False)
host = os.environ.get('NETDASH_HEALTH_HOST') or os.environ.get('NETDASH_LISTEN_HOST', '127.0.0.1')
if host == '0.0.0.0':
    host = '127.0.0.1'
if host == '::':
    host = '::1'
if ':' in host and not host.startswith('['):
    host = '[' + host + ']'
port = int(os.environ.get('NETDASH_LISTEN_PORT', '18787'))
with urllib.request.urlopen(f'http://{host}:{port}/api/health', timeout=8) as response:
    if response.status != 200:
        raise SystemExit(1)
