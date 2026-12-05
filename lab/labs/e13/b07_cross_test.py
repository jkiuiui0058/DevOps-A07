"""Record real hosted B07 calls; credentials stay outside requests and evidence."""
import argparse
import base64
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import ssl
import time
import urllib.error
import urllib.request
import uuid

BASE = 'cdc3c99870aeee0578cbd98302a5acca67869ba6'
TARGET = 'eaf7106a66068044d9b42d7fc199f5c24673e632'
REPO = 'https://github.com/jkiuiui0058/DevOps-A07.git'


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


class Recorder:
    def __init__(self, out, notes, a_credentials, a_url):
        self.out = out
        text = notes.read_text(encoding='utf-8')
        user = re.search(r'用户名：([^\s]+)', text)[1]
        password = re.search(r'密码：([^\s]+)', text)[1]
        self.b_url = re.search(r'https://[0-9.]+', text)[0]
        self.b_auth = 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()
        self.a_auth = 'Bearer ' + json.loads(a_credentials.read_text(encoding='utf-8'))['A07_API_TOKEN']
        self.a_url = a_url.rstrip('/')
        self.secrets = [password, self.b_auth, self.a_auth, self.a_auth.removeprefix('Bearer ')]
        self.context = ssl.create_default_context()

    def call(self, service, path, folder, payload=None, *, auth=True, headers=None):
        folder = self.out / folder
        folder.mkdir(parents=True, exist_ok=True)
        if payload is not None:
            save(folder / 'request.json', payload)
        base = self.a_url if service == 'a07' else self.b_url + '/b07/' + service
        request_headers = {'Content-Type': 'application/json', **(headers or {})}
        if auth:
            request_headers['Authorization'] = self.a_auth if service == 'a07' else self.b_auth
        request = urllib.request.Request(base + path,
            data=json.dumps(payload).encode() if payload is not None else None, headers=request_headers)
        started = time.monotonic()
        for attempt in range(4 if payload is None else 1):
            try:
                response = urllib.request.urlopen(request, timeout=45, context=self.context)
                break
            except urllib.error.HTTPError as exc:
                response = exc
                break
            except Exception as exc:
                reason = str(getattr(exc, 'reason', type(exc).__name__))
                for secret in self.secrets:
                    reason = reason.replace(secret, '[REDACTED]')
                event = {'error_type': type(exc).__name__, 'reason': reason,
                    'elapsed_s': time.monotonic() - started,
                    'recorded_at': datetime.now(timezone.utc).isoformat()}
                events_path = folder / 'transport-events.json'
                events = json.loads(events_path.read_text()) if events_path.exists() else []
                save(events_path, events + [event])
                if attempt == (3 if payload is None else 0):
                    raise RuntimeError('Transport failed; resume to query the original job') from None
                time.sleep(2 ** attempt)
        with response:
            raw = response.read()
            text = raw.decode(errors='replace')
            for secret in self.secrets:
                text = text.replace(secret, '[REDACTED]')
            text = re.sub(r'/read/[^/\s"<>]+', '/read/[REDACTED]', text)
            try:
                body = json.loads(text)
            except ValueError:
                body = {'text': text}
            save(folder / 'response.json', body)
            save(folder / 'http.json', {'service': service, 'path': path,
                'authenticated': auth, 'http_status': response.code,
                'elapsed_s': round(time.monotonic() - started, 3),
                'recorded_at': datetime.now(timezone.utc).isoformat(),
                'body_sha256': hashlib.sha256(raw).hexdigest(),
                'redacted': text.encode() != raw,
                'headers': {k: v for k, v in response.headers.items()
                    if k.lower() in {'date', 'content-type', 'x-artifact-sha256'}}})
            return response.code, body, raw

    def job(self, service, path, folder, payload, headers=None):
        previous = self.out / folder / 'submit/response.json'
        if previous.exists():
            assert json.loads(previous.with_name('request.json').read_text()) == payload, 'Resume input changed'
            body = json.loads(previous.read_text())
            status = json.loads(previous.with_name('http.json').read_text())['http_status']
            latest = self.out / folder / 'terminal/response.json'
            if latest.exists():
                body = json.loads(latest.read_text())
        else:
            status, body, _ = self.call(service, path, folder + '/submit', payload, headers=headers)
        if status != 202 or not body.get('job_id'):
            return {'submit_http': status, 'response': body}
        job_id = body['job_id']
        deadline = time.monotonic() + 1100
        polls_path = self.out / folder / 'polls.json'
        polls = json.loads(polls_path.read_text()) if polls_path.exists() else []
        while body.get('status') not in {'SUCCEEDED', 'FAILED', 'TIMED_OUT', 'CANCELLED'}:
            if time.monotonic() >= deadline:
                raise TimeoutError('Polling budget exhausted; remote task is not assumed stopped')
            time.sleep(4)
            status, body, _ = self.call(service, '/v1/jobs/' + job_id, folder + '/terminal')
            polls.append({'at': datetime.now(timezone.utc).isoformat(), 'http': status, 'status': body.get('status')})
            save(self.out / folder / 'polls.json', polls)
            if status != 200:
                raise RuntimeError('Job query failed; task state is unknown')
        if body.get('trace_id') != payload['trace_id']:
            raise ValueError('Trace mismatch')
        return body

    def artifact(self, service, metadata, folder, filename):
        assert metadata['uri'].startswith('artifact://pair07/')
        status, _, raw = self.call(service, '/v1/artifacts/' + metadata['uri'][len('artifact://'):], folder)
        actual = hashlib.sha256(raw).hexdigest()
        assert status == 200 and actual == metadata['sha256'], 'Artifact HTTP/hash mismatch'
        assert not any(secret.encode() in raw for secret in self.secrets), 'Secret in artifact'
        (self.out / folder / filename).write_bytes(raw)
        return json.loads(raw) if filename.endswith('.json') else {'sha256': actual}


