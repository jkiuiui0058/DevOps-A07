"""Target-cache contract tests (stdlib; Linux: python3 test_targets.py).

--discovery runs only the three dynamically named targets / MD-RD check.
--benchmark measures 10/50/100 targets, three independent hot/cold scans each.
Failures against a fixed-target or whole-project cache are intentional.
"""
import argparse
import shutil
import statistics
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from lab import scan


def run(p, *command):
    result = subprocess.run(command, cwd=p, text=True, capture_output=True,
                            timeout=120)
    if result.returncode:
        raise RuntimeError(f'{command!r}\n{result.stdout}{result.stderr}')
    return result.stdout


def commit(p):
    run(p, 'git', 'add', '.')
    run(p, 'git', '-c', 'user.name=TargetTests', '-c',
        'user.email=target-tests@localhost', 'commit', '-m', 'test state')


def makefile(p, names, declared=None, flags='-O0'):
    declared = declared or {}
    objects = ' '.join(name + '.o' for name in names)
    lines = [f'CFLAGS = {flags}', f'app: {objects}',
             f'\tgcc {objects} -o app']
    for name in names:
        deps = ' '.join([name + '.c', *declared.get(name, [])])
        lines += [f'{name}.o: {deps}',
                  f'\tgcc $(CFLAGS) -c {name}.c -o {name}.o']
    lines += ['.PHONY: clean', 'clean:', '\trm -f *.o app']
    (p / 'Makefile').write_text('\n'.join(lines) + '\n')


def source(p, name, main=False, prefix=''):
    body = 'int main(void){return 0;}\n' if main else (
        f'int {name}(void){{return 0;}}\n')
    (p / (name + '.c')).write_text(prefix + body)


def project(p, names):
    run(p, 'git', 'init', '-q')
    (p / '.gitignore').write_text('*.o\napp\n')
    for index, name in enumerate(names):
        source(p, name, main=index == 0)
    (p / 'shared.h').write_text('#define SHARED 1\n')
    (p / 'extra.h').write_text('#define EXTRA 1\n')
    (p / 'unused.h').write_text('/* deliberately unused */\n')
    makefile(p, names)
    commit(p)
    build(p)


def build(p):
    run(p, 'make', 'clean')
    run(p, 'make', 'app')


def findings(report):
    return {(f['type'], f['target'], f['dependency'])
            for f in report['findings']}


class TargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='target-cache-')
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        self.names = ['entrypoint', 'worker_blue', 'worker_green']
        project(self.p, self.names)

    def check(self, old, refreshed, reused):
        build(self.p)
        hot = scan(self.p, old)
        cold = scan(self.p)
        for field in ('actual', 'declared'):
            self.assertEqual(hot[field], cold[field], field)
        self.assertEqual(findings(hot), findings(cold))
        self.assertEqual(set(hot['refreshed']), set(refreshed))
        self.assertEqual(set(hot['reused']), set(reused))
        self.assertEqual(len(hot['refreshed']), len(set(refreshed)))
        self.assertEqual(len(hot['reused']), len(set(reused)))
        before = findings(old)
        after = findings(hot)
        self.assertEqual(hot['added'], [list(x) for x in sorted(after - before)])
        self.assertEqual(hot['resolved'], [list(x) for x in sorted(before - after)])
        return hot

    def objects(self, names=None):
        return [n + '.o' for n in (self.names if names is None else names)]

    def test_discovery(self):
        source(self.p, self.names[0], main=True, prefix='#include "shared.h"\n')
        makefile(self.p, self.names, {self.names[1]: ['unused.h']})
        commit(self.p)
        build(self.p)
        report = scan(self.p)
        self.assertEqual(report['actual'], {
            'entrypoint.o': ['entrypoint.c', 'shared.h'],
            'worker_blue.o': ['worker_blue.c'],
            'worker_green.o': ['worker_green.c'],
        })
        self.assertEqual(report['declared'], {
            'entrypoint.o': ['entrypoint.c'],
            'worker_blue.o': ['unused.h', 'worker_blue.c'],
            'worker_green.o': ['worker_green.c'],
        })
        self.assertEqual(findings(report), {
            ('MISSING', 'entrypoint.o', 'shared.h'),
            ('REDUNDANT', 'worker_blue.o', 'unused.h'),
        })
        self.assertEqual(set(report['refreshed']), set(self.objects()))
        self.assertEqual(report['reused'], [])

    def test_unchanged_and_ordinary_code(self):
        old = scan(self.p)
        self.check(old, [], self.objects())
        source(self.p, self.names[1], prefix='/* ordinary code edit */\n')
        f = self.p / 'worker_blue.c'
        f.write_text(f.read_text().replace('return 0;', 'return 7;'))
        commit(self.p)
        self.check(old, [], self.objects())

    def test_directive_add_and_remove_existing_header(self):
        old = scan(self.p)
        source(self.p, self.names[1], prefix='#include "extra.h"\n')
        commit(self.p)
        hot = self.check(old, ['worker_blue.o'], ['entrypoint.o', 'worker_green.o'])
        self.assertIn(['MISSING', 'worker_blue.o', 'extra.h'], hot['added'])
        source(self.p, self.names[1])
        commit(self.p)
        hot = self.check(hot, ['worker_blue.o'], ['entrypoint.o', 'worker_green.o'])
        self.assertIn(['MISSING', 'worker_blue.o', 'extra.h'], hot['resolved'])

    def test_shared_header_directives_and_body(self):
        for name in self.names[1:]:
            source(self.p, name, prefix='#include "shared.h"\n')
        commit(self.p)
        old = scan(self.p)
        (self.p / 'shared.h').write_text('#define SHARED 1\n/* body only */\n')
        commit(self.p)
        self.check(old, [], self.objects())
        (self.p / 'shared.h').write_text('#include "extra.h"\n#define SHARED 1\n')
        commit(self.p)
        hot = self.check(old, self.objects(self.names[1:]), ['entrypoint.o'])
        for name in self.names[1:]:
            self.assertIn('extra.h', hot['actual'][name + '.o'])

    def test_conditional_directive(self):
        source(self.p, self.names[1], prefix='#if 0\n#include "extra.h"\n#endif\n')
        commit(self.p)
        old = scan(self.p)
        f = self.p / 'worker_blue.c'
        f.write_text(f.read_text().replace('#if 0', '#if 1'))
        commit(self.p)
        hot = self.check(old, ['worker_blue.o'], ['entrypoint.o', 'worker_green.o'])
        self.assertIn('extra.h', hot['actual']['worker_blue.o'])

    def test_declaration_only(self):
        source(self.p, self.names[1], prefix='#include "shared.h"\n')
        makefile(self.p, self.names, {self.names[1]: ['unused.h']})
        commit(self.p)
        old = scan(self.p)
        makefile(self.p, self.names, {self.names[1]: ['shared.h']})
        commit(self.p)
        hot = self.check(old, [], self.objects())
        self.assertEqual(findings(hot), set())
        self.assertEqual(len(hot['resolved']), 2)

    def test_target_add_and_remove(self):
        old = scan(self.p)
        source(self.p, 'worker_new')
        makefile(self.p, self.names + ['worker_new'])
        commit(self.p)
        hot = self.check(old, ['worker_new.o'], self.objects())
        self.assertEqual(set(hot['actual']), set(self.objects() + ['worker_new.o']))
        (self.p / 'worker_new.c').unlink()
        makefile(self.p, self.names)
        commit(self.p)
        hot = self.check(hot, [], self.objects())
        self.assertEqual(set(hot['actual']), set(self.objects()))
        self.assertEqual(set(hot['declared']), set(self.objects()))

    def test_compilation_flags(self):
        old = scan(self.p)
        makefile(self.p, self.names, flags='-O0 -DMODE=1')
        commit(self.p)
        hot = self.check(old, self.objects(), [])
        self.assertEqual(hot['actual'], old['actual'])


