"""Compatibility keys shared by checks and release builds."""
import hashlib
from pathlib import Path


def build_args(root):
    root = Path(root)
    result = []
    for name, files in {
        'NPM_LOCK_HASH': ['ui-prototype/package-lock.json'],
        'PIP_LOCK_HASH': ['requirements.txt', 'requirements-linux.lock'],
        'PIP_CHECK_LOCK_HASH': ['requirements-check.txt', 'requirements-check-linux.lock'],
    }.items():
        digest = hashlib.sha256(b'\0'.join((root / f).read_bytes() for f in files)).hexdigest()
        result.extend(['--build-arg', name + '=' + digest])
    return result