def detection_request(trace, commit, suffix):
    return {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'FULL_CHECK', 'input': {
        'repository': {'url': REPO, 'commit': commit}, 'commit': commit,
        'environment': {'image': 'course-e11:241098114-20261128-01', 'project_root': '/workspace/project'},
        'build': {'clean_command': 'make clean', 'build_command': 'make app',
            'verify_command': 'make verify', 'timeout_seconds': 900},
        'configuration_id': 'e13-a07-calibration-gcc-o0', 'defined_by': 'A07',
        'idempotency_key': trace + '-' + suffix}}


def repair_request(source, trace, suffix):
    request = json.loads((source / 'repair-request.json').read_text(encoding='utf-8'))
    request['trace_id'] = trace
    request['input']['idempotency_key'] = trace + '-' + suffix
    return request


def outcome(job):
    return {key: job.get(key) for key in ('job_id', 'status', 'error', 'output', 'submit_http', 'response') if key in job}


def run(recorder, phase, source=None):
    r = recorder
    previous = r.out / 'summary.json'
    trace = json.loads(previous.read_text())['trace_id'] if previous.exists() else 'trace-e13-a07-' + uuid.uuid4().hex
    summary = {'trace_id': trace, 'phase': phase, 'base': BASE, 'target': TARGET, 'checks': {}}
    save(r.out / 'summary.json', summary)
    if phase == 'probe':
        for service in ('draft', 'mdfixer'):
            for auth in (False, True):
                code, _, _ = r.call(service, '/health', service + ('/auth' if auth else '/unauth'), auth=auth)
                summary['checks'][service + ('_authenticated' if auth else '_unauthenticated')] = code
    elif phase == 'detect':
        full_request = detection_request(trace, BASE, 'full')
        full = r.job('a07', '/v1/full-check-jobs', 'full', full_request)
        summary['checks']['full'] = full.get('status', full)
        save(r.out / 'summary.json', summary)
        assert full.get('status') == 'SUCCEEDED', 'Full detection failed'
        full_report = r.artifact('a07', full['output']['artifacts']['report.json'], 'full/report', 'report.json')
        assert full_report['findings'] == []
        cache = full['output']['artifacts']['cache.json']
        r.artifact('a07', cache, 'full/cache', 'cache.json')
        r.artifact('a07', full['output']['artifacts']['evidence.tar.gz'], 'full/evidence', 'evidence.tar.gz')
        inc_request = detection_request(trace, TARGET, 'incremental')
        inc_request['job_type'] = 'INCREMENTAL_CHECK'
        inc_request['input'].update(base_commit=BASE, baseline={
            'commit': BASE, 'configuration_id': 'e13-a07-calibration-gcc-o0',
            'actual_graph_uri': cache['uri'], 'sha256': cache['sha256']})
        inc = r.job('a07', '/v1/incremental-check-jobs', 'incremental', inc_request)
        summary['checks']['incremental'] = inc.get('status', inc)
        save(r.out / 'summary.json', summary)
        assert inc.get('status') == 'SUCCEEDED', 'Incremental detection failed'
        metadata = inc['output']['artifacts']['report.json']
        report = r.artifact('a07', metadata, 'incremental/report', 'report.json')
        assert [(x['type'], x['target'], x['dependency']) for x in report['findings']] == [('MISSING', 'main.o', 'policy.h')]
        r.artifact('a07', inc['output']['artifacts']['cache.json'], 'incremental/cache', 'cache.json')
        r.artifact('a07', inc['output']['artifacts']['evidence.tar.gz'], 'incremental/evidence', 'evidence.tar.gz')
        request = {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'REPAIR', 'input': {
            'repository': {'url': REPO, 'commit': TARGET}, 'commit': TARGET,
            'md_report_uri': metadata['uri'], 'md_report_sha256': metadata['sha256'], 'makefile': 'Makefile',
            'env': {'build': 'make clean && make app', 'verify': './app', 'verify_expected_output': '25'},
            'recheck': {'header': 'policy.h', 'macro': 'POLICY_CORRECTION', 'old_value': '3', 'new_value': '5',
                'target': 'app', 'program': './app', 'expected_output': '27', 'timeout_seconds': 120},
            'time_limit': 600, 'idempotency_key': trace + '-repair'}}
        save(r.out / 'repair-request.json', request)
        summary['checks']['expected_findings_match'] = True
    elif phase == 'repair':
        request = repair_request(source, trace, 'repair')
        job = r.job('mdfixer', '/v1/repair-jobs', 'normal', request)
        summary['checks']['normal'] = outcome(job)
        save(r.out / 'summary.json', summary)
        # Exact replay and same-key/different-input conflict are observable via HTTP.
        code, repeat, _ = r.call('mdfixer', '/v1/repair-jobs', 'idempotency/repeat', request)
        summary['checks']['idempotency_reuse'] = {'http': code,
            'same_job_id': bool(job.get('job_id')) and repeat.get('job_id') == job['job_id']}
        conflict = copy.deepcopy(request)
        conflict['input']['repository']['commit'] = BASE
        conflict['input']['commit'] = BASE
        code, body, _ = r.call('mdfixer', '/v1/repair-jobs', 'idempotency/conflict', conflict)
        summary['checks']['idempotency_conflict'] = {'http': code, 'body': body}
    elif phase == 'negative':
        request = repair_request(source, trace, 'negative')
        for name in ('stale', 'hash', 'timeout', 'verify-reject', 'recovery'):
            current = copy.deepcopy(request)
            data = current['input']
            data['idempotency_key'] = trace + '-' + name
            if name == 'stale':
                data['repository']['commit'] = data['commit'] = BASE
            elif name == 'hash':
                data['md_report_sha256'] = '0' * 64
            elif name == 'timeout':
                data['time_limit'] = 1
            elif name == 'verify-reject':
                data['env']['verify_expected_output'] = '999'
            job = r.job('mdfixer', '/v1/repair-jobs', name, current)
            summary['checks'][name] = outcome(job)
            save(r.out / 'summary.json', summary)
            print(name + ': ' + str(job.get('status', job.get('submit_http'))), flush=True)
    elif phase in {'draft', 'draft-recovery'}:
        # This candidate already builds. One iteration cannot invoke the repair LLM.
        # The required LLM headers are inert test configuration, not usable credentials.
        headers = {'X-LLM-Api-Url': 'https://example.invalid/v1/chat/completions',
            'X-LLM-Api-Key': 'e13-unused-no-llm-call', 'X-LLM-Model': 'e13-unused'}
        summary['scope'] = 'Existing Dockerfile, max_iterations=1; no LLM generation or repair claim'
        for name in (('recovery',) if phase == 'draft-recovery' else ('normal', 'timeout', 'recovery')):
            request = {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'DRAFT', 'input': {
                'repository': {'url': REPO, 'commit': TARGET},
                'build': {'command': 'make app', 'workdir': '/workspace/project'},
                'verify': {'command': './app', 'expected_output': '25'},
                'max_iterations': 1, 'time_limit': 1 if name == 'timeout' else 900,
                'idempotency_key': trace + '-' + name}}
            job = r.job('draft', '/v1/dockerfile-jobs', name, request, headers=headers)
            summary['checks'][name] = outcome(job)
            save(r.out / 'summary.json', summary)
            print(name + ': ' + str(job.get('status', job.get('submit_http'))), flush=True)
            if name == 'normal':
                code, repeat, _ = r.call('draft', '/v1/dockerfile-jobs', 'idempotency/repeat', request, headers=headers)
                summary['checks']['idempotency_reuse'] = {'http': code,
                    'same_job_id': bool(job.get('job_id')) and repeat.get('job_id') == job['job_id']}
                conflict = copy.deepcopy(request)
                conflict['input']['repository']['commit'] = BASE
                code, body, _ = r.call('draft', '/v1/dockerfile-jobs', 'idempotency/conflict', conflict, headers=headers)
                summary['checks']['idempotency_conflict'] = {'http': code, 'body': body}
    save(r.out / 'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=['probe', 'detect', 'repair', 'negative', 'draft', 'draft-recovery'])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--notes', type=Path, required=True)
    parser.add_argument('--a-credentials', type=Path, required=True)
    parser.add_argument('--a-url', required=True)
    parser.add_argument('--source', type=Path, help='detect phase output directory')
    parser.add_argument('--resume', action='store_true', help='query recorded jobs without creating replacements')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=args.resume)
    recorder = Recorder(args.out, args.notes, args.a_credentials, args.a_url)
    if args.phase in {'repair', 'negative'} and args.source is None:
        parser.error('--source is required for repair and negative')
    run(recorder, args.phase, args.source)


if __name__ == '__main__':
    main()
