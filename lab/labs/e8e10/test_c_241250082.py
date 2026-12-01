"""241250082: replace a nested include while both headers remain present."""
import tempfile
import unittest
from pathlib import Path

from lab import fixture, scan, commit


class StudentE10C241250082(unittest.TestCase):
    def test_nested_include_replacement_updates_exact_edges(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / 'project'
            fixture(project)
            (project / 'bridge.h').write_text('#include "extra.h"\n')
            (project / 'alternate.h').write_text('#define ALTERNATE 0\n')
            (project / 'config.h').write_text(
                '#include "bridge.h"\n#define VALUE 1\n'
            )
            commit(project, 'Prepare nested include replacement')
            old = scan(project)

            self.assertEqual(old['actual'], {
                'main.o': ['bridge.h', 'config.h', 'extra.h', 'main.c'],
                'helper.o': ['helper.c'],
            })
            self.assertEqual(self.findings(old), {
                ('MISSING', 'main.o', 'bridge.h'),
                ('MISSING', 'main.o', 'config.h'),
                ('MISSING', 'main.o', 'extra.h'),
                ('REDUNDANT', 'main.o', 'unused.h'),
            })

            names = [
                'main.c', 'helper.c', 'config.h',
                'extra.h', 'alternate.h', 'unused.h', 'Makefile',
            ]
            unchanged = {name: (project / name).read_bytes() for name in names}

            (project / 'bridge.h').write_text('#include "alternate.h"\n')
            commit(project, 'Replace only the nested include')
            inc = scan(project, old)
            full = scan(project)

            for name, content in unchanged.items():
                self.assertEqual((project / name).read_bytes(), content, name)

            expected_actual = {
                'main.o': ['alternate.h', 'bridge.h', 'config.h', 'main.c'],
                'helper.o': ['helper.c'],
            }
            expected_declared = {
                'main.o': ['main.c', 'unused.h'],
                'helper.o': ['helper.c'],
            }
            expected_findings = {
                ('MISSING', 'main.o', 'alternate.h'),
                ('MISSING', 'main.o', 'bridge.h'),
                ('MISSING', 'main.o', 'config.h'),
                ('REDUNDANT', 'main.o', 'unused.h'),
            }

            for report in (inc, full):
                self.assertEqual(report['actual'], expected_actual)
                self.assertEqual(report['declared'], expected_declared)
                self.assertEqual(self.findings(report), expected_findings)

            self.assertEqual(inc['reused'], [])
            self.assertEqual(set(inc['refreshed']), {'main.o', 'helper.o'})
            self.assertEqual(inc['added'], [
                ['MISSING', 'main.o', 'alternate.h'],
            ])
            self.assertEqual(inc['resolved'], [
                ['MISSING', 'main.o', 'extra.h'],
            ])
            self.assertNotEqual(inc['key'], old['key'])
            for field in ('actual', 'declared', 'findings'):
                self.assertEqual(inc[field], full[field], field)

    @staticmethod
    def findings(report):
        return {
            (item['type'], item['target'], item['dependency'])
            for item in report['findings']
        }


if __name__ == '__main__':
    unittest.main()
