"""Runnable contract/HTTP checks, with deterministic runner instead of Docker."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import types
from http.server import ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from api import Store, digest, handler, validate
from worker import detect, repair_report, save


def request():
    return {'schema_version': '1.0', 'trace_id': 'trace-test', 'job_type': 'FULL_CHECK', 'input': {
        'repository': {'url': 'https://example.com/repo.git', 'commit': 'a' * 40},
        'environment': {'image': 'test-image', 'project_root': '/workspace/project'},
        'build': {'clean_command': 'make clean', 'build_command': 'make app'},
        'commit': 'a' * 40, 'configuration_id': 'test-config', 'defined_by': 'A07', 'idempotency_key': 'one'}}


class WorkerChecks(unittest.TestCase):
    def test_optional_verification(self):
        for job_type, verify in [('INCREMENTAL_CHECK', None), ('INCREMENTAL_CHECK', False),
                                 ('INCREMENTAL_CHECK', True), ('FULL_CHECK', None)]:
            with self.subTest(job_type=job_type, verify=verify), tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                (work / 'repo').mkdir()
                (work / 'repo/Makefile').write_text('app: main.o\n')
                req = request()
                req['job_type'] = job_type
                req['input']['base_commit'] = 'a' * 40
                if verify is not None:
                    req['input']['verify'] = verify
                old = {'commit': 'a' * 40, 'configuration_id': 'test-config',
                       'repository_url': req['input']['repository']['url']}
                save(work / 'request.json', req)
                save(work / 'baseline.json', old)
                current = {'actual': {}, 'declared': {}, 'findings': [], 'reused': [],
                           'refreshed': [], 'added': [], 'resolved': []}
                scan = Mock(return_value=current)
                def full_check(project, evidence, *args):
                    save(evidence / 'actual-graph.json', [])
                    save(evidence / 'declared-graph.json', [])
                    return {'status': 'SUCCEEDED', 'findings': []}
                full = Mock(side_effect=full_check)
                modules = {'lab': types.SimpleNamespace(scan=scan),
                           'e11_a': types.SimpleNamespace(project_graph=lambda edges, targets: {}, findings=lambda f: f),
                           'buildchecker': types.ModuleType('buildchecker'),
                           'buildchecker.fullcheck': types.SimpleNamespace(full_check=full)}
                with patch.dict('sys.modules', modules):
                    result = detect(work)
                scan.assert_called_once()
                self.assertEqual(full.call_count, int(job_type == 'FULL_CHECK' or verify is True))
                comparison = json.loads((work / 'evidence/comparison.json').read_text())
                self.assertEqual(comparison, result['comparison'])
                if not full.called:
                    self.assertEqual(comparison['status'], 'SKIPPED')
                    self.assertIsNone(comparison['actual_equal'])
                for name in ('report.json', 'cache.json', 'comparison.json'):
                    self.assertTrue((work / 'evidence' / name).is_file())

    def test_verify_validation(self):
        req = request()
        for value in (False, True, 0, 1, 'true', None):
            req['input']['verify'] = value
            with self.assertRaises(ValueError):
                validate(req, [req['input']['repository']['url']], ['test-image'])
        req['job_type'] = 'INCREMENTAL_CHECK'
        req['input'].update(base_commit='a' * 40, baseline={
            'commit': 'a' * 40, 'configuration_id': 'test-config',
            'actual_graph_uri': 'artifact://pair07/example/cache.json', 'sha256': '0' * 64})
        for value in (False, True):
            req['input']['verify'] = value
            validate(req, [req['input']['repository']['url']], ['test-image'])
        for value in (0, 1, 'true', None):
            req['input']['verify'] = value
            with self.assertRaisesRegex(ValueError, 'verify must be a boolean'):
                validate(req, [req['input']['repository']['url']], ['test-image'])


class ServiceChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.count = 0
        self.store = Store(self.root, ['test-image'], ['https://example.com/repo.git'], self.runner)
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), handler(self.store, 'token', 'reader'))
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:' + str(self.http.server_port)

    def tearDown(self):
        self.http.shutdown()
        self.http.server_close()
        self.store.pool.shutdown()
        self.temp.cleanup()

    def runner(self, folder, state):
        self.count += 1
        if state['input']['configuration_id'] == 'fail':
            raise TimeoutError('controlled timeout')
        cache = {'commit': state['input']['commit'], 'configuration_id': 'test-config',
                 'repository_url': 'https://example.com/repo.git'}
        save(folder / 'evidence/cache.json', cache)
        raw = (folder / 'evidence/cache.json').read_bytes()
        return {'artifacts': {'cache.json': {'uri': f'artifact://pair07/{state["job_id"]}/cache.json',
                                           'sha256': digest(raw)}}}

    def call(self, path, value=None, token='token'):
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        req = Request(self.url + path, data=json.dumps(value).encode() if value is not None else None,
                      headers=headers)
        with urlopen(req, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)

    def wait(self, job):
        for _ in range(100):
            state = json.loads(self.call('/v1/jobs/' + job['job_id'])[1])
            if state['status'] not in {'QUEUED', 'RUNNING'}:
                return state
            time.sleep(0.01)
        self.fail('worker did not finish')

    def test_async_idempotency_and_conflict(self):
        req = request()
        status, raw, _ = self.call('/v1/full-check-jobs', req)
        self.assertEqual(status, 202)
        job = json.loads(raw)
        self.assertNotIn('request_hash', job)
        self.assertEqual(self.wait(job)['status'], 'SUCCEEDED')
        repeated = json.loads(self.call('/v1/jobs', req)[1])
        self.assertEqual(repeated['job_id'], job['job_id'])
        changed = copy.deepcopy(req)
        changed['input']['commit'] = changed['input']['repository']['commit'] = 'b' * 40
        with self.assertRaises(HTTPError) as caught:
            self.call('/v1/jobs', changed)
        self.assertEqual(caught.exception.code, 409)
        self.assertEqual(self.count, 1)

    def test_artifact_hash_auth_and_traversal(self):
        job = self.wait(json.loads(self.call('/v1/jobs', request())[1]))
        path = '/v1/artifacts/pair07/' + job['job_id'] + '/cache.json'
        _, raw, headers = self.call(path)
        self.assertEqual(headers['X-Artifact-Sha256'], digest(raw))
        self.assertEqual(self.call('/read/reader/pair07/' + job['job_id'] + '/cache.json', token='')[1], raw)
        for bad in (path, '/v1/jobs/' + job['job_id']):
            with self.assertRaises(HTTPError) as caught:
                self.call(bad, token='bad')
            self.assertEqual(caught.exception.code, 401)
        for bad in ('/v1/artifacts/pair08/' + job['job_id'] + '/cache.json',
                    '/read/reader/pair07/' + job['job_id'] + '/%2e%2e%2fstate.json'):
            with self.assertRaises(HTTPError):
                self.call(bad)

    def test_stale_and_changed_baselines_rejected_before_work(self):
        job = self.wait(self.store.submit(request()))
        artifact = job['output']['artifacts']['cache.json']
        req = request()
        req['job_type'] = 'INCREMENTAL_CHECK'
        req['input'].update(base_commit='a' * 40, idempotency_key='inc', baseline={
            'commit': 'a' * 40, 'configuration_id': 'test-config',
            'actual_graph_uri': artifact['uri'], 'sha256': '0' * 64})
        with self.assertRaisesRegex(ValueError, 'ARTIFACT_HASH_MISMATCH'):
            self.store.submit(req)
        req['input']['baseline']['sha256'] = artifact['sha256']
        req['input']['baseline']['commit'] = req['input']['base_commit'] = 'b' * 40
        with self.assertRaisesRegex(ValueError, 'STALE_REPORT'):
            self.store.submit(req)
        self.assertEqual(self.count, 1)

    def test_timeout_isolation_and_restart(self):
        req = request()
        req['input']['configuration_id'] = 'fail'
        self.assertEqual(self.wait(self.store.submit(req))['status'], 'TIMED_OUT')
        req = request()
        req['input']['idempotency_key'] = 'good'
        good = self.wait(self.store.submit(req))
        self.assertEqual(good['status'], 'SUCCEEDED')
        self.store.pool.shutdown()
        recovered = Store(self.root, ['test-image'], ['https://example.com/repo.git'], self.runner)
        try:
            self.assertEqual(recovered.submit(req)['job_id'], good['job_id'])
        finally:
            recovered.pool.shutdown()

    def test_report_contains_current_commit_and_real_rule_position(self):
        (self.root / 'Makefile').write_text('app: main.o\nmain.o: main.c unused.h\n\tcc -c main.c\n')
        current = {'findings': [{'type': 'MISSING', 'target': 'main.o', 'dependency': 'config.h'}]}
        report = repair_report(self.root, request(), current, 'job-' + '1' * 32)
        self.assertEqual(report['repository']['commit'], 'a' * 40)
        self.assertEqual(report['findings'][0]['position'], {
            'file': 'Makefile', 'line': 2, 'declaration': 'main.o: main.c unused.h'})
        self.assertEqual(report['findings'][0]['detector'], 'BUILDCHECKER')
        self.assertNotIn('evidence', report['findings'][0])


if __name__ == '__main__':
    unittest.main()
