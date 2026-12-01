"""Offline verification of C's transferred progress; never calls remote services."""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
from statistics import median
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[2]
DEFAULT = ROOT / 'lab/work/C-progress-20261201-193501'
ARCHIVE_SHA = '39c93d6c6af1a8279a25c0a3b12a3b60abd3bdf6686e9f7a8f39ca3da98d4434'
sys.path.insert(0, str(ROOT / 'A-buildchecker/services/buildchecker'))
from buildchecker.fullcheck import analyze


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def findings(report):
    return sorted((f['type'], f['target'], f['dependency']) for f in report['findings'])


def verify_series(folder, cases, personal=False):
    with (folder / 'results.csv').open(newline='', encoding='utf-8') as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 5 * len(cases)
    assert {(r['case'], int(r['repeat'])) for r in rows} == {
        (case, repeat) for case in cases for repeat in range(1, 6)
    }
    initial_declared = {'main.o': ['main.c', 'unused.h'], 'helper.o': ['helper.c']}
    summaries = []
    for case in cases:
        group = [r for r in rows if r['case'] == case]
        late = case in ('declaration', 'flags', 'header')
        nested = personal
        actual = {'main.o': (['alternate.h', 'bridge.h', 'config.h', 'main.c'] if nested
                  else ['config.h', 'extra.h', 'main.c'] if case not in ('unchanged', 'body')
                  else ['config.h', 'main.c']), 'helper.o': ['helper.c']}
        declared = ({'main.o': ['config.h', 'extra.h', 'main.c', 'unused.h'],
                     'helper.o': ['helper.c']} if late else initial_declared)
        expected = [('REDUNDANT', 'main.o', 'unused.h')]
        if not late:
            expected.append(('MISSING', 'main.o', 'config.h'))
        if nested:
            expected.extend([('MISSING', 'main.o', 'alternate.h'), ('MISSING', 'main.o', 'bridge.h')])
        elif case == 'include':
            expected.append(('MISSING', 'main.o', 'extra.h'))
        reused = case in ('unchanged', 'body', 'declaration')
        for row in group:
            stem = 'nested' if personal else case
            prefix = f'{stem}-r{row["repeat"]}'
            inc = load(folder / f'{prefix}-incremental.json')
            full = load(folder / f'{prefix}-full.json')
            assert row['equal'] == 'True'
            assert inc['commit'] == full['commit']
            for report in (inc, full):
                assert report['actual'] == actual, (case, 'actual')
                assert report['declared'] == declared, (case, 'declared')
                assert findings(report) == sorted(expected), (case, 'findings')
            assert set(inc['reused']) == ({'main.o', 'helper.o'} if reused else set())
            assert set(inc['refreshed']) == (set() if reused else {'main.o', 'helper.o'})
            assert int(row['reused']) == len(inc['reused'])
            assert int(row['refreshed']) == len(inc['refreshed'])
            assert float(row['incremental_s']) == inc['elapsed_s']
            assert float(row['full_s']) == full['elapsed_s']
            expected_added = ([['MISSING', 'main.o', 'alternate.h']] if nested else
                              [['MISSING', 'main.o', 'extra.h']] if case == 'include' else [])
            expected_resolved = ([['MISSING', 'main.o', 'extra.h']] if nested else
                                 [['MISSING', 'main.o', 'config.h'], ['MISSING', 'main.o', 'extra.h']]
                                 if case == 'declaration' else [])
            assert inc['added'] == expected_added
            assert inc['resolved'] == expected_resolved
        inc_times = [float(r['incremental_s']) for r in group]
        full_times = [float(r['full_s']) for r in group]
        assert all(math.isfinite(x) and x >= 0 for x in inc_times + full_times)
        mi, mf = median(inc_times), median(full_times)
        summaries.append(dict(case=case, n=5, inc_median_s=mi, full_median_s=mf,
                              inc_min_s=min(inc_times), inc_max_s=max(inc_times),
                              full_over_inc=mf / mi if mi > 0 else None))
    with (folder / 'performance-summary.csv').open(newline='', encoding='utf-8') as f:
        saved = list(csv.DictReader(f))
    assert len(saved) == len(summaries)
    for expected in summaries:
        row = next(r for r in saved if r['case'] == expected['case'])
        for k, v in expected.items():
            if k == 'case':
                continue
            if v is None:
                assert row[k] in ('', 'None')
            else:
                assert math.isclose(float(row[k]), v, rel_tol=1e-12, abs_tol=1e-15), (k, case)
    gate = load(folder / 'gate.json')
    assert gate['passed'] and gate['rows'] == len(rows)
    return summaries


