"""Run the same checks on Linux through the existing builder, with no host mounts."""
import os
from pathlib import Path
import subprocess
import uuid
from build_cache import build_args

ROOT = Path(__file__).resolve().parents[1]


def main():
    name = 'netdash-check-' + uuid.uuid4().hex
    image = name + ':local'
    out = ROOT / 'build/delivery'
    out.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(['docker', 'buildx', 'build', '--load', '--target', 'checks', '-t', image, *build_args(ROOT), '.'],
                       cwd=ROOT, check=True, timeout=1200)
        args = ['docker', 'create', '--name', name, '--network', 'none', '--memory', '1g', '--cpus', '1']
        for key in ('CI_COMMIT', 'CI_RUN_ID', 'CI_RUN_ATTEMPT'):
            args.extend(['-e', key + '=' + os.environ.get(key, 'local' if key != 'CI_RUN_ATTEMPT' else '1')])
        subprocess.run(args + [image], check=True, timeout=30)
        result = subprocess.run(['docker', 'start', '-a', name], timeout=1500)
        subprocess.run(['docker', 'cp', name + ':/app/build/delivery/.', str(out)], check=True, timeout=60)
        return result.returncode
    finally:
        subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=30)
        subprocess.run(['docker', 'image', 'rm', image], capture_output=True, timeout=30)


if __name__ == '__main__':
    raise SystemExit(main())
