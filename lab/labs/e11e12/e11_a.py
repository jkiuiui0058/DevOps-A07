"""E11-A: bridge real BuildChecker observations to the E8-E10 teaching cache.

The controlled fixture uses real Git commits, not a production benchmark.
"""
import argparse
import hashlib
import json
import re
import subprocess
import uuid
from pathlib import Path

from buildchecker.fullcheck import full_check
from lab import commit, fixture, run, save, scan


class ContractError(ValueError):
    pass


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def artifact(path, root, job_id):
    return {'uri': f'artifact://{job_id}/{path.relative_to(root).as_posix()}',
            'sha256': sha256(path), 'bytes': path.stat().st_size}


def envelope(kind, commit_sha, data, files, root, job_id, trace_id):
    report = {'schema_version': 'e11e12-1', 'kind': kind, 'status': 'SUCCEEDED',
              'commit': commit_sha, 'job_id': job_id, 'trace_id': trace_id,
              'data': data, 'artifacts': [artifact(p, root, job_id) for p in files]}
    save(root / (kind + '.json'), report)
    return report


def consume_cache(report_path, expected_hash, expected_commit):
    """Reject stale/changed upstream data before incremental analysis starts."""
    if sha256(report_path) != expected_hash:
        raise ContractError('ARTIFACT_HASH_MISMATCH')
    report = json.loads(report_path.read_text())
    if report.get('schema_version') != 'e11e12-1':
        raise ContractError('SCHEMA_MISMATCH')
    if report.get('kind') != 'full-check' or report.get('status') != 'SUCCEEDED':
        raise ContractError('UPSTREAM_FAILED_OR_WRONG_KIND')
    if report.get('commit') != expected_commit or report['data']['commit'] != expected_commit:
        raise ContractError('STALE_REPORT')
    return report['data']


def snapshot(repo, revision, dest):
    run(['git', 'clone', '--no-hardlinks', '--no-checkout', str(repo), str(dest)], repo)
    run(['git', 'checkout', '--detach', revision], dest)


def object_target(target):
    return re.fullmatch(r'[\w.-]+\.o', target) is not None


def project_graph(edges, targets=None):
    """Project every supported object, including explicitly empty targets.

    >>> project_graph([{'target': 'other.o', 'dependency': 'other.c'},
    ...                {'target': 'app', 'dependency': 'other.o'}])
    {'other.o': ['other.c']}
    >>> project_graph([], ['empty.o'])
    {'empty.o': []}
    >>> [object_target(t) for t in ('extra.part.o', 'sub/a.o', '../a.o', '%.o')]
    [True, False, False, False]
    """
    targets = targets if targets is not None else sorted({e['target'] for e in edges if object_target(e['target'])})
    return {t: sorted({e['dependency'] for e in edges if e['target'] == t})
            for t in targets}


def findings(items):
    return sorted((f['type'], f['target'], f['dependency']) for f in items
                  if object_target(f['target']))


def full(project, out):
    report = full_check(project, out)
    if report.get('status') != 'SUCCEEDED':
        raise ValueError('FULL_CHECK_FAILED: ' + str(report))
    return report


def execute(repo, base_sha, target_sha, out):
    out.mkdir(parents=True, exist_ok=False)
    job_id, trace_id = 'job-' + uuid.uuid4().hex, 'trace-' + uuid.uuid4().hex
    result = {'schema_version': 'e11e12-1', 'job_id': job_id, 'trace_id': trace_id,
              'base_commit': base_sha, 'target_commit': target_sha, 'status': 'RUNNING'}
    try:
        base, target = out / 'base-project', out / 'target-project'
        snapshot(repo, base_sha, base)
        snapshot(repo, target_sha, target)
        baseline = full(base, out / 'baseline-full')
        cache = scan(base)
        actual = project_graph(json.loads((out / 'baseline-full/actual-graph.json').read_text()), cache['declared'])
        baseline_graph_matches = actual == cache['actual']
        if not baseline_graph_matches:
            raise ValueError('BASELINE_GRAPH_MISMATCH')
        # Consume the strace-derived graph; GCC is only its cross-check/key provider.
        cache['actual'] = actual
        cache['baseline_source'] = 'baseline-full/actual-graph.json'
        save(out / 'baseline-cache.json', cache)
        envelope('full-check', base_sha, cache,
                 [out / 'baseline-full/actual-graph.json', out / 'baseline-full/findings.json',
                  out / 'baseline-cache.json'], out, job_id, trace_id)
        report_path = out / 'full-check.json'
        old = consume_cache(report_path, sha256(report_path), base_sha)
        current = scan(target, old)
        save(out / 'incremental-report.json', current)
        reference = full(target, out / 'target-full')
        reference_actual = project_graph(json.loads((out / 'target-full/actual-graph.json').read_text()), current['declared'])
        reference_declared = project_graph(json.loads((out / 'target-full/declared-graph.json').read_text()), current['declared'])
        checks = {
            'baseline_actual_matches_gcc': baseline_graph_matches,
            'baseline_findings_match': findings(baseline['findings']) == findings(cache['findings']),
            'actual_equal': current['actual'] == reference_actual,
            'declared_equal': current['declared'] == reference_declared,
            'findings_equal': findings(current['findings']) == findings(reference['findings']),
            'target_commit_matches': current['commit'] == target_sha,
        }
        save(out / 'comparison.json', checks)
        if not all(checks.values()):
            raise ValueError('INCREMENTAL_FULL_MISMATCH')
        envelope('incremental-check', target_sha, current,
                 [out / 'incremental-report.json', out / 'target-full/findings.json',
                  out / 'comparison.json'], out, job_id, trace_id)
        result.update(status='SUCCEEDED', reused=current['reused'], refreshed=current['refreshed'],
                      added=current['added'], resolved=current['resolved'], checks=checks)
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as exc:
        result.update(status='FAILED', error=str(exc))
        raise
    finally:
        result['artifacts'] = [artifact(p, out, job_id) for p in sorted(out.rglob('*'))
                               if p.is_file() and '.git' not in p.parts and not p.is_symlink()]
        save(out / 'result.json', result)
    return result


