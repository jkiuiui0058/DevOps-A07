"""B: edge-case regression checks for the A07 service contract.

Covers boundaries not exercised by test_api: validation matrix, endpoint/body limits,
artifact URI parsing, restart recovery of finished/interrupted jobs, the full B07
ERROR_REPORT field contract, and failure/idempotency semantics. Reuses the harness in
test_api rather than duplicating it; existing tests keep their original authorship.
"""
import copy
import json
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import test_api
from api import Store, digest
from worker import repair_report, save

request = test_api.request


class EdgeChecks(test_api.ServiceChecks):
    def post(self, path, body, token='token'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        req = Request(self.url + path, data=data, headers=headers)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_validation_matrix_rejects_malformed_requests(self):
        base = request()

        def rejected(mutate, message, allowed=None):
            value = copy.deepcopy(base)
            mutate(value)
            if allowed:
                self.store.allowed_repos.append(allowed)
            try:
                status, payload = self.post('/v1/jobs', value)
            finally:
                if allowed and allowed in self.store.allowed_repos:
                    self.store.allowed_repos.remove(allowed)
            self.assertEqual(status, 400, (message, payload))
            self.assertIn(message, payload['error'])

        rejected(lambda v: v.update(schema_version='2.0'), 'Unsupported schema_version/job_type')
        rejected(lambda v: v.update(extra=1), 'Expected schema_version, trace_id, job_type, input')
        rejected(lambda v: v.pop('trace_id'), 'Expected schema_version, trace_id, job_type, input')
        rejected(lambda v: v.update(trace_id='TRACE-1'), 'Invalid trace_id')
        rejected(lambda v: v['input']['repository'].update(url='https://evil.example/repo.git'),
                 'not in operator allowlist')
        rejected(lambda v: v['input']['repository'].update(url='https://u:p@example.com/repo.git'),
                 'without embedded credentials', allowed='https://u:p@example.com/repo.git')
        rejected(lambda v: v['input']['repository'].update(commit='b' * 40),
                 'Commit must be matching full SHA')
        rejected(lambda v: v['input'].update(commit='short'), 'Commit must be matching full SHA')
        rejected(lambda v: v['input'].update(defined_by='B07'), 'defined_by must be A07')
        rejected(lambda v: v['input']['environment'].update(project_root='/workspace/other'),
                 'Unsupported project_root/image')
        rejected(lambda v: v['input']['environment'].update(image='other-image'),
                 'Image is not in operator allowlist')
        rejected(lambda v: v['input']['build'].update(clean_command='make distclean'),
                 'Teaching profile supports make clean / make app')
        rejected(lambda v: v['input']['build'].update(build_command='make all'),
                 'Teaching profile supports make clean / make app')
        rejected(lambda v: v['input']['build'].update(verify_command=123), 'Invalid verify_command')
        rejected(lambda v: v['input']['build'].update(timeout_seconds=0), 'timeout_seconds must be 1..900')
        rejected(lambda v: v['input']['build'].update(timeout_seconds=901), 'timeout_seconds must be 1..900')
        rejected(lambda v: v['input']['build'].update(timeout_seconds=True), 'timeout_seconds must be 1..900')
        rejected(lambda v: v.update(job_type='INCREMENTAL_CHECK'), 'Invalid input fields')

        def bare_baseline(v):
            v['job_type'] = 'INCREMENTAL_CHECK'
            v['input'].update(base_commit='a' * 40, baseline={'commit': 'a' * 40})
        rejected(bare_baseline, 'baseline requires commit/configuration_id/actual_graph_uri/sha256')

        def bad_sha(v):
            v['job_type'] = 'INCREMENTAL_CHECK'
            v['input'].update(base_commit='a' * 40, baseline={
                'commit': 'a' * 40, 'configuration_id': 'test-config',
                'actual_graph_uri': 'artifact://pair07/job-' + '0' * 32 + '/cache.json',
                'sha256': 'xyz'})
        rejected(bad_sha, 'Invalid baseline SHA256')

    def test_endpoint_mismatch_and_body_limits(self):
        status, payload = self.post('/v1/full-check-jobs', {
            'schema_version': '1.0', 'trace_id': 'trace-x',
            'job_type': 'INCREMENTAL_CHECK', 'input': {}})
        self.assertEqual(status, 400)
        self.assertIn('Endpoint/job_type mismatch', payload['error'])

        for body in (b'', b'x' * 65537):
            status, payload = self.post('/v1/jobs', body)
            self.assertEqual(status, 400, payload)
            self.assertIn('Body size must be 1..65536', payload['error'])

        status, payload = self.post('/v1/not-a-route', request())
        self.assertEqual(status, 404)
        self.assertEqual(payload['error'], 'NOT_FOUND')

        status, payload = self.post('/v1/jobs', request(), token='')
        self.assertEqual(status, 401)
        self.assertEqual(payload['error'], 'UNAUTHORIZED')

    def test_artifact_uri_parsing_and_capability_prefix(self):
        job = self.wait(self.store.submit(request()))
        jid = job['job_id']
        self.assertRegex(jid, r'^job-[0-9a-f]{32}$')
        for uri in ('https://example.com/cache.json',
                    'artifact://pair07/not-a-job/cache.json',
                    'artifact://pair07/' + jid,
                    'artifact://pair07/' + jid + '/extra/cache.json'):
            with self.assertRaisesRegex(ValueError, 'Invalid artifact URI'):
                self.store.read_artifact(uri)
        with self.assertRaisesRegex(ValueError, 'ARTIFACT_NOT_READY'):
            self.store.read_artifact('artifact://pair07/job-' + '0' * 32 + '/cache.json')
        with self.assertRaisesRegex(ValueError, 'ARTIFACT_NOT_FOUND'):
            self.store.read_artifact('artifact://pair07/' + jid + '/state.json')
        with self.assertRaises(HTTPError) as caught:
            self.call('/read/wrong/pair07/' + jid + '/cache.json', token='')
        self.assertEqual(caught.exception.code, 401)

    def test_restart_marks_interrupted_failed_and_keeps_success_downloadable(self):
        job = self.wait(self.store.submit(request()))
        uri = job['output']['artifacts']['cache.json']['uri']
        expected = self.store.read_artifact(uri)

        interrupted = request()
        interrupted['input']['idempotency_key'] = 'interrupted'
        jid = 'job-' + 'f' * 32
        folder = self.root / jid
        save(folder / 'state.json', {
            **interrupted, 'job_id': jid, 'status': 'RUNNING',
            'request_hash': digest(json.dumps(interrupted, sort_keys=True).encode()),
            'execution': {'created_at': '2026-12-01T00:00:00+00:00'}, 'output': None, 'error': None})

        self.store.pool.shutdown(wait=True)
        recovered = Store(self.root, ['test-image'], ['https://example.com/repo.git'], self.runner)
        try:
            dead = json.loads((folder / 'state.json').read_text())
            self.assertEqual(dead['status'], 'FAILED')
            self.assertEqual(dead['error'], {'code': 'ANALYSIS_5001', 'message': 'SERVER_RESTARTED'})
            self.assertEqual(recovered.read_artifact(uri), expected)
            replayed = recovered.submit(interrupted)
            self.assertEqual(replayed['job_id'], jid)
            self.assertEqual(recovered.jobs[jid]['status'], 'FAILED')
            self.assertEqual(self.count, 1)
        finally:
            recovered.pool.shutdown()

    def test_report_contract_fields_and_unsupported_profiles(self):
        (self.root / 'Makefile').write_text(
            'app: main.o\nmain.o: main.c config.h\n\tcc -c main.c\nhelper.o: helper.c\n\tcc -c helper.c\n')
        req = request()
        req['job_type'] = 'INCREMENTAL_CHECK'
        report = repair_report(self.root, req, {
            'findings': [{'type': 'MISSING', 'target': 'helper.o', 'dependency': 'config.h'}]},
            'job-' + '2' * 32)
        self.assertEqual(set(report), {'schema_version', 'repository', 'configuration_id',
                                       'producer_job_id', 'findings'})
        self.assertEqual(report['schema_version'], '1.0')
        self.assertEqual(report['producer_job_id'], 'job-' + '2' * 32)
        self.assertEqual(report['configuration_id'], 'test-config')
        finding = report['findings'][0]
        self.assertEqual(set(finding), {'finding_id', 'commit', 'configuration_id', 'detector',
                                        'position', 'type', 'target', 'dependency'})
        self.assertEqual(finding['finding_id'], 'finding-1')
        self.assertEqual(finding['detector'], 'ECHECKER')
        self.assertEqual(finding['commit'], 'a' * 40)
        self.assertEqual(finding['position'], {
            'file': 'Makefile', 'line': 4, 'declaration': 'helper.o: helper.c'})

        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED'):
            repair_report(self.root, req, {
                'findings': [{'type': 'MISSING', 'target': 'ghost.o', 'dependency': 'x.h'}]},
                'job-' + '3' * 32)
        (self.root / 'Makefile').write_text('main.o: main.c\nmain.o: main.c config.h\n')
        with self.assertRaisesRegex(ValueError, 'UNSUPPORTED'):
            repair_report(self.root, req, {
                'findings': [{'type': 'MISSING', 'target': 'main.o', 'dependency': 'config.h'}]},
                'job-' + '4' * 32)

    def test_failed_job_is_idempotent_and_needs_new_key_to_retry(self):
        req = request()
        req['input']['configuration_id'] = 'fail'
        first = self.wait(self.store.submit(req))
        self.assertEqual(first['status'], 'TIMED_OUT')
        self.assertEqual(self.count, 1)
        self.assertEqual(self.store.submit(req)['job_id'], first['job_id'])
        self.assertEqual(self.count, 1)
        retry = copy.deepcopy(req)
        retry['input']['idempotency_key'] = 'retry'
        retry['input']['configuration_id'] = 'test-config'
        self.assertEqual(self.wait(self.store.submit(retry))['status'], 'SUCCEEDED')
        self.assertEqual(self.count, 2)


# Reuse the harness but not the inherited test methods: those already run under test_api.
for _inherited in ('test_async_idempotency_and_conflict', 'test_artifact_hash_auth_and_traversal',
                   'test_stale_and_changed_baselines_rejected_before_work',
                   'test_timeout_isolation_and_restart',
                   'test_report_contains_current_commit_and_real_rule_position'):
    setattr(EdgeChecks, _inherited, None)


if __name__ == '__main__':
    unittest.main()
