"""Export tracked source and explicitly selected evidence with SHA-256 receipts.

No SDK/cache, private keys or third-party APKs are gathered automatically.
The archive is a local review artifact, not a competition upload.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED = {'.git', '.venv', '.hvigor', 'oh_modules', '__pycache__', '.pytest_cache', 'toolchain'}
PRIVATE = {'.p12', '.p7b', '.pem', '.key', '.csr', '.cer', '.jks', '.keystore'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def package(destination, evidence):
    destination = Path(destination).resolve()
    if destination.exists():
        raise FileExistsError('Choose a new archive path')
    files = {}
    tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode('utf-8').split('\0')
    for relative in filter(None, tracked):
        path = ROOT / relative
        if path.is_file() and not path.is_symlink():
            files['source/' + Path(relative).as_posix()] = path
    for index, directory in enumerate(evidence, 1):
        directory = Path(directory).resolve()
        if not directory.is_dir() or directory.is_symlink():
            raise ValueError('Evidence root must be an existing directory: ' + str(directory))
        for path in directory.rglob('*'):
            relative = path.relative_to(directory)
            if (not path.is_file() or path.is_symlink() or EXCLUDED.intersection(relative.parts)
                    or path.suffix.lower() in PRIVATE or path.name == 'local.properties'):
                continue
            files[f'evidence/{index:02d}-{directory.name}/' + relative.as_posix()] = path
    # Apply exclusions to tracked files as well, to guard accidental key staging.
    files = {name: p for name, p in files.items() if p.suffix.lower() not in PRIVATE
             and p.name != 'local.properties' and not EXCLUDED.intersection(Path(name).parts)}
    if sum(p.stat().st_size for p in files.values()) > 300 * 1024 * 1024:
        raise ValueError('Evidence exceeds 300 MiB; explicitly select smaller roots')
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    diff = subprocess.check_output(['git', 'diff', '--binary', 'HEAD'], cwd=ROOT)
    records = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(files.items()):
            data = path.read_bytes()
            archive.writestr(name, data)
            records.append({'path': name, 'bytes': len(data), 'sha256': sha(data)})
        archive.writestr('working-tree.patch', diff)
        records.append({'path': 'working-tree.patch', 'bytes': len(diff), 'sha256': sha(diff)})
        manifest = {'created_utc': datetime.now(timezone.utc).isoformat(), 'git_commit': commit,
                    'working_tree_patch_included': True, 'files': records,
                    'scope': 'Local source and selected evidence; not submitted or published',
                    'limitations': 'Original logs retain their original absolute paths. This is an integrity inventory, not cryptographic attestation.'}
        encoded = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
        archive.writestr('evidence-manifest.json', encoded)
    with zipfile.ZipFile(destination) as archive:
        assert archive.testzip() is None
        assert len(archive.namelist()) == len(records) + 1
        for record in records:
            assert sha(archive.read(record['path'])) == record['sha256'], record['path']
    receipt = {'archive': str(destination), 'bytes': destination.stat().st_size,
               'sha256': sha(destination.read_bytes()), 'verified_files': len(records),
               'manifest_sha256': sha(encoded), 'git_commit': commit}
    destination.with_suffix(destination.suffix + '.receipt.json').write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    parser.add_argument('--evidence', action='append', default=[], help='Explicit evidence directory; repeat to include several')
    args = parser.parse_args()
    print(json.dumps(package(args.out, args.evidence), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
