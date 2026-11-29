"""Read-only B07 source compatibility check, NOT a deployed B07/E12 acceptance run."""
import argparse
import copy
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
import threading
from urllib.parse import urlsplit
import uuid

from api import Store, digest
from worker import save


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--b-root', type=Path, required=True)
    parser.add_argument('--smoke', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out, smoke = args.out.resolve(), args.smoke.resolve()
    out.mkdir(parents=True, exist_ok=False)
    sys.path.insert(0, str(args.b_root.resolve() / 'services/md-fixer'))
    from mdfixer.patch import generate_patch
    b_commit = subprocess.check_output(['git', '-C', str(args.b_root), 'rev-parse', 'HEAD'], text=True).strip()
    report = json.loads((smoke / 'include-report.json').read_text())
    request = json.loads((smoke / 'include/request.json').read_text())
    target = report['repository']['commit']
    project = out / 'b-patch-input'
    subprocess.run(['git', 'clone', str(smoke / 'git-http/repo.git'), str(project)], check=True, capture_output=True)
    subprocess.run(['git', '-C', str(project), 'checkout', '--detach', target], check=True, capture_output=True)
    before = (project / 'Makefile').read_bytes()
    generated = generate_patch(project, report, commit=target, configuration_id=report['configuration_id'])
    assert generated.git_patch and (project / 'Makefile').read_bytes() == before
    (out / 'candidate.patch').write_text(generated.git_patch)
    # Restore only this smoke fixture's HTTP listener so the recheck runner can clone it.
    url = urlsplit(report['repository']['url'])
    if url.hostname != '127.0.0.1':
        raise ValueError('This compatibility helper only serves its local smoke fixture')
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_):
            pass
    http = ThreadingHTTPServer(('127.0.0.1', url.port), functools.partial(Quiet, directory=str(smoke / 'git-http')))
    threading.Thread(target=http.serve_forever, daemon=True).start()
    current = copy.deepcopy(request)
    current['job_type'] = 'FULL_CHECK'
    for key in ('base_commit', 'baseline'):
        current['input'].pop(key)
    folder = out / ('job-' + uuid.uuid4().hex)
    save(folder / 'request.json', current)
    (folder / 'candidate.patch').write_text(generated.git_patch)
    store = Store(out / 'states', [current['input']['environment']['image']], [report['repository']['url']])
    try:
        checked = store.run_job(folder, {**current, 'job_id': folder.name})
    finally:
        store.pool.shutdown()
        http.shutdown()
        http.server_close()
    final = json.loads((folder / 'evidence/report.json').read_text())
    assert not any(f['type'] == 'MISSING' for f in final['findings'])
    result = {'passed': True, 'b_source_commit': b_commit, 'target_commit': target,
              'producer_job_id': report['producer_job_id'], 'report_sha256': digest((smoke / 'include-report.json').read_bytes()),
              'b_patch_generated': True, 'b_patch_input_unchanged': True,
              'independent_recheck': checked, 'missing_remaining': 0,
              'remaining_findings': final['findings'],
              'scope': 'B07 source generate_patch + real A07 container recheck; NOT deployed B07 service or DRAFT'}
    save(out / 'result.json', result)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
