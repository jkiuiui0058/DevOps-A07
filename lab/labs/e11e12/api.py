"""A07 single-worker HTTP API. Git is fetched on host; builds run in isolated Docker jobs."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import threading
from urllib.parse import unquote, urlsplit
import uuid

from worker import save

ROOT = Path(__file__).resolve().parents[3]
SHA = re.compile(r'^[0-9a-f]{40}$')
HEX = re.compile(r'^[0-9a-f]{64}$')
JOB = re.compile(r'^job-[a-f0-9]{32}$')
TERMINAL = {'SUCCEEDED', 'FAILED', 'TIMED_OUT', 'CANCELLED'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def public(state):
    return json.loads(json.dumps({k: v for k, v in state.items() if k != 'request_hash'}))


def validate(request, allowed_repos, images):
    if not isinstance(request, dict) or set(request) != {'schema_version', 'trace_id', 'job_type', 'input'}:
        raise ValueError('Expected schema_version, trace_id, job_type, input')
    if request['schema_version'] != '1.0' or request['job_type'] not in {'FULL_CHECK', 'INCREMENTAL_CHECK'}:
        raise ValueError('Unsupported schema_version/job_type')
    if not isinstance(request['trace_id'], str) or not re.fullmatch(r'trace-[a-z0-9-]{1,100}', request['trace_id']):
        raise ValueError('Invalid trace_id')
    data = request['input']
    required = {'repository', 'environment', 'build', 'configuration_id', 'commit', 'defined_by', 'idempotency_key'}
    if request['job_type'] == 'INCREMENTAL_CHECK':
        required |= {'baseline', 'base_commit'}
    if not isinstance(data, dict) or set(data) - {'verify'} != required:
        raise ValueError('Invalid input fields')
    if 'verify' in data and (request['job_type'] != 'INCREMENTAL_CHECK' or type(data['verify']) is not bool):
        raise ValueError('verify must be a boolean for INCREMENTAL_CHECK')
    repo = data['repository']
    if not isinstance(repo, dict) or set(repo) != {'url', 'commit'}:
        raise ValueError('repository requires url/commit')
    if repo['url'] not in allowed_repos:
        raise ValueError('Repository is not in operator allowlist')
    url = urlsplit(repo['url'])
    if url.scheme not in {'http', 'https'} or not url.hostname or url.username or url.password:
        raise ValueError('Repository URL must be http(s), without embedded credentials')
    if not isinstance(data['commit'], str) or not SHA.fullmatch(data['commit']) or repo['commit'] != data['commit']:
        raise ValueError('Commit must be matching full SHA')
    if data['defined_by'] != 'A07':
        raise ValueError('defined_by must be A07')
    for key in ('configuration_id', 'idempotency_key'):
        if not isinstance(data[key], str) or not 1 <= len(data[key]) <= 128:
            raise ValueError('Invalid ' + key)
    env = data['environment']
    if not isinstance(env, dict) or set(env) != {'image', 'project_root'}:
        raise ValueError('environment requires image/project_root')
    if env['project_root'] != '/workspace/project' or not isinstance(env['image'], str):
        raise ValueError('Unsupported project_root/image')
    if env['image'] not in images and not env['image'].startswith('a07-e12-241098114:'):
        raise ValueError('Image is not in operator allowlist')
    build = data['build']
    if not isinstance(build, dict) or set(build) - {'clean_command', 'build_command', 'verify_command', 'timeout_seconds'}:
        raise ValueError('Invalid build configuration')
    if build.get('clean_command') != 'make clean' or build.get('build_command') != 'make app':
        raise ValueError('Teaching profile supports make clean / make app')
    if 'verify_command' in build and not isinstance(build['verify_command'], str):
        raise ValueError('Invalid verify_command')
    timeout = build.get('timeout_seconds', 120)
    if type(timeout) is not int or not 1 <= timeout <= 900:
        raise ValueError('timeout_seconds must be 1..900')
    if request['job_type'] == 'INCREMENTAL_CHECK':
        old = data['baseline']
        if not isinstance(old, dict) or set(old) != {'commit', 'configuration_id', 'actual_graph_uri', 'sha256'}:
            raise ValueError('baseline requires commit/configuration_id/actual_graph_uri/sha256')
        if old['commit'] != data['base_commit'] or not isinstance(old['commit'], str) or not SHA.fullmatch(old['commit']):
            raise ValueError('STALE_REPORT: invalid base commit')
        if old['configuration_id'] != data['configuration_id']:
            raise ValueError('STALE_REPORT: configuration mismatch')
        if not isinstance(old['sha256'], str) or not HEX.fullmatch(old['sha256']):
            raise ValueError('Invalid baseline SHA256')
    return data


class Store:
    def __init__(self, root, images, allowed_repos, runner=None):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.images, self.allowed_repos = images, allowed_repos
        self.runner = runner or self.run_job
        self.lock = threading.RLock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.jobs, self.keys = {}, {}
        for path in self.root.glob('job-*/state.json'):
            state = json.loads(path.read_text())
            if state['status'] not in TERMINAL:
                state.update(status='FAILED', error={'code': 'ANALYSIS_5001', 'message': 'SERVER_RESTARTED'})
                save(path, state)
            self.jobs[state['job_id']] = state
            self.keys[state['input']['idempotency_key']] = state['job_id']

    def submit(self, request):
        data = validate(request, self.allowed_repos, self.images)
        # trace_id is also identity: never silently return a job from a different trace.
        fingerprint = digest(json.dumps(request, sort_keys=True).encode())
        with self.lock:
            key = data['idempotency_key']
            if key in self.keys:
                previous = self.jobs[self.keys[key]]
                if previous['request_hash'] != fingerprint:
                    raise ValueError('IDEMPOTENCY_CONFLICT')
                return public(previous)
            baseline = None
            if request['job_type'] == 'INCREMENTAL_CHECK':
                old = data['baseline']
                baseline = self.read_artifact(old['actual_graph_uri'])
                if digest(baseline) != old['sha256']:
                    raise ValueError('ARTIFACT_HASH_MISMATCH')
                cache = json.loads(baseline)
                if (cache['commit'] != data['base_commit'] or cache['configuration_id'] != data['configuration_id']
                        or cache['repository_url'] != data['repository']['url']):
                    raise ValueError('STALE_REPORT')
            jid = 'job-' + uuid.uuid4().hex
            folder = self.root / jid
            save(folder / 'request.json', request)
            if baseline is not None:
                (folder / 'baseline.json').write_bytes(baseline)
            state = {**request, 'job_id': jid, 'status': 'QUEUED', 'request_hash': fingerprint,
                     'execution': {'created_at': now()}, 'output': None, 'error': None}
            self.jobs[jid], self.keys[key] = state, jid
            save(folder / 'state.json', state)
            self.pool.submit(self.work, jid)
            return public(state)

    def read_artifact(self, uri):
        if not isinstance(uri, str) or not uri.startswith('artifact://pair07/'):
            raise ValueError('Invalid artifact URI')
        parts = uri[len('artifact://pair07/'):].split('/')
        if len(parts) != 2 or not JOB.fullmatch(parts[0]):
            raise ValueError('Invalid artifact URI')
        jid, name = parts
        state = self.jobs.get(jid)
        if not state or state['status'] != 'SUCCEEDED':
            raise ValueError('ARTIFACT_NOT_READY')
        artifacts = state['output']['artifacts']
        if name not in artifacts or name not in {'cache.json', 'report.json', 'evidence.tar.gz'}:
            raise ValueError('ARTIFACT_NOT_FOUND')
        return (self.root / jid / 'evidence' / name).read_bytes()

    def work(self, jid):
        folder = self.root / jid
        with self.lock:
            state = self.jobs[jid]
            state['status'] = 'RUNNING'
            state['execution']['started_at'] = now()
            save(folder / 'state.json', state)
        try:
            output = self.runner(folder, state)
            terminal = {'status': 'SUCCEEDED', 'output': output}
        except Exception as exc:
            timed_out = isinstance(exc, (TimeoutError, subprocess.TimeoutExpired))
            terminal = {'status': 'TIMED_OUT' if timed_out else 'FAILED', 'output': None,
                        'error': {'code': 'EXEC_4002' if timed_out else 'ANALYSIS_5001', 'message': str(exc)}}
        with self.lock:
            state.update(terminal)
            state['execution']['finished_at'] = now()
            save(folder / 'state.json', state)

    def run_job(self, folder, state):
        data = state['input']
        deadline = data['build'].get('timeout_seconds', 120)
        environment = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_CONFIG_NOSYSTEM='1')
        environment['GIT_CONFIG_GLOBAL'] = '/dev/null'
        for args in ([ 'git', '-c', 'http.followRedirects=false', 'clone', '--no-checkout', '--',
                       data['repository']['url'], str(folder / 'repo')],
                     ['git', '-C', str(folder / 'repo'), 'checkout', '--detach', data['commit']]):
            checked_command(args, folder, environment, deadline, folder / 'fetch.log')
        # Do not pull arbitrary images, and never run project build commands on the HTTP host.
        checked_command(['docker', 'image', 'inspect', data['environment']['image']], folder,
                        environment, 10, folder / 'image.log')
        cmd = ['docker', 'run', '--rm', '--name', 'a07-' + state['job_id'], '--network', 'none',
               '--cpus', '2', '--memory', '1g', '--pids-limit', '256', '--cap-add', 'SYS_PTRACE',
               '--user', f'{os.getuid()}:{os.getgid()}', '-e', 'HOME=/tmp', '-e', 'PYTHONDONTWRITEBYTECODE=1',
               '-e', 'PYTHONPATH=/code/lab/labs/e11e12:/code/lab/labs/e8e10:/app',
               '-v', f'{ROOT / "lab"}:/code/lab:ro',
               '-v', f'{ROOT / "A-buildchecker/services/buildchecker"}:/app:ro',
               '-v', f'{folder}:/jobs/{state["job_id"]}', '--entrypoint', 'python3',
               data['environment']['image'], '/code/lab/labs/e11e12/worker.py', '/jobs/' + state['job_id']]
        try:
            try:
                checked_command(cmd, folder, environment, deadline * 4 + 30, folder / 'worker.log')
            except ValueError:
                if not (folder / 'worker-result.json').is_file():
                    raise
        finally:
            subprocess.run(['docker', 'rm', '-f', 'a07-' + state['job_id']], capture_output=True, timeout=15)
        result = json.loads((folder / 'worker-result.json').read_text())
        if result['status'] == 'TIMED_OUT':
            raise TimeoutError(result['error']['message'])
        if result['status'] != 'SUCCEEDED':
            raise ValueError(result['error']['message'])
        import tarfile
        evidence = folder / 'evidence'
        with tarfile.open(evidence / 'evidence.tar.gz', 'w:gz') as archive:
            for path in evidence.iterdir():
                if path.name != 'evidence.tar.gz':
                    archive.add(path, arcname=path.name)
        artifacts = {}
        for name in ('report.json', 'cache.json', 'evidence.tar.gz'):
            raw = (evidence / name).read_bytes()
            artifacts[name] = {'uri': f'artifact://pair07/{state["job_id"]}/{name}',
                               'sha256': digest(raw), 'bytes': len(raw)}
        return {**result['output'], 'commit': data['commit'], 'artifacts': artifacts}


def checked_command(args, cwd, env, timeout, log):
    with log.open('a', encoding='utf-8') as output:
        proc = subprocess.Popen(args, cwd=cwd, env=env, stdout=output, stderr=output,
                                start_new_session=True)
        try:
            code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            raise
    if code:
        raise ValueError('COMMAND_FAILED: ' + args[0] + '; inspect ' + log.name)


def handler(store, token, artifact_token):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def log_message(self, *_):
            pass  # Do not log credentials, secret artifact prefixes or request bodies.

        def send(self, code, value):
            raw = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            return hmac.compare_digest(self.headers.get('Authorization', ''), 'Bearer ' + token)

        def do_POST(self):
            if not self.authorized():
                return self.send(401, {'error': 'UNAUTHORIZED'})
            if urlsplit(self.path).path not in {'/v1/jobs', '/v1/full-check-jobs', '/v1/incremental-check-jobs'}:
                return self.send(404, {'error': 'NOT_FOUND'})
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 65536:
                    raise ValueError('Body size must be 1..65536')
                request = json.loads(self.rfile.read(length))
                expected = {'/v1/full-check-jobs': 'FULL_CHECK', '/v1/incremental-check-jobs': 'INCREMENTAL_CHECK'}.get(self.path)
                if expected and (not isinstance(request, dict) or request.get('job_type') != expected):
                    raise ValueError('Endpoint/job_type mismatch')
                self.send(202, store.submit(request))
            except (ValueError, TypeError, KeyError) as exc:
                self.send(409 if str(exc) == 'IDEMPOTENCY_CONFLICT' else 400, {'error': str(exc)})

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == '/health':
                return self.send(200, {'status': 'ok', 'service': 'a07-detection', 'schema_version': '1.0'})
            # B07's current downloader cannot add Authorization: use a private capability prefix.
            secret_prefix = '/read/' + artifact_token + '/'
            is_capability = path.startswith(secret_prefix)
            if not is_capability and not self.authorized():
                return self.send(401, {'error': 'UNAUTHORIZED'})
            if path.startswith('/v1/jobs/') and not is_capability:
                jid = path[len('/v1/jobs/'):]
                with store.lock:
                    state = store.jobs.get(jid)
                    return self.send(200, public(state)) if state else self.send(404, {'error': 'NOT_FOUND'})
            prefix = secret_prefix if is_capability else '/v1/artifacts/'
            if path.startswith(prefix):
                try:
                    raw = store.read_artifact('artifact://' + path[len(prefix):])
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/gzip' if path.endswith('.gz') else 'application/json')
                    self.send_header('X-Artifact-Sha256', digest(raw))
                    self.send_header('Content-Length', str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (ValueError, OSError):
                    self.send(404, {'error': 'NOT_FOUND'})
                return
            self.send(404, {'error': 'NOT_FOUND'})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=18087)
    parser.add_argument('--data', type=Path, required=True)
    parser.add_argument('--image', action='append', required=True)
    parser.add_argument('--repo', action='append', required=True)
    args = parser.parse_args()
    token, artifact_token = os.environ.get('A07_API_TOKEN', ''), os.environ.get('A07_ARTIFACT_TOKEN', '')
    if min(len(token), len(artifact_token)) < 24:
        parser.error('A07_API_TOKEN and A07_ARTIFACT_TOKEN must each have at least 24 characters')
    store = Store(args.data, args.image, args.repo)
    server = ThreadingHTTPServer((args.host, args.port), handler(store, token, artifact_token))
    try:
        server.serve_forever()
    finally:
        server.server_close()
        store.pool.shutdown(wait=True)


if __name__ == '__main__':
    main()
