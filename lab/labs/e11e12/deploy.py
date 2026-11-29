"""Start the A07 service in a personal runtime directory; never changes host configuration."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--image', required=True)
    parser.add_argument('--repo', action='append', required=True)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=18087)
    args = parser.parse_args()
    if os.name != 'posix':
        parser.error('Deploy on the Linux Docker host')
    root = args.runtime.resolve()
    root.mkdir(parents=True, exist_ok=False)
    credentials = {'A07_API_TOKEN': secrets.token_urlsafe(32),
                   'A07_ARTIFACT_TOKEN': secrets.token_urlsafe(32)}
    private = root / 'credentials.json'
    with private.open('x', encoding='utf-8') as output:
        os.chmod(private, 0o600)
        json.dump(credentials, output)
    command = [sys.executable, str(Path(__file__).with_name('api.py')),
               '--host', args.host, '--port', str(args.port), '--data', str(root / 'jobs'),
               '--image', args.image]
    for repo in args.repo:
        command += ['--repo', repo]
    with (root / 'service.log').open('w') as log:
        proc = subprocess.Popen(command, stdout=log, stderr=log,
                                env={**os.environ, **credentials}, start_new_session=True)
    (root / 'service.pid').write_text(str(proc.pid))
    for _ in range(30):
        if proc.poll() is not None:
            raise SystemExit('API exited; see runtime service.log')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{args.port}/health', timeout=1) as response:
                if response.status == 200:
                    print(json.dumps({'status': 'RUNNING', 'pid': proc.pid, 'port': args.port,
                                      'credentials_file': str(private)}, indent=2))
                    return
        except OSError:
            time.sleep(0.2)
    raise SystemExit('API health not ready; inspect service.pid/service.log')


if __name__ == '__main__':
    main()
