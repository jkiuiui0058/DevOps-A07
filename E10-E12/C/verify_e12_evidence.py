"""Verify transferred E12 recovery evidence offline; never execute project code."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile

from verify_evidence import load, findings, verify_trace

ROOT = Path(__file__).resolve().parents[2]
FIRST = 'e12-full-20261201T172632Z'
RESUME = 'e12-resumed-20261201T175619Z'
RECHECK = 'job-adb3ee5d98a744c68c563bcdafb454d5'
TRACE = 'trace-ca79000e191c485a9988d7af21cb16a8'
PATCH = 'e5532ee117db5342e93e4f74609030f25d82e74b00ae801803393413f7d0ec17'


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def audit(root):
    original, resumed = root / FIRST, root / RESUME
    config = load(resumed / 'config.json')
    result = load(resumed / 'result.json')
    failed = load(original / 'result.json')
    assert failed['status'] == 'FAILED' and '900 seconds' in failed['error']['message']
    assert failed['trace_id'] == result['trace_id'] == TRACE
    assert result['status'] == 'SUCCEEDED' and result['resumed_from'] == FIRST
    assert [s['name'] for s in result['stages']] == [
        'draft', 'full-check', 'incremental-check', 'repair', 'recheck']
    draft = load(original / 'draft/state.json')
    assert draft == load(resumed / 'draft-job.json')
    assert draft['status'] == 'SUCCEEDED' and draft['trace_id'] == TRACE
    assert draft['job_id'] == result['stages'][0]['job_id']
    draft_request = load(original / 'draft/request.json')
    assert draft_request['trace_id'] == TRACE
    assert draft_request['input']['repository'] == config['repository']
    assert draft['output']['dockerfile'].encode() == (original / 'Dockerfile.draft').read_bytes()
    assert (original / 'environment-source/Dockerfile.e12-draft').read_bytes() == (original / 'Dockerfile.draft').read_bytes()
    for name in ('draft', 'analysis'):
        assert (original / (name + '-rebuild-exit.txt')).read_text().strip() == '0'
    assert (original / 'draft-rebuild-verify.log').read_text().strip() == '1'
    assert 'ANALYSIS_IMAGE_READY' in (original / 'analysis-verify.log').read_text()
    env = load(resumed / 'environment.json')
    assert env['resumed_from'] == FIRST
    assert env['images']['draft']['id'] == 'sha256:c78209ada7d7300deaa639d6739474e3327bc7582b7ca890d746ecdf21e55556'
    assert env['images']['analysis']['id'] == (original / 'analysis-image-id.txt').read_text().strip()
    assert env['images']['analysis']['id'] == 'sha256:210daceee1a2c4d69781039ebf4d6eabcf1b8e0b2fabfa082fb518e292b14c02'
    requests, states, reports, caches = {}, {}, {}, {}
    checks = []
    for index, stage in enumerate(('full-check', 'incremental-check'), 1):
        folder = resumed / stage
        request, state = load(folder / 'request.json'), load(folder / 'state.json')
        requests[stage], states[stage] = request, state
        assert request['trace_id'] == state['trace_id'] == TRACE
        assert state['status'] == 'SUCCEEDED'
        assert state['job_id'] == result['stages'][index]['job_id']
        assert state['job_type'] == request['job_type']
        data = request['input']
        expected_commit = config['base_commit'] if index == 1 else config['repository']['commit']
        assert data['commit'] == data['repository']['commit'] == expected_commit
        assert data['repository']['url'] == config['repository']['url']
        assert data['environment']['image'] == env['images']['analysis']['tag']
        for name, metadata in state['output']['artifacts'].items():
            assert name in {'report.json', 'cache.json', 'evidence.tar.gz'}
            raw = (folder / 'artifacts' / name).read_bytes()
            assert len(raw) == metadata['bytes'] and digest(raw) == metadata['sha256']
            assert metadata['uri'] == 'artifact://pair07/' + state['job_id'] + '/' + name
            checks.append(str((folder / 'artifacts' / name).relative_to(root)))
        report = load(folder / 'artifacts/report.json')
        reports[stage] = report
        caches[stage] = load(folder / 'artifacts/cache.json')
        assert report['producer_job_id'] == state['job_id']
        assert report['repository'] == data['repository']
        assert report['configuration_id'] == data['configuration_id']
    baseline = requests['incremental-check']['input']['baseline']
    cache = states['full-check']['output']['artifacts']['cache.json']
    assert baseline['actual_graph_uri'] == cache['uri'] and baseline['sha256'] == cache['sha256']
    assert baseline['commit'] == config['base_commit']
    assert baseline['configuration_id'] == requests['full-check']['input']['configuration_id']
    assert findings(reports['full-check']) == [('MISSING', 'main.o', 'config.h'), ('REDUNDANT', 'main.o', 'unused.h')]
    assert findings(reports['incremental-check']) == [('MISSING', 'main.o', 'config.h'), ('MISSING', 'main.o', 'extra.h'), ('REDUNDANT', 'main.o', 'unused.h')]
    repair_request = load(resumed / 'repair/request.json')
    repair = load(resumed / 'repair/state.json')
    assert repair['status'] == 'SUCCEEDED' and repair['trace_id'] == repair_request['trace_id'] == TRACE
    assert repair['job_id'] == result['stages'][3]['job_id']
    metadata = states['incremental-check']['output']['artifacts']['report.json']
    assert repair_request['input']['md_report_uri'] == metadata['uri']
    assert repair_request['input']['md_report_sha256'] == metadata['sha256']
    assert repair_request['input']['repository'] == config['repository']
    output = repair['output']
    assert output['accepted'] is True and all(output['validation'].values())
    for name in ('build', 'detection', 'test', 'incremental'):
        assert output['recheck'][name]['ok'] is True
    header_check = output['recheck']['incremental']
    assert header_check['header_change'] is True and header_check['rebuilt'] is True
    assert header_check['observed_output'] == header_check['expected_output'] == config['recheck']['expected_output'] == '2'
    assert output['recheck']['test']['observed_output'] == config['expected_output'] == '1'
    assert output['recheck']['test']['observed_output'] == config['expected_output'] == '1'
    inc = output['recheck']['incremental']
    assert inc['ok'] and inc['header_change'] and inc['rebuilt']
    assert inc['observed_output'] == inc['expected_output'] == config['recheck']['expected_output'] == '2'
    patch = (resumed / 'repair/candidate.patch').read_bytes()
    assert digest(patch) == PATCH and patch == output['git_patch'].encode()
    folder = resumed / RECHECK
    request = load(folder / 'request.json')
    assert request['trace_id'] == TRACE and request['input']['repository'] == config['repository']
    assert request['input']['commit'] == config['repository']['commit']
    assert request['input']['environment']['image'] == env['images']['analysis']['tag']
    assert request['input']['build']['verify_command'] == 'value=$(./app) && [ "$value" = "1" ]'
    assert (folder / 'candidate.patch').read_bytes() == patch
    worker = load(folder / 'worker-result.json')
    assert worker['status'] == 'SUCCEEDED' and worker['output']['patch_sha256'] == PATCH
    assert all(worker['output']['comparison'].values())
    report = load(folder / 'evidence/report.json')
    assert report['producer_job_id'] == RECHECK and report['repository'] == config['repository']
    assert findings(report) == [('REDUNDANT', 'main.o', 'unused.h')]
    checked = load(folder / 'result.json')
    assert checked['patch_sha256'] == PATCH and result['stages'][4]['job_id'] == RECHECK
    for name, meta in checked['artifacts'].items():
        raw = (folder / 'evidence' / name).read_bytes()
        assert digest(raw) == meta['sha256'] and len(raw) == meta['bytes']
        checks.append(str((folder / 'evidence' / name).relative_to(root)))
    # Inspect archive paths and reparse actual strace; never run transferred binaries.
    archives = [(resumed / s / 'artifacts/evidence.tar.gz', caches[s])
                for s in ('full-check', 'incremental-check')]
    archives.append((folder / 'evidence/evidence.tar.gz', load(folder / 'evidence/cache.json')))
    pattern = re.compile(rb'(?:sk-[A-Za-z0-9_-]{16,}|/read/[A-Za-z0-9_-]{24,}|Authorization: (?:Bearer|Basic) [A-Za-z0-9_+/=-]{24,})')
    for archive, cached in archives:
        with tempfile.TemporaryDirectory(prefix='e12-audit-', dir=ROOT / 'lab/work') as temp:
            dest = Path(temp)
            with tarfile.open(archive) as tar:
                for member in tar:
                    parts = PurePosixPath(member.name)
                    assert not parts.is_absolute() and '..' not in parts.parts
                    assert ':' not in member.name and '\\' not in member.name
                    assert member.isfile() or member.isdir()
                    if member.isfile():
                        raw = tar.extractfile(member).read()
                        assert not pattern.search(raw), 'Possible secret in archive; inspect privately'
                        target = dest / member.name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(raw)
            assert load(dest / 'cache.json') == cached
            parsed = verify_trace(dest / 'full')
            edges = parsed['actual_graph']
            projected = {target: sorted({e['dependency'] for e in edges if e['target'] == target})
                         for target in ('main.o', 'helper.o')}
            assert projected == cached['actual']
    manifest = []
    for path in sorted(root.rglob('*')):
        if not path.is_file() or '.git' in path.parts:
            continue
        assert path.name not in {'.env', 'credentials.json', 'restart-private.json'}
        raw = path.read_bytes()
        assert not pattern.search(raw), 'Possible secret in evidence; inspect privately'
        manifest.append({'path': path.relative_to(root).as_posix(), 'bytes': len(raw), 'sha256': digest(raw)})
    return {
        'passed': True, 'scope': 'shared-generated-sample, recovered five-stage execution',
        'evidence_root': root.relative_to(ROOT).as_posix() if root.is_relative_to(ROOT) else str(root),
        'trace_id': TRACE, 'stages': result['stages'], 'repository': config['repository'],
        'base_commit': config['base_commit'], 'images': env['images'],
        'patch_sha256': PATCH, 'artifact_hashes_verified': len(checks),
        'full_traces_reanalyzed': 3, 'missing_remaining': 0,
        'final_findings': findings(report), 'b07_header_change_output': '2',
        'a07_functional_expected_output': '1', 'secret_pattern_hits': 0,
        'limitations': ['Original 900-second build timeout preserved; completed DRAFT reused.',
                       'Independent recheck ran A07 local Docker worker, not a remote HTTP job.',
                       'B07 records header-change validation; A07 did not independently repeat that change.',
                       'No cloud-side transfer manifest received; hashes computed after local download.',
                       'Nested .git excluded from manifest; focused secret scan is not exhaustive.',
                       'Generated sample does not establish real-project acceptance.'],
        'local_files': manifest,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--evidence-root', type=Path, default=ROOT / 'lab/work/c-e12-shared')
    parser.add_argument('--output', type=Path, default=Path(__file__).with_name('E12-verification-summary.json'))
    args = parser.parse_args()
    summary = audit(args.evidence_root.resolve())
    args.output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print('E12_OFFLINE_AUDIT_PASS', len(summary['local_files']), 'files; 9 artifact hashes; 3 full traces')
