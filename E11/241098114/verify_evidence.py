"""Offline verification of the downloaded E11-A evidence (no Docker needed)."""
import hashlib
import json
import sys
import tarfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'A-buildchecker/services/buildchecker'))
from buildchecker.fullcheck import analyze


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    curated = load(HERE / 'result.json')
    archive_hash = hashlib.sha256((HERE / curated['archive']).read_bytes()).hexdigest()
    assert archive_hash == curated['archive_sha256']
    with tarfile.open(HERE / 'raw/source.tar.gz') as sources:
        for line in (HERE / 'raw/source-sha256.txt').read_text().splitlines():
            expected, name = line.split(maxsplit=1)
            if name == 'source.tar.gz':
                assert hashlib.sha256((HERE / 'raw/source.tar.gz').read_bytes()).hexdigest() == expected
                continue
            original = sources.extractfile(name).read()
            assert hashlib.sha256(original).hexdigest() == expected, name
            # Runtime source bytes stay strict; current checkout may use Windows CRLF.
            assert (HERE.parents[1] / name).read_bytes().replace(b'\r\n', b'\n') == original.replace(b'\r\n', b'\n'), name
    raw = HERE / 'raw/lab/work/e11-a-01'
    manifest = load(raw / 'sha256-manifest.json')
    for name, expected in manifest.items():
        assert hashlib.sha256((raw / name).read_bytes()).hexdigest() == expected, name
    summary = load(raw / 'summary.json')
    assert summary['passed']
    results = {}
    for case in ('include-change', 'personal-body-change'):
        folder = raw / case
        result = load(folder / 'result.json')
        assert result['status'] == 'SUCCEEDED'
        assert all(result['checks'].values())
        full = load(folder / 'full-check.json')
        incremental = load(folder / 'incremental-check.json')
        assert full['job_id'] == incremental['job_id'] == result['job_id']
        assert full['trace_id'] == incremental['trace_id'] == result['trace_id']
        assert full['commit'] == result['base_commit']
        assert incremental['commit'] == result['target_commit']
        cache = load(folder / 'baseline-cache.json')
        for stage in ('baseline-full', 'target-full'):
            evidence = folder / stage
            report = load(evidence / 'findings.json')
            assert report['status'] == 'SUCCEEDED'
            assert report['clean_exit_code'] == report['build_exit_code'] == 0
            trace_prefix = report['trace_command'][report['trace_command'].index('-o') + 1]
            linux_root = str(PurePosixPath(trace_prefix).parent.parent / 'project')
            parsed = analyze(evidence / 'trace', evidence / 'make-db.txt', linux_root)
            assert parsed['actual_graph'] == load(evidence / 'actual-graph.json')
            assert parsed['declared_graph'] == load(evidence / 'declared-graph.json')
            assert parsed['findings'] == report['findings']
            if stage == 'baseline-full':
                projected = {t: sorted({e['dependency'] for e in parsed['actual_graph']
                                       if e['target'] == t}) for t in ('main.o', 'helper.o')}
                assert cache['actual'] == projected == full['data']['actual']
        results[case] = {k: result[k] for k in (
            'job_id', 'trace_id', 'base_commit', 'target_commit', 'status',
            'reused', 'refreshed', 'added', 'resolved', 'checks')}
    assert results['include-change']['refreshed'] == ['main.o', 'helper.o']
    assert results['include-change']['added'] == [['MISSING', 'main.o', 'extra.h']]
    assert results['personal-body-change']['reused'] == ['main.o', 'helper.o']
    negatives = load(raw / 'contract-rejections/result.json')
    assert negatives['passed'] and len(negatives['cases']) == 4
    assert all(c['observed'] == c['expected'] and c['passed'] for c in negatives['cases'])
    for case in curated['cases']:
        original = results[case['name']]
        for key, value in case.items():
            if key == 'name':
                continue
            expected = original['checks'][key] if key.endswith('_equal') else original[key]
            assert value == expected, (case['name'], key)
    print(json.dumps({'passed': True, 'manifest_files_verified': len(manifest),
                      'full_traces_reanalyzed': 4, 'cases': results,
                      'contract_checks': negatives['cases']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
