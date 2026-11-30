"""Run E11-A using the existing BuildChecker toolchain image on Linux."""
import argparse
import os
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    if os.name != 'posix':
        parser.error('Run on the Linux cloud host')
    root = Path(__file__).resolve().parent
    out = (root / args.out).resolve()
    if not out.is_relative_to(root / 'work') or out == root / 'work' or out.exists():
        parser.error('--out must be a NEW subdirectory of lab/work/')
    service = root.parent / 'A-buildchecker/services/buildchecker'
    if not (service / 'buildchecker/fullcheck.py').is_file():
        parser.error('Current A-buildchecker service source is missing')
    cmd = [
        'docker', 'run', '--rm', '--network', 'none', '--cpus', '2',
        '--memory', '1g', '--pids-limit', '256', '--cap-add', 'SYS_PTRACE',
        '--user', f'{os.getuid()}:{os.getgid()}', '-e', 'HOME=/tmp',
        '-e', 'PYTHONDONTWRITEBYTECODE=1',
        '-e', 'PYTHONPATH=/course/labs/e8e10:/app',
        '-v', f'{root}:/course', '-v', f'{service}:/app:ro',
        '-w', '/course', '--entrypoint', 'python3', args.image,
        'labs/e11e12/e11_a.py', '--out', '/course/' + out.relative_to(root).as_posix(),
    ]
    print('IMAGE=' + args.image, flush=True)
    return subprocess.call(cmd)


if __name__ == '__main__':
    raise SystemExit(main())
