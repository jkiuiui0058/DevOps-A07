"""在临时 Git 快照上运行 E11，或对打过补丁的 target 做独立全量复检。"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

DEMO = Path(__file__).resolve().parent
FIXER = DEMO.parent / 'B07/services/md-fixer'
LABS = DEMO.parent / 'lab/labs'
PROFILE = LABS / 'e8e10'
sys.dont_write_bytecode = True
sys.path[:0] = [str(LABS / 'e11e12'), str(PROFILE),
                str(PROFILE / 'environment/services/buildchecker')]

import e11_a
from lab import commit, run, scan


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def check(label, report, expected):
    # 检查完整报告，避免 E11 的双目标投影掩盖其他缺陷。
    found = [f"{f['type']}({f['target']},{f['dependency']})" for f in report['findings']]
    print(f"{label}：{len(found)} 个缺陷", *found)
    if found != expected:
        raise ValueError(f'{label} 期望 {expected}，实际 {found}')


def compare(work):
    repo = shutil.copytree(DEMO / 'base', work / 'repo')
    for role in ('AUTHOR', 'COMMITTER'):
        os.environ[f'GIT_{role}_NAME'] = 'A07 Demo'
        os.environ[f'GIT_{role}_EMAIL'] = 'demo@localhost'
    run(['git', 'init'], repo)
    base = commit(repo, 'demo/base')
    run(['git', 'rm', '-r', '.'], repo)
    shutil.copytree(DEMO / 'target', repo, dirs_exist_ok=True)
    target = commit(repo, 'demo/target')

    out = work / 'e11'
    result = e11_a.execute(repo, base, target, out)
    expected = ['MISSING(main.o,policy.h)']
    check('基线全量 (strace)', load(out / 'baseline-full/findings.json'), [])
    current = load(out / 'incremental-report.json')
    check('目标增量', current, expected)
    print(f"base → target：复用 reused={result['reused']}，重算 refreshed={result['refreshed']}")
    check('目标全量对照 (strace)', load(out / 'target-full/findings.json'), expected)
    print('E11 对照：', result['checks'])

    # 新增头文件改变头文件集合，保守全量刷新；同快照则完整复用。
    warm = scan(out / 'target-project', current)
    print(f"target → target：复用 reused={warm['reused']}，重算 refreshed={warm['refreshed']}")
    if sorted(warm['reused']) != ['helper.o', 'main.o'] or warm['refreshed']:
        raise ValueError('同一目标快照未完整命中缓存')
    check('热缓存复扫', warm, expected)

    # 独立临时副本：头文件已存在，仅 main.c 新增引用。
    selective = shutil.copytree(DEMO / 'base', work / 'selective')
    shutil.copy2(DEMO / 'target/policy.h', selective / 'policy.h')
    run(['git', 'init'], selective)
    commit(selective, 'demo/existing-header-base')
    baseline = scan(selective)
    check('已有未引用 policy.h 基线', baseline, [])
    shutil.copy2(DEMO / 'target/main.c', selective / 'main.c')
    commit(selective, 'demo/reference-existing-header')
    incremental = scan(selective, baseline)
    if incremental['refreshed'] != ['main.o'] or incremental['reused'] != ['helper.o']:
        raise ValueError('已有头文件场景未仅重算 main.o、复用 helper.o')
    for field in ('actual', 'declared', 'findings'):
        if incremental[field] != current[field]:
            raise ValueError(f'已有头文件场景与 target 的 {field} 不同')
    print('已有 policy.h → 修改 main.c：仅重算 main.o、复用 helper.o；结果与 target 相同（断言通过）')
    return repo, current


def repair(work, repo, current):
    if not (FIXER / 'mdfixer/patch.py').is_file():
        raise FileNotFoundError(f'缺少 B07 md-fixer：{FIXER}')
    sys.path.insert(0, str(FIXER))
    from mdfixer.patch import generate_patch

    # E11 已与 BuildChecker 全量结果对照；按 ERROR_REPORT 1.0 补齐声明位置和身份。
    sha = current['commit']
    lines = (repo / 'Makefile').read_text(encoding='utf-8').splitlines()
    findings = []
    for i, finding in enumerate(current['findings'], 1):
        target = finding['target']
        line, = [n for n, text in enumerate(lines, 1) if text.startswith(target + ':')]
        findings.append({**finding, 'finding_id': f'e11-{i}', 'commit': sha,
                         'detector': 'BUILDCHECKER',
                         'position': {'file': 'Makefile', 'line': line,
                                      'declaration': lines[line - 1].strip()}})
    report = {
        'schema_version': '1.0', 'configuration_id': current['profile'],
        # 临时仓库没有远端，URL 仅作协议标识。
        'repository': {'url': 'https://example.invalid/a07-demo.git', 'commit': sha},
        'findings': findings,
    }
    diff = generate_patch(repo, report).git_patch
    if not diff.strip():
        raise ValueError('B07 未生成补丁')
    print('B07 generate_patch：', diff, sep='\n', end='', flush=True)
    patch = work / 'b07.patch'
    patch.write_bytes(diff.encode('utf-8'))
    recheck(work, patch)
    print(run(['bash', 'fixture.sh', str(patch.resolve())], DEMO), end='')


def recheck(work, patch):
    project = shutil.copytree(DEMO / 'target', work / 'target')
    run(['git', 'apply', str(patch.resolve(strict=True))], project)
    out = work / 'fixed-full'
    check('补丁后全量复检 (strace)', e11_a.full(project, out), [])
    actual = e11_a.project_graph(load(out / 'actual-graph.json'))
    print('实际依赖：', actual)
    if 'policy.h' not in actual['main.o']:
        raise ValueError('复检未观测到 main.o 读取 policy.h')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('patch', nargs='?', type=Path)
    mode.add_argument('--repair', action='store_true', help='运行 E11，用 B07 生成补丁并复检和验证构建')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='a07-check-') as tmp:
        if args.patch:
            recheck(Path(tmp), args.patch)
        else:
            repo, current = compare(Path(tmp))
            if args.repair:
                repair(Path(tmp), repo, current)
    print('全部断言通过')
