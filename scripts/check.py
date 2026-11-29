"""Shared local/CI checks. Test data is always disposable."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def main():
    out = ROOT / 'build/delivery'
    out.mkdir(parents=True, exist_ok=True)
    report = dict(status='failed', commit=os.environ.get('CI_COMMIT', 'local'),
                  run_id=os.environ.get('CI_RUN_ID', 'local'),
                  attempt=os.environ.get('CI_RUN_ATTEMPT', '1'), commands=[])
    with tempfile.TemporaryDirectory(prefix='netdash-check-') as directory:
        env = dict(os.environ, NETDASH_DATA_DIR=directory, NETDASH_SCAN_DISABLED='true',
                   NETDASH_STARTUP_ENRICH_ENABLED='false', NETDASH_NETWORK_WAN_LOOKUP='false')
        commands = [[sys.executable, '-m', 'ruff', 'check', 'app', 'scripts', 'tests'],
                    [sys.executable, '-m', 'pytest', 'tests', '--junitxml=' + str(out / 'pytest.xml')]]
        for command in commands:
            start = time.monotonic()
            try:
                code = subprocess.run(command, cwd=ROOT, env=env, timeout=1200).returncode
            except subprocess.TimeoutExpired:
                code = 124
            except OSError:
                code = 127
            report['commands'].append(dict(command=command[2:], exit_code=code,
                                           seconds=round(time.monotonic() - start, 2)))
            (out / 'checks.json').write_text(json.dumps(report, indent=2) + '\n')
        report['status'] = 'passed' if all(c['exit_code'] == 0 for c in report['commands']) else 'failed'
    (out / 'checks.json').write_text(json.dumps(report, indent=2) + '\n')
    return 0 if report['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
