"""Personal-directory HTTPS gateway: trusted IP certificate, nginx, periodic renewal.

Uses free ports 80 (ACME validation) and 443 (HTTPS); changes no firewall,
global nginx configuration, Docker settings, or existing authentication files.
"""
import argparse
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import uuid


def run(command, log, timeout=600):
    with log.open('a', encoding='utf-8') as output:
        result = subprocess.run(command, stdout=output, stderr=output, timeout=timeout)
    if result.returncode:
        raise RuntimeError('Command failed; inspect ' + log.name)


def certbot(settings, root, staging=False, renew=False):
    area = 'staging' if staging else 'production'
    command = ['docker', 'run', '--rm', '--network', 'host', '--cpus', '1',
               '--memory', '256m', '--pids-limit', '64', '-v', f'{root}:/state',
               settings['certbot_image'], 'renew' if renew else 'certonly',
               '--non-interactive', '--config-dir', f'/state/{area}/config',
               '--work-dir', f'/state/{area}/work', '--logs-dir', f'/state/{area}/logs']
    if renew:
        command += ['--no-random-sleep-on-renew']
    else:
        command += ['--standalone', '--preferred-profile', 'shortlived',
                    '--ip-address', settings['ip'], '--cert-name', 'a07-e12',
                    '--agree-tos', '--register-unsafely-without-email']
    if staging:
        command += ['--staging']
    return command


def renew_loop(root):
    settings = json.loads((root / 'gateway.json').read_text())
    while True:
        try:
            run(certbot(settings, root, renew=True), root / 'renewal.log')
            run(['docker', 'kill', '--signal', 'HUP', settings['container']], root / 'renewal.log', 20)
            (root / 'renewal-status.json').write_text(json.dumps({'last_success_unix': time.time()}))
        except Exception as exc:
            with (root / 'renewal.log').open('a') as log:
                log.write(type(exc).__name__ + ': ' + str(exc) + '\n')
        time.sleep(6 * 60 * 60)


def deploy(args):
    ipaddress.IPv4Address(args.ip)
    root = args.runtime.resolve()
    for port in (80, 443):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(('0.0.0.0', port))
    with urllib.request.urlopen(f'http://127.0.0.1:{args.backend_port}/health', timeout=5) as health:
        if health.status != 200:
            raise ValueError('Backend is not healthy')
    root.mkdir(parents=True, exist_ok=False)
    root.chmod(0o700)
    settings = {'ip': args.ip, 'backend_port': args.backend_port,
                'certbot_image': args.certbot_image, 'nginx_image': args.nginx_image,
                'container': 'a07-https-241098114-' + uuid.uuid4().hex[:8]}
    (root / 'gateway.json').write_text(json.dumps(settings, indent=2))
    # First validate the route with staging, then issue a publicly trusted certificate.
    run(certbot(settings, root, staging=True), root / 'install.log')
    run(certbot(settings, root), root / 'install.log')
    config = root / 'nginx.conf'
    config.write_text('''worker_processes 1;
pid /tmp/nginx.pid;
error_log /dev/stderr crit;
events { worker_connections 256; }
http {
    access_log off;
    server_tokens off;
    client_max_body_size 64k;
    client_body_timeout 30s;
    server {
        listen 443 ssl;
        ssl_certificate /certificates/live/a07-e12/fullchain.pem;
        ssl_certificate_key /certificates/live/a07-e12/privkey.pem;
        ssl_protocols TLSv1.2 TLSv1.3;
        location / {
            proxy_pass http://127.0.0.1:BACKEND_PORT;
            proxy_http_version 1.1;
            proxy_set_header Host $host;
            proxy_set_header Connection "";
            proxy_read_timeout 60s;
        }
    }
}
'''.replace('BACKEND_PORT', str(args.backend_port)))
    mounts = ['--network', 'host', '--read-only', '--tmpfs', '/var/cache/nginx',
              '--tmpfs', '/tmp', '--cpus', '0.5', '--memory', '128m', '--pids-limit', '64',
              '-v', f'{config}:/etc/nginx/nginx.conf:ro',
              '-v', f'{root / "production/config"}:/certificates:ro', '--entrypoint', 'nginx']
    run(['docker', 'run', '--rm', *mounts, args.nginx_image, '-t'], root / 'install.log', 30)
    run(['docker', 'run', '-d', '--restart', 'unless-stopped', '--name', settings['container'],
         *mounts, args.nginx_image, '-g', 'daemon off;'], root / 'install.log', 30)
    with (root / 'renewal-process.log').open('a') as log:
        proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), 'renew',
                                 '--runtime', str(root)], stdout=log, stderr=log, start_new_session=True)
    (root / 'renewal.pid').write_text(str(proc.pid))
    print(json.dumps({'status': 'STARTED', 'container': settings['container'],
                      'renewal_pid': proc.pid, 'runtime': str(root)}, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['deploy', 'renew'])
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--ip')
    parser.add_argument('--backend-port', type=int, default=18087)
    parser.add_argument('--certbot-image', default='certbot/certbot:v5.4.0')
    parser.add_argument('--nginx-image', default='nginx:1.28-alpine')
    args = parser.parse_args()
    if os.name != 'posix':
        parser.error('Run on the Linux Docker host')
    if args.mode == 'renew':
        renew_loop(args.runtime.resolve())
    elif not args.ip or not 1 <= args.backend_port <= 65535:
        parser.error('--ip and a valid backend port are required')
    else:
        deploy(args)


if __name__ == '__main__':
    main()
