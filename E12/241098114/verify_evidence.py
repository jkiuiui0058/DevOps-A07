"""Verify downloaded E12 artifacts and independently reparse saved strace logs."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'A-buildchecker/services/buildchecker'))
from buildchecker.fullcheck import analyze


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_full(folder):
    original = load(folder / 'findings.json')
    assert original['status'] == 'SUCCEEDED'
    prefix = original['trace_command'][original['trace_command'].index('-o') + 1]
    linux_root = str(PurePosixPath(prefix).parent.parent / 'project')
    parsed = analyze(folder / 'trace', folder / 'make-db.txt', linux_root)
    assert parsed['findings'] == original['findings']
    assert parsed['actual_graph'] == load(folder / 'actual-graph.json')
    assert parsed['declared_graph'] == load(folder / 'declared-graph.json')


def main():
    summary = load(HERE / 'result.json')
    assert sha(HERE / summary['archive']) == summary['archive_sha256']
    raw = HERE / 'raw'
    with tarfile.open(raw / 'source-final.tar.gz') as sources:
        for line in (raw / 'source-sha256.txt').read_text().splitlines():
            expected, name = line.split(maxsplit=1)
            original = sources.extractfile(name).read()
            assert hashlib.sha256(original).hexdigest() == expected, name
            # Verify runtime bytes first, then tolerate only Git checkout newline conversion.
            assert (ROOT / name).read_bytes().replace(b'\r\n', b'\n') == original.replace(b'\r\n', b'\n'), name
    smoke = raw / 'lab/work/e12-smoke-01'
    observed = load(smoke / 'smoke-summary.json')
    assert observed['passed'] and observed['timeout_container_removed']
    assert observed['timeout_status'] == 'TIMED_OUT' and observed['recovery_status'] == 'SUCCEEDED'
    jobs, traces, artifacts = 0, 0, 0
    for folder in (smoke / 'runtime/jobs').glob('job-*'):
        state = load(folder / 'state.json')
        if state['status'] != 'SUCCEEDED':
            assert state['status'] == 'TIMED_OUT'
            continue
        jobs += 1
        for name, item in state['output']['artifacts'].items():
            assert sha(folder / 'evidence' / name) == item['sha256']
            assert item['uri'] == f'artifact://pair07/{state["job_id"]}/{name}'
            artifacts += 1
        report = load(folder / 'evidence/report.json')
        assert report['producer_job_id'] == state['job_id']
        assert report['repository'] == state['input']['repository']
        lines = (folder / 'evidence/full/project/Makefile').read_text().splitlines()
        for finding in report['findings']:
            assert finding['commit'] == report['repository']['commit']
            assert lines[finding['position']['line'] - 1].strip() == finding['position']['declaration']
        assert all(load(folder / 'evidence/comparison.json').values())
        verify_full(folder / 'evidence/full')
        traces += 1
    compat_root = raw / 'lab/work/e12-b-source-compat-01'
    compat = load(compat_root / 'result.json')
    assert compat['passed'] and compat['missing_remaining'] == 0
    assert compat['report_sha256'] == sha(smoke / 'include-report.json') == summary['report_sha256']
    assert compat['b_source_commit'] == summary['b_source_compatibility']['commit']
    assert sha(compat_root / 'candidate.patch') == summary['b_source_compatibility']['patch_sha256']
    for full in compat_root.glob('job-*/evidence/full'):
        verify_full(full)
        traces += 1
    assert jobs == 4 and traces == 5 and artifacts == 12
    assert not list(raw.rglob('credentials.json'))
    print(json.dumps({'passed': True, 'successful_real_api_jobs': jobs,
                      'artifact_hashes_verified': artifacts, 'full_traces_reanalyzed': traces,
                      'b_source_compatibility': True, 'deployed_b_api_e2e_completed': False}, indent=2))


if __name__ == '__main__':
    main()
