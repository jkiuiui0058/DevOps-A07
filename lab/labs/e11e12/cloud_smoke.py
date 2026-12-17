"""Real HTTP -> Docker -> Git/strace smoke check; leaves the personal API running."""
import argparse
import copy
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import urllib.request

from orchestrate import Client, fetch_artifact
from worker import save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--image', required=True)
    parser.add_argument('--port', type=int, default=18087)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'e8e10'))
    from lab import fixture, commit, run
    project = out / 'source'
    fixture(project)
    base = run(['git', 'rev-parse', 'HEAD'], project).strip()
    (project / 'helper.c').write_text('int helper(void){return 0+0;}\n')
    body = commit(project, 'E12 API body change')
    (project / 'main.c').write_text('#include "extra.h"\n' + (project / 'main.c').read_text())
    target = commit(project, 'E12 API extra include')
    before_timeout = (project / 'Makefile').read_text()
    (project / 'Makefile').write_text(before_timeout.replace('\tgcc $(CFLAGS)', '\tsleep 5\n\tgcc $(CFLAGS)'))
    timeout_commit = commit(project, 'E12 API controlled timeout')
    git_root = out / 'git-http'
    git_root.mkdir()
    run(['git', 'clone', '--bare', str(project), str(git_root / 'repo.git')], out)
    run(['git', '--git-dir=' + str(git_root / 'repo.git'), 'update-server-info'], out)
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    git_http = ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Quiet, directory=str(git_root)))
    threading.Thread(target=git_http.serve_forever, daemon=True).start()
    repository_url = f'http://127.0.0.1:{git_http.server_port}/repo.git'
    # Bind loopback for the teaching deployment; access remotely through SSH forwarding.
    deployed = subprocess.run([sys.executable, str(Path(__file__).with_name('deploy.py')),
        '--runtime', str(out / 'runtime'), '--image', args.image, '--port', str(args.port),
        '--repo', repository_url,
        '--repo', 'https://github.com/jkiuiui0058/DevOps-A07.git',
        '--repo', 'https://github.com/Cedar-bog/DevOps-B07.git'], capture_output=True, text=True, check=True)
    (out / 'deploy.log').write_text(deployed.stdout + deployed.stderr)
    credentials = json.loads((out / 'runtime/credentials.json').read_text())
    client = Client(f'http://127.0.0.1:{args.port}', {'Authorization': 'Bearer ' + credentials['A07_API_TOKEN']})
    data = {'repository': {'url': repository_url, 'commit': base},
            'environment': {'image': args.image, 'project_root': '/workspace/project'},
            'build': {'clean_command': 'make clean', 'build_command': 'make app',
                      'verify_command': './app', 'timeout_seconds': 30},
            'configuration_id': 'e12-smoke', 'commit': base, 'defined_by': 'A07', 'idempotency_key': 'smoke-full'}
    full_request = {'schema_version': '1.0', 'trace_id': 'trace-e12-smoke', 'job_type': 'FULL_CHECK', 'input': data}
    full = client.job('/v1/full-check-jobs', full_request, out / 'full')
    cache = full['output']['artifacts']['cache.json']
    states = {'full': full}
    for name, sha in (('include', target), ('body', body)):
        current = copy.deepcopy(data)
        current.update(commit=sha, idempotency_key='smoke-' + name, base_commit=base,
                       baseline={'commit': base, 'configuration_id': 'e12-smoke',
                                 'actual_graph_uri': cache['uri'], 'sha256': cache['sha256']})
        current['repository']['commit'] = sha
        req = {'schema_version': '1.0', 'trace_id': 'trace-e12-smoke', 'job_type': 'INCREMENTAL_CHECK', 'input': current}
        states[name] = client.job('/v1/incremental-check-jobs', req, out / name)
        fetch_artifact(client, states[name]['output']['artifacts']['report.json'], out / (name + '-report.json'))
        if name == 'include':
            inc_request = req
    assert states['include']['output']['refreshed'] == ['main.o']
    assert states['include']['output']['reused'] == ['helper.o']
    assert states['body']['output']['reused'] == ['main.o', 'helper.o']
    repeated = client.json('/v1/full-check-jobs', full_request)
    assert repeated['job_id'] == full['job_id']
    failures = {}
    for name, modification in (
        ('hash', lambda r: r['input']['baseline'].update(sha256='0' * 64)),
        ('stale', lambda r: (r['input'].update(base_commit='0' * 40), r['input']['baseline'].update(commit='0' * 40))),
        ('idempotency', lambda r: r['input'].update(configuration_id='changed')),
    ):
        bad = copy.deepcopy(full_request if name == 'idempotency' else inc_request)
        if name != 'idempotency':
            bad['input']['idempotency_key'] = 'bad-' + name
        modification(bad)
        try:
            client.json('/v1/jobs', bad)
        except ValueError as exc:
            failures[name] = str(exc)
        else:
            raise AssertionError('Invalid request accepted: ' + name)
    assert 'ARTIFACT_HASH_MISMATCH' in failures['hash']
    assert 'STALE_REPORT' in failures['stale']
    assert 'HTTP_409' in failures['idempotency']
    slow = copy.deepcopy(full_request)
    slow['input'].update(commit=timeout_commit, idempotency_key='timeout')
    slow['input']['repository']['commit'] = timeout_commit
    slow['input']['build']['timeout_seconds'] = 1
    try:
        client.job('/v1/jobs', slow, out / 'timeout')
    except ValueError:
        timeout_state = json.loads((out / 'timeout/state.json').read_text())
        assert timeout_state['status'] == 'TIMED_OUT', timeout_state
    else:
        raise AssertionError('Expected timeout')
    remaining = run(['docker', 'ps', '-q', '--filter', 'name=a07-' + timeout_state['job_id']], out).strip()
    assert not remaining
    recovery = copy.deepcopy(full_request)
    recovery['input']['idempotency_key'] = 'after-timeout'
    recovered = client.job('/v1/jobs', recovery, out / 'recovery')
    # Use the exact capability download mechanism consumed by B's _fetch_report.
    meta = states['include']['output']['artifacts']['report.json']
    path = '/read/' + credentials['A07_ARTIFACT_TOKEN'] + '/' + meta['uri'][len('artifact://'):]
    downloaded, headers = Client(client.base).call(path)
    import hashlib
    assert hashlib.sha256(downloaded).hexdigest() == meta['sha256'] == headers['X-Artifact-Sha256']
    summary = {'passed': True, 'base_commit': base, 'body_commit': body, 'target_commit': target,
               'full_job_id': full['job_id'], 'include_job_id': states['include']['job_id'],
               'body_job_id': states['body']['job_id'], 'rejections': failures,
               'timeout_status': timeout_state['status'], 'timeout_container_removed': True,
               'recovery_status': recovered['status'], 'capability_download_hash_matches': True,
               'include': states['include']['output'], 'body': states['body']['output'],
               'limits': 'Real A service; no B deployed service called; Git fixture URL is local to this smoke run'}
    save(out / 'smoke-summary.json', summary)
    git_http.shutdown()
    git_http.server_close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
