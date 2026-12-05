"""A07-side Docker recheck of the patch rejected by B07; no B07 code is changed."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid


def save(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def container_check(project):
    def run(args):
        p = subprocess.run(args, cwd=project, capture_output=True, text=True, timeout=120)
        records.append({'args': args, 'returncode': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr})
        assert p.returncode == 0, records[-1]
        return p.stdout.strip()
    records = []
    header = project / 'policy.h'
    original = header.read_text()
    try:
        run(['make', 'clean'])
        run(['make', 'app'])
        run(['make', 'verify'])
        before = run(['./app'])
        old_mtime = (project / 'main.o').stat().st_mtime_ns
        time.sleep(1.1)
        assert '#define POLICY_CORRECTION 3' in original
        header.write_text(original.replace('#define POLICY_CORRECTION 3', '#define POLICY_CORRECTION 5'))
        run(['make', 'app'])
        after = run(['./app'])
        rebuilt = (project / 'main.o').stat().st_mtime_ns > old_mtime
        assert before == '25' and after == '27' and rebuilt
        result = {'passed': True, 'before_output': before, 'after_output': after,
            'macro_new_value': '5', 'expected_output': '27', 'main_object_rebuilt': rebuilt,
            'commands': records}
        save(project.parent / 'program-recheck.json', result)
        print(json.dumps(result, indent=2))
    finally:
        header.write_text(original)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--container', type=Path)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--request', type=Path)
    parser.add_argument('--response', type=Path)
    parser.add_argument('--runner-root', type=Path)
    args = parser.parse_args()
    if args.container:
        container_check(args.container)
        return
    sys.path.insert(0, str(args.runner_root))
    from api import Store
    request = json.loads(args.request.read_text())
    response = json.loads(args.response.read_text())
    patch = response['output']['rejected_candidates'][0]['patch']
    request['input'].update(commit=response['input']['commit'], repository=response['input']['repository'])
    request['input']['idempotency_key'] = 'independent-' + uuid.uuid4().hex
    request.update(job_id='job-' + uuid.uuid4().hex, trace_id='trace-e13-independent-' + uuid.uuid4().hex)
    args.out.mkdir(parents=True, exist_ok=False)
    folder = args.out / request['job_id']
    folder.mkdir()
    save(folder / 'request.json', request)
    (folder / 'candidate.patch').write_text(patch)
    image = request['input']['environment']['image']
    store = Store(args.out / 'state', [image], [request['input']['repository']['url']])
    try:
        result = store.run_job(folder, request)
    finally:
        store.pool.shutdown()
    report = json.loads((folder / 'evidence/report.json').read_text())
    assert report['findings'] == []
    command = ['docker', 'run', '--rm', '--user', '0:0', '--network', 'none', '--cpus', '2', '--memory', '1g',
        '--pids-limit', '256', '-v', str(folder) + ':/job',
        '-v', str(Path(__file__).resolve()) + ':/verify.py:ro', '--entrypoint', 'python3',
        image, '/verify.py', '--container', '/job/repo']
    p = subprocess.run(command, capture_output=True, text=True, timeout=180)
    (folder / 'program-recheck.log').write_text(p.stdout + p.stderr)
    assert p.returncode == 0, 'Independent program check failed; see program-recheck.log'
    summary = {'passed': True, 'scope': 'A07 Docker worker plus independent header-change rebuild; not a hosted B07 success',
        'source_b07_job_id': response['job_id'], 'sample_commit': response['input']['commit'],
        'patch_sha256': hashlib.sha256(patch.encode()).hexdigest(), 'findings': report['findings'],
        'comparison': result['comparison'], 'program': json.loads((folder / 'program-recheck.json').read_text()),
        'job_folder': folder.name, 'image': image}
    save(args.out / 'summary.json', summary)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
