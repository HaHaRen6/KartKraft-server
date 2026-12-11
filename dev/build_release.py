"""Build a source archive and a local Windows test package from the version tag."""

import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
DEV_ARTIFACTS = ROOT / 'dev/local-evidence'
RUNTIME_ROOT_FILES = {'LICENSE_PYTHON.txt', 'python.exe', 'pythonw.exe', 'python313._pth', 'python313.zip'}
VENDOR_ITEMS = {'frida', 'frida-17.26.3.dist-info', 'ordlookup', 'pefile.py', 'peutils.py',
                'pefile-2024.8.26.dist-info'}
TCL_ITEMS = {'tcl8', 'tcl8.6', 'tk8.6'}
LOCAL_SOURCE_ITEMS = {'runs', 'runtime', 'config', 'settings.json', 'KartKraftServer.exe', 'SHA256SUMS.txt'}
LOCAL_SOURCE_DIRS = {('dev', 'history'), ('dev', 'local-evidence'), ('docs', 'history'), ('docs', 'design')}


def runtime_member(relative):
    parts = relative.parts
    if '__pycache__' in parts or relative.suffix in ('.pyc', '.pyo'):
        return False
    if len(parts) == 1:
        return relative.name in RUNTIME_ROOT_FILES or relative.suffix == '.dll'
    if parts[0] == 'DLLs':
        return len(parts) == 2 and relative.suffix == '.pyd'
    if parts[0] == 'tcl':
        return parts[1] in TCL_ITEMS
    return parts[0] == 'vendor' and parts[1] in VENDOR_ITEMS


def main():
    version = (ROOT / 'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('VERSION must contain three numeric components')
    tag = 'v' + version
    subprocess.run(['git', 'rev-parse', '--verify', tag + '^{commit}'], cwd=ROOT, check=True)
    destination = DEV_ARTIFACTS / ('release-' + version)
    if destination.exists():
        raise FileExistsError(destination)
    DEV_ARTIFACTS.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='release build ', dir=DEV_ARTIFACTS) as temporary:
        build = Path(temporary)
        out = build / 'artifacts'
        out.mkdir()
        artifacts = build_archives(version, tag, build, out)
        if not out.resolve().is_relative_to(DEV_ARTIFACTS.resolve()) or destination.parent.resolve() != DEV_ARTIFACTS.resolve():
            raise ValueError('Release output must stay in dev/local-evidence')
        out.rename(destination)
    for artifact in artifacts:
        print(destination / artifact.name)


def build_archives(version, tag, build, out):
    project = 'kartkraft-server-' + version
    source_zip = out / (project + '-source.zip')
    windows_zip = out / (project + '-windows-x64-local-test.zip')
    subprocess.run(['git', 'archive', '--format=zip', '--prefix=' + project + '/',
                    '--output=' + str(source_zip), tag], cwd=ROOT, check=True)

    with tempfile.TemporaryDirectory(prefix='release check ', dir=build) as stage:
        stage_root = Path(stage).resolve()
        package = stage_root / project
        with ZipFile(source_zip) as source:
            source_files = [Path(entry.filename).relative_to(project) for entry in source.infolist()
                            if not entry.is_dir()]
            for rel in source_files:
                if (rel.parts[0] in LOCAL_SOURCE_ITEMS or rel.parts[:2] in LOCAL_SOURCE_DIRS or
                        rel == Path('docs/CONSOLIDATION.md')):
                    raise ValueError(f'Local file in source tag: {rel}')
            source.extractall(stage_root)
        if (package / 'VERSION').read_text(encoding='utf-8').strip() != version:
            raise ValueError('VERSION differs from the tagged version')

        runtime = ROOT / 'runtime'
        runtime_files = []
        for item in sorted(runtime.rglob('*')):
            relative = item.relative_to(runtime)
            if item.is_file() and runtime_member(relative):
                if not item.resolve().is_relative_to(runtime.resolve()):
                    raise ValueError(f'Runtime file points outside the runtime directory: {relative}')
                runtime_files.append(Path('runtime') / relative)
        if not runtime_files:
            raise FileNotFoundError('Prepare the local runtime before building the Windows package')

        subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                        str(package / 'scripts/Rebuild-Launcher.ps1')], cwd=package, check=True)
        files = [(package / rel, rel) for rel in (*source_files, Path('KartKraftServer.exe'))]
        files.extend((ROOT / rel, rel) for rel in runtime_files)

        with ZipFile(windows_zip, 'x', ZIP_DEFLATED, compresslevel=6) as archive:
            manifest = ['# SHA256 file hashes for the Windows test package.\n']
            for path, relative in sorted(files, key=lambda pair: pair[1].as_posix()):
                with path.open('rb') as stream:
                    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                manifest.append(f'{digest}  {relative.as_posix()}\n')
                archive.write(path, (Path(project) / relative).as_posix())
            archive.writestr(project + '/SHA256SUMS.txt', ''.join(manifest))

    checksums = []
    for artifact in (source_zip, windows_zip):
        with ZipFile(artifact) as archive:
            if (bad_member := archive.testzip()) is not None:
                raise ValueError(f'Corrupt archive member: {bad_member}')
        with artifact.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        checksums.append(f'{digest}  {artifact.name}\n')
    (out / 'SHA256SUMS.txt').write_text(''.join(checksums), encoding='ascii')
    return source_zip, windows_zip


if __name__ == '__main__':
    sys.exit(main())
