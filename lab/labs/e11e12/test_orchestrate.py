"""Test the five-stage wiring with controlled clients; real-service evidence is separate."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from orchestrate import run
from worker import save


class WiringCheck(unittest.TestCase):
    def test_current_report_consumed_and_rejected_repair_stops_pipeline(self):
        for accepted in (True, False):
            with self.subTest(accepted=accepted), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                config = {'repository': {'url': 'https://example.com/project.git', 'commit': 'b' * 40},
                          'base_commit': 'a' * 40, 'configuration_id': 'test',
                          'verify_command': './app', 'expected_output': '1', 'recheck': {}}
                seen = {}

                class A:
                    def job(self, endpoint, payload, folder):
                        seen[payload['job_type']] = payload
                        if payload['job_type'] == 'FULL_CHECK':
                            return {'job_id': 'job-base', 'output': {'artifacts': {'cache.json': {
                                'uri': 'artifact://pair07/job-base/cache.json', 'sha256': 'c' * 64}}}}
                        report = {'schema_version': '1.0', 'repository': config['repository'],
                                  'configuration_id': 'test', 'producer_job_id': 'job-current', 'findings': []}
                        self.raw = json.dumps(report).encode()
                        return {'job_id': 'job-current', 'output': {'artifacts': {'report.json': {
                            'uri': 'artifact://pair07/job-current/report.json',
                            'sha256': hashlib.sha256(self.raw).hexdigest()}}}}

                    def call(self, path):
                        return self.raw, {'X-Artifact-Sha256': hashlib.sha256(self.raw).hexdigest()}

                class Draft:
                    def job(self, endpoint, payload, folder, headers):
                        seen['DRAFT'] = payload
                        return {'job_id': 'job-draft', 'output': {'dockerfile': 'FROM debian:stable-slim\n'}}

                class Repair:
                    def job(self, endpoint, payload, folder):
                        seen['REPAIR'] = payload
                        return {'job_id': 'job-repair', 'output': {'accepted': accepted, 'git_patch': 'real-test-patch'}}

                def command(args, cwd, env, timeout, log):
                    if args[:2] == ['git', 'clone']:
                        Path(args[-1]).mkdir()

                def recheck(store, folder, state):
                    self.assertEqual((folder / 'candidate.patch').read_text(), 'real-test-patch')
                    self.assertEqual(state['input']['commit'], config['repository']['commit'])
                    save(folder / 'evidence/report.json', {'findings': [{'type': 'REDUNDANT'}]})
                    return {'patch_sha256': hashlib.sha256(b'real-test-patch').hexdigest()}

                with patch.dict('os.environ', {'LLM_API_URL': 'https://example.com/llm',
                                               'LLM_API_KEY': 'unit-test-only', 'LLM_MODEL': 'test'}), \
                     patch('orchestrate.checked_command', side_effect=command), \
                     patch('orchestrate.Store.run_job', new=recheck):
                    a = A()
                    result = run(config, root / 'run', a, Draft(), Repair())
                self.assertEqual(result['status'], 'SUCCEEDED' if accepted else 'FAILED')
                req = seen['REPAIR']['input']
                self.assertEqual(req['md_report_uri'], 'artifact://pair07/job-current/report.json')
                self.assertEqual(req['md_report_sha256'], hashlib.sha256(a.raw).hexdigest())
                traces = {v['trace_id'] for v in seen.values()}
                self.assertEqual(len(traces), 1)
                self.assertEqual(len(result['stages']), 5 if accepted else 3)


if __name__ == '__main__':
    unittest.main()
