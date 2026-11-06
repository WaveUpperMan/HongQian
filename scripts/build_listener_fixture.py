"""Build an immutable self-authored anonymous-listener APK regression fixture.

Uses the existing pinned Android tools. Source is a test oracle; only the APK is
supplied to the converter. This is not an external real-application success.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'fixtures/android/listener_counter'


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build(output):
    output = Path(output).resolve()
    if os.name == 'nt' and output.drive.lower() != 'd:':
        raise ValueError('Use an output directory on D:')
    if not output.is_relative_to(ROOT) and not str(output).isascii():
        raise ValueError('External output paths must be ASCII for Windows aapt2')
    output.mkdir(parents=True, exist_ok=False)
    build_tools = ROOT / 'tools/android/build-tools/android-16'
    platform = ROOT / 'tools/android/platforms/android-35/android.jar'
    key = ROOT / 'tools/android/fixture-debug.p12'
    record = {'fixture': 'listener_counter', 'scope': 'SELF_AUTHORED_REGRESSION_FIXTURE',
              'external_real_application': False, 'device_execution': False,
              'started_utc': datetime.now(timezone.utc).isoformat(), 'passed': False,
              'python': sys.version, 'builder_sha256': sha(__file__),
              'commands': [], 'source': [], 'artifacts': []}

    def save():
        (output / 'build-result.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    def run(args, *, timeout=120):
        # Keep aapt2 arguments ASCII/relative without moving the user's checkout.
        command = [str(a.relative_to(ROOT)) if isinstance(a, Path) and a.is_relative_to(ROOT) else str(a) for a in args]
        index = len(record['commands']) + 1
        entry = {'argv': command, 'cwd': str(ROOT), 'started_utc': datetime.now(timezone.utc).isoformat()}
        record['commands'].append(entry)
        save()
        try:
            cp = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=timeout)
            returncode, stdout, stderr = cp.returncode, cp.stdout, cp.stderr
        except subprocess.TimeoutExpired as exc:
            returncode, stdout, stderr = None, exc.stdout or b'', exc.stderr or b''
            entry['timed_out'] = True
        for stream, data in [('stdout', stdout), ('stderr', stderr)]:
            path = output / f'command-{index:02d}.{stream}.log'
            path.write_bytes(data)
            entry[stream] = {'path': str(path), 'sha256': sha(path)}
        entry.update(returncode=returncode, finished_utc=datetime.now(timezone.utc).isoformat())
        save()
        if returncode != 0:
            raise RuntimeError(f'Command {index} failed with exit {returncode}; original output preserved')
        return stdout.decode('utf-8', errors='replace').strip() + stderr.decode('utf-8', errors='replace').strip()

    try:
        for path in (build_tools / 'aapt2.exe', build_tools / 'lib/d8.jar', platform, key):
            if not path.is_file():
                raise FileNotFoundError('Required existing tool/test key missing: ' + str(path))
        record['source'] = [{'path': str(p.relative_to(ROOT)), 'sha256': sha(p), 'bytes': p.stat().st_size}
                            for p in sorted(SOURCE.rglob('*')) if p.is_file()]
        record['tool_files'] = [{'path': str(p), 'sha256': sha(p)} for p in (build_tools / 'aapt2.exe', build_tools / 'lib/d8.jar', platform)]
        save()
        record['versions'] = {
            'java': run(['java', '-version']), 'javac': run(['javac', '-version']),
            'aapt2': run([build_tools / 'aapt2.exe', 'version']),
            'd8': run(['java', '-cp', build_tools / 'lib/d8.jar', 'com.android.tools.r8.D8', '--version']),
        }
        for name in ('generated', 'classes', 'dex'):
            (output / name).mkdir()
        run([build_tools / 'aapt2.exe', 'compile', '--dir', SOURCE / 'res', '-o', output / 'resources.zip'])
        run([build_tools / 'aapt2.exe', 'link', '-o', output / 'unsigned.apk', '--manifest', SOURCE / 'AndroidManifest.xml',
             '-I', platform, '--java', output / 'generated', '--min-sdk-version', '21', '--target-sdk-version', '28', output / 'resources.zip'])
        run(['javac', '-encoding', 'UTF-8', '-source', '8', '-target', '8', '-classpath', platform,
             '-d', output / 'classes', *sorted((output / 'generated').rglob('*.java')), *sorted((SOURCE / 'src').rglob('*.java'))])
        run(['java', '-cp', build_tools / 'lib/d8.jar', 'com.android.tools.r8.D8', '--lib', platform, '--min-api', '21',
             '--output', output / 'dex', *sorted((output / 'classes').rglob('*.class'))])
        apk = output / 'listener-counter.apk'
        shutil.copy2(output / 'unsigned.apk', apk)
        with zipfile.ZipFile(apk, 'a') as z:
            z.write(output / 'dex/classes.dex', 'classes.dex')
        # Reuse the existing self-authored fixture-only key, never the user's HarmonyOS identity.
        run(['jarsigner', '-keystore', key, '-storepass', 'android', '-keypass', 'android', apk, 'fixture'])
        run(['jarsigner', '-verify', apk])
        with zipfile.ZipFile(apk) as z:
            assert z.read('classes.dex').startswith(b'dex\n')
            assert not z.read('AndroidManifest.xml').lstrip().startswith(b'<')
            assert not any(n.startswith('lib/') for n in z.namelist())
        record['artifacts'].append({'path': str(apk), 'sha256': sha(apk), 'bytes': apk.stat().st_size})
        record['passed'] = True
    except (OSError, ValueError, RuntimeError, AssertionError, subprocess.SubprocessError) as exc:
        record['error'] = str(exc)
    record['finished_utc'] = datetime.now(timezone.utc).isoformat()
    save()
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, help='New output directory on D:, never overwrite old results')
    args = parser.parse_args()
    result = build(args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
