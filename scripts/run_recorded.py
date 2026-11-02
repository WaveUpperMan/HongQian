"""Run one command into a fresh evidence directory, preserving failures too."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True)
    parser.add_argument('--cwd', default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument('--timeout', type=int, default=900)
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ['--'] else args.command
    if not command:
        parser.error('A command is required after --')
    output = Path(args.out).resolve()
    output.mkdir(parents=True, exist_ok=False)
    cwd = Path(args.cwd).resolve()
    record = {'argv': command, 'cwd': str(cwd), 'started_utc': datetime.now(timezone.utc).isoformat(),
              'python': sys.version, 'returncode': None}
    for key, git_args in [('git_head', ['rev-parse', 'HEAD']), ('git_status', ['status', '--short'])]:
        git = subprocess.run(['git', *git_args], cwd=cwd, capture_output=True, text=True, encoding='utf-8')
        record[key] = git.stdout.strip()
    def save():
        (output / 'execution.json').write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    save()
    env = os.environ.copy()
    env['PYTHONIOENCODING'] = 'utf-8'
    try:
        with (output / 'stdout.log').open('wb') as stdout, (output / 'stderr.log').open('wb') as stderr:
            result = subprocess.run(command, cwd=cwd, env=env, stdout=stdout, stderr=stderr, timeout=args.timeout)
        record['returncode'] = result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        record['error'] = str(exc)
    record['finished_utc'] = datetime.now(timezone.utc).isoformat()
    record['logs'] = {p.name: {'bytes': p.stat().st_size, 'sha256': hashlib.sha256(p.read_bytes()).hexdigest()}
                      for p in (output / 'stdout.log', output / 'stderr.log') if p.exists()}
    save()
    print(json.dumps({'evidence': str(output), 'returncode': record['returncode'],
                      **({'error': record['error']} if 'error' in record else {})}, ensure_ascii=False))
    return record['returncode'] if record['returncode'] is not None and 0 <= record['returncode'] < 256 else 1


if __name__ == '__main__':
    raise SystemExit(main())
