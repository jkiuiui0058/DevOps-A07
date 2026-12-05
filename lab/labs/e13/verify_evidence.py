"""Offline integrity and observation checks; success does not mean E13 gate passed."""
import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def verify(root):
    checks = {}
    for stage in ('full', 'incremental'):
        folder = root / 'detect' / stage
        state = load(folder / 'terminal/response.json')
        request = load(folder / 'submit/request.json')
        assert state['status'] == 'SUCCEEDED' and state['trace_id'] == request['trace_id']
        assert state['input'] == request['input']
        for name, subfolder in (('report.json', 'report'), ('cache.json', 'cache'), ('evidence.tar.gz', 'evidence')):
            raw = (folder / subfolder / name).read_bytes()
            metadata = state['output']['artifacts'][name]
            assert hashlib.sha256(raw).hexdigest() == metadata['sha256']
            assert len(raw) == metadata['bytes']
        checks[stage + '_artifact_hashes'] = True
    full_report = load(root / 'detect/full/report/report.json')
    report = load(root / 'detect/incremental/report/report.json')
    assert full_report['findings'] == []
    assert [(f['type'], f['target'], f['dependency']) for f in report['findings']] == [('MISSING', 'main.o', 'policy.h')]
    repair = load(root / 'repair/normal/terminal/response.json')
    request = load(root / 'repair/normal/submit/request.json')
    assert repair['trace_id'] == request['trace_id'] and repair['input'] == request['input']
    assert request['input']['md_report_uri'].split('/')[-2] == report['producer_job_id']
    assert request['input']['md_report_sha256'] == hashlib.sha256((root / 'detect/incremental/report/report.json').read_bytes()).hexdigest()
    inc = repair['output']['recheck']['incremental']
    assert request['input']['recheck']['expected_output'] == inc['observed_output'] == '27'
    assert inc['expected_output'] == request['input']['recheck']['new_value'] == '5'
    assert not repair['output']['accepted'] and not inc['ok']
    checks['correct_patch_rejection_reproduced'] = True
    for service in ('repair', 'draft'):
        summary = load(root / service / 'summary.json')['checks']
        assert summary['idempotency_reuse']['same_job_id']
        assert summary['idempotency_conflict']['http'] == 409
        assert summary['idempotency_conflict']['body']['error']['code'] == 'IDEMPOTENCY_CONFLICT'
        checks[service + '_idempotency'] = True
    negative = load(root / 'negative/summary.json')['checks']
    assert negative['stale']['status'] == 'FAILED' and negative['stale']['error']['code'] == 'REPAIR_6002'
    assert negative['hash']['status'] == 'FAILED' and negative['hash']['error']['code'] == 'REPAIR_6004'
    assert negative['timeout']['status'] == 'TIMED_OUT'
    assert not negative['verify-reject']['output']['accepted']
    checks['repair_rejections'] = True
    draft = load(root / 'draft/summary.json')['checks']
    assert draft['normal']['status'] == 'SUCCEEDED' and draft['timeout']['status'] == 'TIMED_OUT'
    assert draft['recovery']['status'] == 'FAILED'  # Preserve the network failure.
    assert load(root / 'draft-recovery/summary.json')['checks']['recovery']['status'] == 'SUCCEEDED'
    checks['draft_success_timeout_and_recovery'] = True
    independent = load(root / 'independent/summary.json')
    job = root / 'independent' / independent['job_folder']
    patch = job / 'candidate.patch'
    assert patch.read_text() == repair['output']['rejected_candidates'][0]['patch']
    assert hashlib.sha256(patch.read_bytes()).hexdigest() == independent['patch_sha256']
    assert independent['passed'] and independent['findings'] == []
    assert all(independent['comparison'].values())
    assert independent['program']['after_output'] == '27' and independent['program']['main_object_rebuilt']
    checks['rejected_patch_independently_validated'] = True
    return checks


def scan(raw, secrets, name, depth=0):
    assert not any(value in raw for value in secrets if value), 'Private credential in ' + name
    if name.endswith('.tar.gz'):
        assert depth < 4
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
            for member in archive.getmembers():
                assert not member.name.startswith('/') and '..' not in Path(member.name).parts
                assert not member.issym() and not member.islnk()
                if member.isfile():
                    scan(archive.extractfile(member).read(), secrets, member.name, depth + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('E13/241098114/20261205'))
    parser.add_argument('--private-notes', type=Path)
    parser.add_argument('--private-credentials', type=Path)
    args = parser.parse_args()
    secrets = []
    if args.private_notes:
        text = args.private_notes.read_text(encoding='utf-8')
        user = re.search(r'用户名：([^\s]+)', text)[1]
        password = re.search(r'密码：([^\s]+)', text)[1]
        secrets += [password.encode(), base64.b64encode(f'{user}:{password}'.encode())]
    if args.private_credentials:
        secrets += [str(v).encode() for v in load(args.private_credentials).values() if isinstance(v, str) and len(v) > 16]
    checks = verify(args.root)
    files = {}
    for path in sorted(args.root.rglob('*')):
        if path.is_file() and path.name not in {'verification-summary.json'}:
            raw = path.read_bytes()
            scan(raw, secrets, path.name)
            files[path.relative_to(args.root).as_posix()] = hashlib.sha256(raw).hexdigest()
    # Include the shareable narrative and runners in the private-value check too.
    for folder in (args.root.parent, Path(__file__).parent):
        for path in folder.glob('*'):
            if path.is_file():
                scan(path.read_bytes(), secrets, path.name)
    result = {'evidence_consistent': True, 'e13_gate_passed': False, 'checks': checks,
        'private_value_scan': 'passed' if secrets else 'not configured', 'files': files,
        'limits': 'Offline checks recorded observations and artifact bytes; does not re-run services or claim all C1-C8 passed.'}
    (args.root / 'verification-summary.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'files'}, indent=2))
    print('Files verified:', len(files))


if __name__ == '__main__':
    main()