def verify_trace(folder):
    report = load(folder / 'findings.json')
    assert report['status'] == 'SUCCEEDED'
    assert report['clean_exit_code'] == report['build_exit_code'] == 0
    args = report['trace_command']
    prefix = args[args.index('-o') + 1]
    linux_root = str(PurePosixPath(prefix).parent.parent / 'project')
    parsed = analyze(folder / 'trace', folder / 'make-db.txt', linux_root)
    assert parsed['actual_graph'] == load(folder / 'actual-graph.json')
    assert parsed['declared_graph'] == load(folder / 'declared-graph.json')
    assert parsed['findings'] == report['findings']
    return parsed


def verify(base):
    archive = base.with_suffix('.tar.gz')
    assert sha(archive) == ARCHIVE_SHA, 'Transferred archive changed'
    count = 0
    sensitive = []
    pattern = re.compile(rb'(?:sk-[A-Za-z0-9_-]{16,}|/read/[A-Za-z0-9_-]{24,}|Authorization: Bearer [A-Za-z0-9_-]{24,})')
    with tarfile.open(archive) as tar:
        for member in tar:
            parts = PurePosixPath(member.name)
            assert not parts.is_absolute() and '..' not in parts.parts
            assert '\\' not in member.name and ':' not in member.name
            assert member.isfile() or member.isdir(), 'Links/special files are not accepted'
            if not member.isfile():
                continue
            raw = tar.extractfile(member).read()
            assert (base / member.name).read_bytes() == raw, member.name
            assert member.name.split('/')[-1] not in ('.env', 'credentials.json', 'restart-private.json')
            if pattern.search(raw):
                sensitive.append(member.name)
            count += 1
    assert not sensitive, 'Possible secrets found; inspect locally without printing their contents'
    work = base / 'lab/work'
    e10 = work / 'e10-A-manual.pOvEBf'
    source = load(e10 / 'source-after-personal-test.json')
    for name, expected in source['source_sha256'].items():
        assert sha(e10 / 'source-after-personal-test' / name) == expected
    assert sha(base / 'lab/labs/e8e10/test_c_241250082.py') == source['source_sha256']['lab/labs/e8e10/test_c_241250082.py']
    standard = verify_series(e10 / 'matrix', ['unchanged', 'body', 'include', 'declaration', 'flags', 'header'])
    personal = verify_series(e10 / 'personal', ['nested-include-replacement'], personal=True)
    logs = [p.read_text(encoding='utf-8') for p in (e10 / 'steps').glob('*.log')]
    assert any('Ran 17 tests in 0.955s' in s and '\nOK\n' in s and 'STEP_EXIT_CODE=0' in s for s in logs)
    final = verify_trace(e10 / 'matrix/final-buildchecker')
    projected = sorted((f['type'], f['target'], f['dependency']) for f in final['findings']
                       if f['target'] in ('main.o', 'helper.o'))
    assert projected == [('REDUNDANT', 'main.o', 'unused.h')]
    e11 = work / 'c-e11-20261201-180345'
    manifest = load(e11 / 'sha256-manifest.json')
    for name, expected in manifest.items():
        assert sha(e11 / name) == expected, name
    assert load(e11 / 'summary.json')['passed']
    e11_cases = {}
    for case in ('include-change', 'personal-body-change'):
        folder = e11 / case
        result = load(folder / 'result.json')
        full, inc = load(folder / 'full-check.json'), load(folder / 'incremental-check.json')
        assert result['status'] == 'SUCCEEDED' and all(result['checks'].values())
        assert full['job_id'] == inc['job_id'] == result['job_id']
        assert full['trace_id'] == inc['trace_id'] == result['trace_id']
        assert full['commit'] == result['base_commit'] and inc['commit'] == result['target_commit']
        for stage in ('baseline-full', 'target-full'):
            verify_trace(folder / stage)
        cache = load(folder / 'baseline-cache.json')
        graph = load(folder / 'baseline-full/actual-graph.json')
        assert cache['actual'] == {t: sorted({e['dependency'] for e in graph if e['target'] == t})
                                   for t in ('main.o', 'helper.o')}
        e11_cases[case] = {k: result[k] for k in ('job_id', 'trace_id', 'base_commit', 'target_commit', 'reused', 'refreshed', 'added')}
    negatives = load(e11 / 'contract-rejections/result.json')
    assert negatives['passed'] and len(negatives['cases']) == 4
    assert all(c['passed'] and c['observed'] == c['expected'] for c in negatives['cases'])
    shared = work / 'c-e12-shared-20261201-190355'
    states = {}
    for pattern, kind in [('a07-baseline-check-*', 'FULL_CHECK'), ('a07-incremental-check-*', 'INCREMENTAL_CHECK'), ('b07-repair-check-*', 'REPAIR')]:
        folders = list(shared.glob(pattern))
        assert len(folders) == 1, pattern
        folder = folders[0]
        state, request = load(folder / 'state.json'), load(folder / 'request.json')
        assert request['job_type'] == state['job_type'] == kind
        if kind != 'REPAIR':
            assert state['status'] == 'SUCCEEDED'
            report = load(folder / 'report.json')
            assert sha(folder / 'report.json') == state['output']['artifacts']['report.json']['sha256']
            assert report['repository'] == request['input']['repository']
            assert report['producer_job_id'] == state['job_id']
            expected_findings = [('MISSING', 'main.o', 'config.h'),
                                 ('REDUNDANT', 'main.o', 'unused.h')]
            if kind == 'INCREMENTAL_CHECK':
                expected_findings.append(('MISSING', 'main.o', 'extra.h'))
                previous = states['FULL_CHECK']
                baseline = request['input']['baseline']
                cache = previous['output']['artifacts']['cache.json']
                assert baseline['actual_graph_uri'] == cache['uri']
                assert baseline['sha256'] == cache['sha256']
                assert request['input']['base_commit'] == previous['input']['commit']
            assert findings(report) == sorted(expected_findings)
        else:
            assert state['status'] == 'FAILED' and state['error']['code'] == 'REPAIR_6001'
            inc = states['INCREMENTAL_CHECK']
            meta = inc['output']['artifacts']['report.json']
            assert request['input']['md_report_uri'] == meta['uri']
            assert request['input']['md_report_sha256'] == meta['sha256']
            assert request['input']['commit'] == inc['input']['commit']
            assert request['trace_id'] == inc['trace_id']
        states[kind] = state
    return {'passed': True, 'archive': archive.name, 'archive_sha256': ARCHIVE_SHA,
            'archive_files_compared': count, 'secret_pattern_hits': 0,
            'e10_standard_rows': 30, 'e10_personal_rows': 5, 'scan_jsons_checked': 70,
            'timing_values_checked': 70, 'standard_performance': standard,
            'personal_performance': personal, 'e11_manifest_files': len(manifest),
            'full_traces_reanalyzed': 5, 'e11_cases': e11_cases,
            'source_identity': source,
            'e12_preflight': {k: {'job_id': v['job_id'], 'status': v['status'], 'error': v.get('error')} for k, v in states.items()},
            'deployed_b_api_e2e_completed': False, 'real_project_completed': False,
            'limits': ['Archive hash was computed locally; cloud SHA256 sidecar was not supplied.',
                       'Nested .git directories were excluded during transfer; E10 internal Git history cannot be fully reconstructed.',
                       'E12 report bytes were checked; raw E12 evidence.tar.gz files are not included.',
                       'Secret scan is a focused pattern check, not a guarantee of absence of every possible secret.']}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-root', type=Path, default=DEFAULT)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = verify(args.evidence_root.resolve())
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k not in ('standard_performance', 'personal_performance', 'source_identity', 'e11_cases')}, ensure_ascii=False, indent=2))
