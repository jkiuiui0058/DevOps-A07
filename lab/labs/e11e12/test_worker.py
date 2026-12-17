"""Real worker regression checks: python -m unittest discover -s lab/labs/e11e12 -p test_worker.py -v."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for directory in (HERE, HERE.parent / 'e8e10',
                  HERE.parent / 'e8e10/environment/services/buildchecker',
                  ROOT / 'A-buildchecker/services/buildchecker'):
    sys.path.insert(0, str(directory))


class WorkerIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not sys.platform.startswith('linux'):
            raise unittest.SkipTest('requires Linux strace/gcc')
        missing = [name for name in ('git', 'make', 'gcc', 'strace', 'sh')
                   if not shutil.which(name)]
        if missing:
            raise unittest.SkipTest('missing tools: ' + ', '.join(missing))
        probe = subprocess.run(['strace', '-o', '/dev/null', 'true'],
                               capture_output=True, text=True, timeout=10)
        if probe.returncode:
            raise AssertionError('strace probe failed: ' + probe.stderr.strip())
        from buildchecker.fullcheck import full_check
        from e11_a import project_graph, findings
        from worker import detect, save
        cls.full_check = staticmethod(full_check)
        cls.project_graph = staticmethod(project_graph)
        cls.findings = staticmethod(findings)
        cls.detect = staticmethod(detect)
        cls.save = staticmethod(save)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'source'
        self.repo.mkdir()
        self.targets = ['entry_unit.o', 'math_unit.o', 'spare_unit.o']
        files = {
            'entry_unit.c': '#include "shared.h"\nint math(void);\nint main(void){return math()-VALUE;}\n',
            'math_unit.c': '#include "shared.h"\nint math(void){return VALUE;}\n',
            'spare_unit.c': 'int spare(void){return 0;}\n',
            'shared.h': '#define VALUE 7\n',
            'existing.h': '#define EXTRA 0\n',
            '.gitignore': '*.o\napp\n',
        }
        rules = ['app: ' + ' '.join(self.targets),
                 '\tgcc ' + ' '.join(self.targets) + ' -o app']
        for target in self.targets:
            source = target.replace('.o', '.c')
            rules += [f'{target}: {source} existing.h', f'\tgcc -O0 -c {source} -o {target}']
        rules += ['.PHONY: clean', 'clean:', '\trm -f app ' + ' '.join(self.targets)]
        files['Makefile'] = '\n'.join(rules) + '\n'
        for name, text in files.items():
            (self.repo / name).write_text(text)
        self.git('init')
        self.git('config', 'user.name', 'WorkerTest')
        self.git('config', 'user.email', 'worker-test@localhost')
        self.base_commit = self.commit('baseline')
        self.base_work = self.work('baseline', 'FULL_CHECK')
        self.detect(self.base_work)
        self.baseline = self.load(self.base_work / 'evidence/cache.json')

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-m', message)
        return self.git('rev-parse', 'HEAD')

    @staticmethod
    def load(path):
        return json.loads(path.read_text())

    def work(self, name, kind, verify=False):
        work = self.root / name
        work.mkdir()
        shutil.copytree(self.repo, work / 'repo')
        self.save(work / 'request.json', {
            'job_type': kind,
            'input': {'repository': {'url': 'https://example.invalid/worker.git'},
                      'commit': self.git('rev-parse', 'HEAD'),
                      'base_commit': self.base_commit, 'configuration_id': 'gcc-O0',
                      'verify': verify,
                      'build': {'clean_command': 'make clean',
                                'build_command': 'make app', 'timeout_seconds': 60}}})
        if kind == 'INCREMENTAL_CHECK':
            self.save(work / 'baseline.json', self.baseline)
        return work

    def assert_artifacts(self, work, reference):
        cache = self.load(work / 'evidence/cache.json')
        report = self.load(work / 'evidence/report.json')
        for key, filename in [('actual', 'actual-graph.json'), ('declared', 'declared-graph.json')]:
            graph = self.project_graph(self.load(reference / filename), self.targets)
            self.assertEqual(set(cache[key]), set(self.targets))
            self.assertEqual(cache[key], graph)
        expected = self.findings(self.load(reference / 'findings.json')['findings'])
        self.assertEqual(self.findings(cache['findings']), expected)
        self.assertEqual(self.findings(report['findings']), expected)
        self.assertEqual(cache['commit'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(cache['configuration_id'], 'gcc-O0')
        self.assertEqual(cache['repository_url'], 'https://example.invalid/worker.git')
        self.assertEqual(report['schema_version'], '1.0')
        self.assertEqual(report['producer_job_id'], work.name)
        request = self.load(work / 'request.json')
        self.assertEqual(report['repository'], request['input']['repository'])
        self.assertEqual(report['configuration_id'], 'gcc-O0')
        lines = (work / 'repo/Makefile').read_text().splitlines()
        for finding in report['findings']:
            self.assertEqual(finding['commit'], cache['commit'])
            self.assertEqual(finding['configuration_id'], 'gcc-O0')
            self.assertEqual(finding['detector'], 'ECHECKER' if request['job_type'] == 'INCREMENTAL_CHECK' else 'BUILDCHECKER')
            position = finding['position']
            self.assertEqual(position['file'], 'Makefile')
            self.assertEqual(lines[position['line'] - 1].strip(), position['declaration'])
            self.assertTrue(position['declaration'].startswith(finding['target'] + ':'))
        return cache

    def test_full_baseline_matches_strace_for_all_targets(self):
        cache = self.assert_artifacts(self.base_work, self.base_work / 'evidence/full')
        self.assertEqual(set(cache['refreshed']), set(self.targets))
        self.assertEqual(cache['reused'], [])
        self.assertEqual(cache['actual']['entry_unit.o'], ['entry_unit.c', 'shared.h'])

    def test_incremental_without_full_check(self):
        for changed in (False, True):
            with self.subTest(new_include=changed):
                if changed:
                    source = self.repo / 'spare_unit.c'
                    source.write_text('#include "existing.h"\n' + source.read_text())
                    self.commit('reference an already present header')
                work = self.work('incremental-' + str(changed), 'INCREMENTAL_CHECK')
                reference = self.root / ('oracle-' + str(changed))
                result = self.full_check(self.repo, reference, 'make clean', 'make app', 60)
                self.assertEqual(result['status'], 'SUCCEEDED', result)
                with patch('buildchecker.fullcheck.full_check',
                           side_effect=AssertionError('ordinary incremental must not run full_check')) as full:
                    self.detect(work)
                    full.assert_not_called()
                cache = self.assert_artifacts(work, reference)
                self.assertEqual(set(cache['reused']) | set(cache['refreshed']), set(self.targets))
                self.assertFalse(set(cache['reused']) & set(cache['refreshed']))
                if changed:
                    self.assertIn('spare_unit.o', cache['refreshed'])
                    self.assertIn('existing.h', cache['actual']['spare_unit.o'])
                    self.assertIn(['REDUNDANT', 'spare_unit.o', 'existing.h'], cache['resolved'])
                else:
                    self.assertEqual(set(cache['reused']), set(self.targets))
                    self.assertEqual(cache['refreshed'], [])

    def test_explicit_verify_runs_full_comparison(self):
        source = self.repo / 'spare_unit.c'
        source.write_text('#include "existing.h"\n' + source.read_text())
        self.commit('verify new reference')
        work = self.work('verified', 'INCREMENTAL_CHECK', verify=True)
        with patch('buildchecker.fullcheck.full_check', wraps=self.full_check) as full:
            result = self.detect(work)
            full.assert_called_once()
        self.assert_artifacts(work, work / 'evidence/full')
        expected = {'actual_equal': True, 'declared_equal': True, 'findings_equal': True}
        self.assertEqual(result['comparison'], expected)
        self.assertEqual(self.load(work / 'evidence/comparison.json'), expected)


if __name__ == '__main__':
    unittest.main()
