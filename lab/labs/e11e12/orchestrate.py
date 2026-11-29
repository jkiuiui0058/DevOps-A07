"""E12 operator CLI: DRAFT -> full -> incremental -> REPAIR -> independent recheck.

Run on the A07 Docker host. Credentials are read from environment, never requests/logs.
"""
import argparse
import base64
import copy
import hashlib
import json
import os
from pathlib import Path
import ssl
import time
import urllib.error
import urllib.request
import uuid

from api import Store, checked_command
from worker import save


class Client:
    def __init__(self, base, headers=None, ca_file=None):
        self.base, self.headers = base.rstrip('/'), headers or {}
        self.context = ssl.create_default_context(cafile=ca_file)

    def call(self, path, payload=None, *, headers=None):
        request = urllib.request.Request(self.base + path,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={**self.headers, **(headers or {}), 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=45, context=self.context) as response:
                return response.read(), dict(response.headers)
        except urllib.error.HTTPError as exc:
            # Do not log URLs: an artifact reader may use a private capability prefix.
            raise ValueError('HTTP_' + str(exc.code) + ': ' + exc.read(4096).decode(errors='replace')) from exc

    def json(self, path, payload=None, *, headers=None):
        return json.loads(self.call(path, payload, headers=headers)[0])

    def job(self, endpoint, payload, folder, timeout=1200, headers=None):
        folder.mkdir(parents=True, exist_ok=False)
        save(folder / 'request.json', payload)
        job = self.json(endpoint, payload, headers=headers)
        save(folder / 'submit.json', job)
        deadline = time.monotonic() + timeout
        while job['status'] in {'QUEUED', 'RUNNING'}:
            if time.monotonic() >= deadline:
                raise TimeoutError('Client polling budget exhausted; remote job state must still be checked')
            time.sleep(1)
            job = self.json('/v1/jobs/' + job['job_id'])
            save(folder / 'state.json', job)
        save(folder / 'state.json', job)
        if job['status'] != 'SUCCEEDED':
            raise ValueError('UPSTREAM_' + job['status'] + ': ' + str(job.get('error')))
        if job.get('trace_id') != payload['trace_id']:
            raise ValueError('TRACE_MISMATCH')
        return job


def fetch_artifact(client, metadata, destination):
    uri = metadata['uri']
    if not uri.startswith('artifact://pair07/'):
        raise ValueError('Unsupported artifact URI')
    raw, headers = client.call('/v1/artifacts/' + uri[len('artifact://'):])
    sha = hashlib.sha256(raw).hexdigest()
    if sha != metadata['sha256'] or headers.get('X-Artifact-Sha256', sha) != sha:
        raise ValueError('ARTIFACT_HASH_MISMATCH')
    destination.write_bytes(raw)
    return json.loads(raw) if destination.suffix == '.json' else raw


def run(config, out, a, draft, repair):
    out.mkdir(parents=True, exist_ok=False)
    trace = 'trace-' + uuid.uuid4().hex
    result = {'status': 'RUNNING', 'trace_id': trace, 'stages': []}
    save(out / 'config.json', config)  # Config has no credentials or private reader address.
    try:
        repository = config['repository']
        target = repository['commit']
        llm_headers = {h: os.environ.get(e, '') for h, e in (
            ('X-LLM-Api-Url', 'LLM_API_URL'), ('X-LLM-Api-Key', 'LLM_API_KEY'), ('X-LLM-Model', 'LLM_MODEL'))}
        if not all(llm_headers.values()):
            raise ValueError('DRAFT requires LLM_API_URL, LLM_API_KEY, LLM_MODEL')
        draft_request = {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'DRAFT', 'input': {
            'repository': repository, 'build': {'command': 'make app', 'workdir': '/workspace/project'},
            'verify': {'command': config['verify_command'], 'expected_output': config['expected_output']},
            'max_iterations': 3, 'time_limit': 900, 'idempotency_key': trace + '-draft'}}
        d = draft.job('/v1/dockerfile-jobs', draft_request, out / 'draft', headers=llm_headers)
        dockerfile = d['output']['dockerfile']
        (out / 'Dockerfile.draft').write_text(dockerfile, encoding='utf-8')
        result['stages'].append({'name': 'draft', 'job_id': d['job_id']})
        # DRAFT image exists on B's daemon. Build its returned Dockerfile locally, then
        # add analysis tools in a derived image; never pretend the remote tag is local.
        workspace = out / 'environment-source'
        checked_command(['git', 'clone', '--no-checkout', '--', repository['url'], str(workspace)],
                        out, os.environ.copy(), 300, out / 'environment.log')
        checked_command(['git', '-C', str(workspace), 'checkout', '--detach', target],
                        out, os.environ.copy(), 60, out / 'environment.log')
        base_image = 'a07-e12-241098114:' + trace + '-draft'
        draft_file = workspace / 'Dockerfile.e12-draft'
        draft_file.write_text(dockerfile, encoding='utf-8')
        checked_command(['docker', 'build', '-f', str(draft_file), '-t', base_image, str(workspace)],
                        out, os.environ.copy(), 900, out / 'environment.log')
        analysis = workspace / 'Dockerfile.e12-analysis'
        analysis.write_text('FROM ' + base_image + '\nUSER root\n'
                            'RUN apt-get update && apt-get install -y --no-install-recommends '
                            'python3 git gcc make libc6-dev strace && rm -rf /var/lib/apt/lists/*\n')
        image = 'a07-e12-241098114:' + trace + '-analysis'
        checked_command(['docker', 'build', '-f', str(analysis), '-t', image, str(workspace)],
                        out, os.environ.copy(), 900, out / 'environment.log')
        save(out / 'environment.json', {'draft_job_id': d['job_id'], 'draft_image_ref': d['output'].get('image_ref'),
                                       'local_draft_image': base_image, 'analysis_image': image,
                                       'dockerfile_sha256': hashlib.sha256(dockerfile.encode()).hexdigest()})
        common = {'repository': repository, 'environment': {'image': image, 'project_root': '/workspace/project'},
                  'build': {'clean_command': 'make clean', 'build_command': 'make app',
                            'verify_command': config['verify_command'], 'timeout_seconds': 120},
                  'configuration_id': config['configuration_id'], 'commit': target, 'defined_by': 'A07'}
        base_input = copy.deepcopy(common)
        base_input['commit'] = base_input['repository']['commit'] = config['base_commit']
        base_input['idempotency_key'] = trace + '-full'
        f = a.job('/v1/full-check-jobs', {'schema_version': '1.0', 'trace_id': trace,
                   'job_type': 'FULL_CHECK', 'input': base_input}, out / 'full')
        result['stages'].append({'name': 'full-check', 'job_id': f['job_id']})
        common.update(base_commit=config['base_commit'], baseline={
            'commit': config['base_commit'], 'configuration_id': config['configuration_id'],
            'actual_graph_uri': f['output']['artifacts']['cache.json']['uri'],
            'sha256': f['output']['artifacts']['cache.json']['sha256']}, idempotency_key=trace + '-incremental')
        inc = a.job('/v1/incremental-check-jobs', {'schema_version': '1.0', 'trace_id': trace,
                    'job_type': 'INCREMENTAL_CHECK', 'input': common}, out / 'incremental')
        result['stages'].append({'name': 'incremental-check', 'job_id': inc['job_id']})
        metadata = inc['output']['artifacts']['report.json']
        report = fetch_artifact(a, metadata, out / 'report.json')
        if report['repository'] != repository or report['producer_job_id'] != inc['job_id']:
            raise ValueError('STALE_REPORT')
        repair_request = {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'REPAIR', 'input': {
            'repository': repository, 'commit': target, 'md_report_uri': metadata['uri'],
            'md_report_sha256': metadata['sha256'], 'makefile': 'Makefile',
            'env': {'build': 'make app', 'verify': config['verify_command'],
                    'verify_expected_output': config['expected_output']},
            'recheck': config['recheck'], 'time_limit': 600, 'idempotency_key': trace + '-repair'}}
        r = repair.job('/v1/repair-jobs', repair_request, out / 'repair')
        if not r['output'].get('accepted') or not r['output'].get('git_patch'):
            raise ValueError('REPAIR_NOT_ACCEPTED')
        result['stages'].append({'name': 'repair', 'job_id': r['job_id']})
        recheck_folder = out / ('job-' + uuid.uuid4().hex)
        recheck_folder.mkdir()
        recheck_input = copy.deepcopy(base_input)
        recheck_input.update(repository=repository, commit=target)
        request = {'schema_version': '1.0', 'trace_id': trace, 'job_type': 'FULL_CHECK', 'input': recheck_input}
        save(recheck_folder / 'request.json', request)
        (recheck_folder / 'candidate.patch').write_text(r['output']['git_patch'], encoding='utf-8')
        store = Store(out / 'recheck-state', [image], [repository['url']])
        try:
            checked = store.run_job(recheck_folder, {**request, 'job_id': recheck_folder.name})
        finally:
            store.pool.shutdown()
        final = json.loads((recheck_folder / 'evidence/report.json').read_text())
        if any(item['type'] == 'MISSING' for item in final['findings']):
            raise ValueError('RECHECK_MD_REMAINS')
        save(out / 'recheck.json', checked)
        result['stages'].append({'name': 'recheck', 'missing_remaining': 0,
                                'patch_sha256': checked['patch_sha256']})
        result['status'] = 'SUCCEEDED'
    except Exception as exc:
        result.update(status='FAILED', error={'message': str(exc)})
    save(out / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--a-url', required=True)
    parser.add_argument('--draft-url', required=True)
    parser.add_argument('--repair-url', required=True)
    parser.add_argument('--ca-file')
    args = parser.parse_args()
    auth = base64.b64encode((os.environ['B07_USER'] + ':' + os.environ['B07_PASSWORD']).encode()).decode()
    a = Client(args.a_url, {'Authorization': 'Bearer ' + os.environ['A07_API_TOKEN']}, args.ca_file)
    b_headers = {'Authorization': 'Basic ' + auth}
    result = run(json.loads(args.config.read_text()), args.out.resolve(), a,
                 Client(args.draft_url, b_headers, args.ca_file), Client(args.repair_url, b_headers, args.ca_file))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['status'] == 'SUCCEEDED' else 1)


if __name__ == '__main__':
    main()
