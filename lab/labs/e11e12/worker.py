"""Container-only E12 detection adapter; reuses E6 and E8-E11 analyzers."""
import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def repair_report(project, request, current, job_id):
    """Convert observations, never a pre-written oracle, to B07 ERROR_REPORT 1.0."""
    data = request['input']
    lines = (project / 'Makefile').read_text().splitlines()
    items = []
    for index, finding in enumerate(current['findings'], 1):
        matches = [(n, line.strip()) for n, line in enumerate(lines, 1)
                   if re.match(r'^' + re.escape(finding['target']) + r'\s*:', line)]
        if len(matches) != 1:
            raise ValueError('UNSUPPORTED: finding requires one explicit Makefile rule')
        number, declaration = matches[0]
        items.append({**finding, 'finding_id': f'finding-{index}',
                      'commit': data['commit'], 'configuration_id': data['configuration_id'],
                      'detector': 'ECHECKER' if request['job_type'] == 'INCREMENTAL_CHECK' else 'BUILDCHECKER',
                      'position': {'file': 'Makefile', 'line': number, 'declaration': declaration}})
    return {'schema_version': '1.0', 'repository': data['repository'],
            'configuration_id': data['configuration_id'], 'producer_job_id': job_id, 'findings': items}


def detect(work):
    # Imports live in the toolchain container, not the HTTP host process.
    from e11_a import project_graph, findings
    from lab import scan

    request = json.loads((work / 'request.json').read_text())
    data = request['input']
    project, evidence = work / 'repo', work / 'evidence'
    evidence.mkdir()
    candidate = work / 'candidate.patch'
    if candidate.is_file():
        for flags in (['--check'], []):
            subprocess.run(['git', 'apply', *flags, str(candidate)], cwd=project, check=True,
                           capture_output=True, text=True, timeout=30)
    if {p.name for p in project.glob('*.c')} != {'main.c', 'helper.c'}:
        raise ValueError('UNSUPPORTED: teaching profile requires main.c and helper.c at repository root')
    if any(p.is_symlink() for p in project.rglob('*')):
        raise ValueError('UNSUPPORTED: symlink in repository')
    timeout = data['build'].get('timeout_seconds', 120)
    # Call the existing detector with the request's explicit configuration.
    from buildchecker.fullcheck import full_check
    reference = full_check(project, evidence / 'full', data['build']['clean_command'],
                           data['build']['build_command'], timeout)
    if reference['status'] == 'TIMED_OUT':
        raise TimeoutError(reference.get('error', 'Full scan timed out'))
    if reference['status'] != 'SUCCEEDED':
        raise ValueError(reference.get('error', 'FULL_CHECK_FAILED'))
    actual = project_graph(json.loads((evidence / 'full/actual-graph.json').read_text()))
    declared = project_graph(json.loads((evidence / 'full/declared-graph.json').read_text()))
    if request['job_type'] == 'INCREMENTAL_CHECK':
        old = json.loads((work / 'baseline.json').read_text())
        if (old['commit'] != data['base_commit'] or old['configuration_id'] != data['configuration_id']
                or old['repository_url'] != data['repository']['url']):
            raise ValueError('STALE_REPORT')
        current = scan(project, old)
    else:
        current = scan(project)
    comparison = {'actual_equal': actual == current['actual'],
                  'declared_equal': declared == current['declared'],
                  'findings_equal': findings(reference['findings']) == findings(current['findings'])}
    if not all(comparison.values()):
        raise ValueError('INCREMENTAL_FULL_MISMATCH')
    # Baseline actual always originates in strace, not just GCC's dependency output.
    current.update(actual=actual, configuration_id=data['configuration_id'],
                   repository_url=data['repository']['url'])
    save(evidence / 'cache.json', current)
    save(evidence / 'report.json', repair_report(project, request, current, work.name))
    save(evidence / 'comparison.json', comparison)
    verify = data['build'].get('verify_command')
    if verify:
        output = subprocess.run(['/bin/sh', '-lc', verify], cwd=evidence / 'full/project',
                                capture_output=True, text=True, timeout=timeout)
        (evidence / 'verify.log').write_text(output.stdout + output.stderr)
        if output.returncode:
            raise ValueError('VERIFY_FAILED')
    return {'reused': current['reused'], 'refreshed': current['refreshed'],
            'added': current['added'], 'resolved': current['resolved'], 'comparison': comparison,
            'patch_sha256': hashlib.sha256(candidate.read_bytes()).hexdigest() if candidate.is_file() else None}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('work', type=Path)
    args = parser.parse_args()
    try:
        output = {'status': 'SUCCEEDED', 'output': detect(args.work)}
    except Exception as exc:
        timed_out = isinstance(exc, (TimeoutError, subprocess.TimeoutExpired))
        output = {'status': 'TIMED_OUT' if timed_out else 'FAILED',
                  'error': {'code': 'EXEC_4002' if timed_out else 'ANALYSIS_5001', 'message': str(exc)}}
    save(args.work / 'worker-result.json', output)
    raise SystemExit(0 if output['status'] == 'SUCCEEDED' else 1)
