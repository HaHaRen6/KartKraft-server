"""Generate or verify this project's local file manifest; does not package or publish."""
import argparse
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'SHA256SUMS.txt'


def inventory():
    result = {}
    for item in ROOT.rglob('*'):
        relative = item.relative_to(ROOT)
        if (not item.is_file() or item == MANIFEST
                or relative.parts[0] in ('runs', '.git')
                or relative.parts[:2] == ('dev', 'local-evidence')
                or '__pycache__' in relative.parts
                or '.pytest_cache' in relative.parts
                or item.suffix in ('.pyc', '.pyo')):
            continue
        with item.open('rb') as stream:
            result[relative.as_posix()] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return dict(sorted(result.items()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Verify without changing files')
    args = parser.parse_args()
    actual = inventory()
    if args.check:
        if not MANIFEST.is_file():
            raise SystemExit('Missing SHA256SUMS.txt; generate it first.')
        expected = {}
        for line in MANIFEST.read_text(encoding='utf-8-sig').splitlines():
            if line and not line.startswith('#'):
                digest, name = line.split('  ', 1)
                expected[name] = digest
        changed = [name for name in sorted(actual.keys() | expected.keys())
                   if actual.get(name) != expected.get(name)]
        if changed:
            print('\n'.join('CHANGED / ADDED / MISSING: ' + name for name in changed))
            raise SystemExit(1)
        print(f'PASS: {len(actual)} project files match SHA256SUMS.txt.')
    else:
        header = '# Local development snapshot. Excludes runs, dev/local-evidence, Git and Python caches.\n'
        MANIFEST.write_text(header + ''.join(f'{digest}  {name}\n' for name, digest in actual.items()), encoding='utf-8')
        print(f'Wrote {len(actual)} file hashes. No archive created or published.')


if __name__ == '__main__':
    main()