def rejection_checks(source, base_sha, out):
    """Exercise the same consumer used by execute, with valid hashes for stale data."""
    out.mkdir()
    original = json.loads(source.read_text())
    cases = []
    for name, change, error in (
        ('wrong-envelope-commit', lambda r: r.update(commit='0' * 40), 'STALE_REPORT'),
        ('wrong-cache-commit', lambda r: r['data'].update(commit='0' * 40), 'STALE_REPORT'),
        ('wrong-schema', lambda r: r.update(schema_version='invalid'), 'SCHEMA_MISMATCH'),
        ('changed-content', lambda r: r.update(trace_id='tampered'), 'ARTIFACT_HASH_MISMATCH'),
    ):
        report = json.loads(json.dumps(original))
        change(report)
        path = out / (name + '.json')
        save(path, report)
        expected_hash = sha256(source) if name == 'changed-content' else sha256(path)
        try:
            consume_cache(path, expected_hash, base_sha)
        except ContractError as exc:
            observed = str(exc)
        else:
            observed = 'ACCEPTED_UNEXPECTEDLY'
        cases.append({'case': name, 'expected': error, 'observed': observed,
                      'passed': observed == error, 'stopped_before_incremental_scan': observed == error})
    save(out / 'result.json', {'passed': all(c['passed'] for c in cases), 'cases': cases})
    if not all(c['passed'] for c in cases):
        raise ValueError('NEGATIVE_CONTRACT_CHECK_FAILED')
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    repo = out / 'dataset/repo'
    fixture(repo)
    base = run(['git', 'rev-parse', 'HEAD'], repo).strip()
    (repo / 'helper.c').write_text('int helper(void){return 0+0;}\n')
    body = commit(repo, 'E11 personal: change helper body without changing dependencies')
    (repo / 'main.c').write_text('#include "extra.h"\n' + (repo / 'main.c').read_text())
    include = commit(repo, 'E11 integration: add extra.h include')
    save(out / 'dataset.json', {
        'source': 'Controlled C/Make fixture with real Git commits; not a production project',
        'base': base, 'personal_body_target': body, 'include_target': include,
    })
    (out / 'dataset/git-log.txt').write_text(run(['git', 'log', '--format=fuller', '--stat'], repo))
    (out / 'dataset/changes.patch').write_text(run(['git', 'diff', base, include], repo))
    run(['git', 'bundle', 'create', str(out / 'dataset/commits.bundle'), '--all'], repo)
    include_result = execute(repo, base, include, out / 'include-change')
    body_result = execute(repo, base, body, out / 'personal-body-change')
    negatives = rejection_checks(out / 'include-change/full-check.json', base, out / 'contract-rejections')
    assert include_result['refreshed'] == ['main.o', 'helper.o']
    assert include_result['reused'] == []
    assert include_result['added'] == [['MISSING', 'main.o', 'extra.h']]
    assert body_result['reused'] == ['main.o', 'helper.o']
    assert body_result['refreshed'] == []
    assert body_result['added'] == body_result['resolved'] == []
    summary = {'passed': True, 'cases': {'include-change': include_result,
               'personal-body-change': body_result}, 'contract_checks': negatives}
    save(out / 'summary.json', summary)
    save(out / 'sha256-manifest.json', {
        p.relative_to(out).as_posix(): sha256(p) for p in sorted(out.rglob('*'))
        if p.is_file() and '.git' not in p.parts and not p.is_symlink()
    })
    print(json.dumps({'passed': True, 'out': str(out), 'base': base,
                      'include_target': include, 'personal_target': body,
                      'contract_checks_passed': len(negatives)}, indent=2))


if __name__ == '__main__':
    main()
