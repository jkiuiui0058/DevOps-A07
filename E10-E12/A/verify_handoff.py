"""Recheck A's three original archives in disposable historical source trees."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile


ARCHIVES = (
    ('E10', 'lab/work/e10-20261126T173432Z/evidence.tar.gz',
     '888db746563662c48624973b76e325a6fe653eba72616b83db7ce318ba8f67d7'),
    ('E11', 'E11/241098114/e11-a-241098114-v1.tar.gz',
     'a131e7c6627ae8bab91b32f49123fe21569bf105837dc7863c343488e77d0fce'),
    ('E12', 'E12/241098114/e12-evidence-v1.tar.gz',
     '1cc61ba3180f3db862e34f47069ec8810c54b41cdd64808dd7f7340fecca107c'),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if not hasattr(tarfile, 'data_filter'):
        parser.error('Python with tarfile data_filter is required (use Python 3.12+)')
    results = {}
    for stage, relative, expected in ARCHIVES:
        archive = args.root / relative
        actual = hashlib.sha256(archive.read_bytes()).hexdigest()
        if actual != expected:
            raise ValueError(stage + ' archive hash mismatch')
        with tempfile.TemporaryDirectory(prefix='a07-evidence-') as temporary:
            root = Path(temporary)
            if stage == 'E10':
                shutil.copyfile(archive, root / archive.name)
                shutil.copyfile(archive.parent / 'archive-sha256.txt', root / 'archive-sha256.txt')
                original = (archive.parent / 'verify-evidence.py').read_text(encoding='utf-8')
                lines = original.splitlines(keepends=True)
                if not lines[4].startswith('P=Path('):
                    raise ValueError('Unexpected E10 verifier layout')
                # Only the disposable copy's hard-coded location changes.
                lines[4] = 'P=Path(__file__).resolve().parent\n'
                script = root / 'verify-evidence.py'
                script.write_text(''.join(lines), encoding='utf-8')
            else:
                folder = root / stage / '241098114'
                raw = folder / 'raw'
                raw.mkdir(parents=True)
                with tarfile.open(archive) as saved:
                    saved.extractall(raw, filter='data')
                source = 'source.tar.gz' if stage == 'E11' else 'source-final.tar.gz'
                with tarfile.open(raw / source) as saved:
                    saved.extractall(root, filter='data')
                for name in (archive.name, 'result.json', 'verify_evidence.py'):
                    shutil.copyfile(archive.parent / name, folder / name)
                script = folder / 'verify_evidence.py'
            completed = subprocess.run(
                [sys.executable, str(script)], cwd=root, capture_output=True,
                text=True, encoding='utf-8', timeout=180,
                env={**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONUTF8': '1'})
            if completed.returncode:
                raise RuntimeError(stage + ' historical verification failed:\n' + completed.stderr)
            detail = json.loads(completed.stdout)
            if detail.get('passed') is not True:
                raise ValueError(stage + ' verifier did not report success')
            results[stage] = {'archive_sha256': actual, 'passed': True,
                              'verification': detail}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open('x', encoding='utf-8') as output:
        json.dump({'passed': True, 'scope': 'offline historical evidence only',
                   'stages': results}, output, ensure_ascii=False, indent=2)
    print('PASS: E10/E11/E12 original archives and isolated historical verification')


if __name__ == '__main__':
    main()