def benchmark():
    print('targets hot_median_s cold_median_s reused refreshed', flush=True)
    for count in (10, 50, 100):
        with tempfile.TemporaryDirectory(prefix='target-benchmark-') as directory:
            p = Path(directory)
            names = [f'unit_{i:03d}' for i in range(count)]
            project(p, names)
            old = scan(p)
            # extra.h already exists: only one translation unit gains an edge.
            source(p, names[-1], prefix='#include "extra.h"\n')
            commit(p)
            build(p)
            hot_times, cold_times = [], []
            check = unittest.TestCase()
            for repeat in range(3):
                # Always use the pre-edit report, not the previous hot result.
                def measure(previous=None):
                    start = time.perf_counter()
                    report = scan(p, previous)
                    return report, time.perf_counter() - start
                if repeat % 2:
                    cold, cold_s = measure()
                    hot, hot_s = measure(old)
                else:
                    hot, hot_s = measure(old)
                    cold, cold_s = measure()
                for field in ('actual', 'declared'):
                    check.assertEqual(hot[field], cold[field])
                check.assertEqual(findings(hot), findings(cold))
                check.assertEqual(set(hot['actual']), {n + '.o' for n in names})
                check.assertEqual(hot['refreshed'], [names[-1] + '.o'])
                check.assertEqual(set(hot['reused']), {n + '.o' for n in names[:-1]})
                check.assertEqual(len(hot['reused']), count - 1)
                check.assertEqual(hot['added'], [['MISSING', names[-1] + '.o', 'extra.h']])
                check.assertEqual(hot['resolved'], [])
                hot_times.append(hot_s)
                cold_times.append(cold_s)
            print(f'{count} {statistics.median(hot_times):.6f} '
                  f'{statistics.median(cold_times):.6f} {count - 1} 1', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--discovery', action='store_true')
    modes.add_argument('--benchmark', action='store_true')
    args = parser.parse_args()
    for tool in ('git', 'gcc', 'make'):
        if not shutil.which(tool):
            parser.error(f'required executable not found: {tool}')
    if args.benchmark:
        benchmark()
    else:
        suite = (unittest.TestSuite([TargetTests('test_discovery')])
                 if args.discovery else
                 unittest.defaultTestLoader.loadTestsFromTestCase(TargetTests))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        raise SystemExit(0 if result.wasSuccessful() else 1)


if __name__ == '__main__':
    main()
