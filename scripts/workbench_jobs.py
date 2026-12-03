"""Persisted APK workbench runs. Device and build evidence belongs to one attempt."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import RLock
import time
import uuid
import zipfile

from verify_apk_case import (ROOT, converter_fingerprint, read_json, run_logged,
                             sha256, utc_now, verify_build_binding, write_json)
from verify_harmony_emulator import Device
from hongqian.inspection import MAX_APK_BYTES
from hongqian.toolchain import detect_ide

STAGES = ('inspect', 'convert', 'build', 'install', 'launch')
RUN_ID = re.compile(r'[0-9a-f]{32}')


class Conflict(ValueError):
    """The requested action is incompatible with the current run."""


@contextmanager
def own_workspace(root):
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.workbench.lock').open('a+b') as handle:
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('该记录目录已有操作台在运行。') from exc
        yield


def available_actions(run):
    if run['busy']:
        return []
    stages = run['stages']
    if stages['convert'] == 'passed':
        return ['launch'] if stages['build'] == 'passed' else ['build']
    if 'blocked' not in stages.values():
        return ['analyze']
    return []


def app_visible(node, bundle, inherited=None, visible=True):
    attrs = node.get('attributes', {})
    owner = attrs.get('bundleName') or inherited
    visible = visible and attrs.get('visible') not in (False, 'false')
    if visible and owner == bundle and attrs.get('visible') in ('true', True):
        return True
    return any(app_visible(child, bundle, owner, visible) for child in node.get('children', []))


def has_web_node(node, bundle, inherited=None):
    attrs = node.get('attributes', {})
    owner = attrs.get('bundleName') or inherited
    if owner == bundle and attrs.get('type') == 'Web':
        return True
    return any(has_web_node(child, bundle, owner) for child in node.get('children', []))


class Workspace:
    def __init__(self, root, target):
        self.root = Path(root).resolve()
        self.target = target
        self.lock = RLock()
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.runs = {}
        for path in self.root.glob('*/run.json'):
            if RUN_ID.fullmatch(path.parent.name):
                run = read_json(path)
                if run['id'] != path.parent.name:
                    raise ValueError('记录目录与任务编号不符：' + str(path))
                self.runs[run['id']] = run
                if run['busy'] and run['stages'][run['stage']] in ('running', 'queued'):
                    stage = run['stage']
                    self.update(run, stage=stage, result='interrupted', busy=False,
                                error='上次操作台退出时任务尚未完成，可重试。')
                elif run['busy']:
                    self.update(run, busy=False)

    def update(self, run, *, stage=None, result=None, files=None, **values):
        with self.lock:
            run.update(values)
            if stage:
                run['stage'] = stage
                run['stages'][stage] = result
            if files:
                run['files'].update(files)
            run['updated'] = utc_now()
            folder = self.root / run['id']
            temp = folder / 'run.new'
            write_json(temp, run)
            os.replace(temp, folder / 'run.json')
            with (folder / 'events.jsonl').open('a', encoding='utf-8') as log:
                log.write(json.dumps({'time': run['updated'], 'stage': run['stage'],
                                      'status': run['stages'][run['stage']], 'attempt': run.get('attempt'),
                                      'busy': run['busy'], 'error': run.get('error')}, ensure_ascii=False) + '\n')

    def view(self, ident):
        with self.lock:
            run = deepcopy(self.runs[ident])
        run['actions'] = available_actions(run)
        run['files'] = list(run['files'])
        run['directory'] = str(self.root / ident)
        return run

    def history(self):
        with self.lock:
            return [dict(id=r['id'], name=r['name'], created=r['created'], stage=r['stage'],
                         status=r['stages'][r['stage']], busy=r['busy'], mode=r.get('mode', 'strict'))
                    for r in sorted(self.runs.values(), key=lambda r: r['created'], reverse=True)]

    def _input_apk(self, run, folder):
        if run.get('source_apk'):
            return Path(run['source_apk'])
        return folder / 'input.apk'

    def create(self, name, stream, length, mode='strict'):
        if mode not in ('strict', 'hybrid'):
            raise ValueError('迁移模式须为 strict 或 hybrid。')
        if not (0 < length <= MAX_APK_BYTES):
            raise ValueError('APK 须在 1 字节至 100 MiB 之间；更大体积请使用本机路径导入。')
        if not name.lower().endswith('.apk') or len(name) > 255 or re.search(r'[\x00-\x1f/\\]', name):
            raise ValueError('请选择一个 .apk 文件。')
        ident = uuid.uuid4().hex
        folder = self.root / ident
        folder.mkdir(parents=True)
        digest = hashlib.sha256()
        remaining = length
        try:
            with (folder / 'input.apk').open('xb') as output:
                while remaining:
                    data = stream.read(min(remaining, 1024 * 1024))
                    if not data:
                        raise ValueError('APK 传输未完成，请重新选择文件。')
                    output.write(data)
                    digest.update(data)
                    remaining -= len(data)
        except (OSError, ValueError) as exc:
            write_json(folder / 'upload-interrupted.json', {'name': name, 'expected_bytes': length,
                       'received_bytes': length - remaining, 'recorded_at': utc_now(), 'error': str(exc)})
            raise
        run = {'id': ident, 'name': name, 'created': utc_now(), 'sha256': digest.hexdigest(),
               'size': length, 'mode': mode, 'files': {'record': 'run.json', 'events': 'events.jsonl'},
               'stages': dict.fromkeys(STAGES, 'pending'), 'stage': 'inspect', 'busy': False,
               'diagnostics': [], 'error': '', 'behavior': 'not_run', 'signing': 'not_run'}
        with self.lock:
            self.runs[ident] = run
            self.start(ident, 'analyze')
        return ident

    def create_local(self, apk_path, mode='hybrid'):
        if mode not in ('strict', 'hybrid'):
            raise ValueError('迁移模式须为 strict 或 hybrid。')
        raw_path = str(apk_path or '').strip().strip('"').strip("'")
        if not raw_path:
            raise ValueError('请输入本机 .apk 文件路径。')
        apk = Path(raw_path).expanduser().resolve()
        if not apk.is_file() or apk.suffix.lower() != '.apk':
            raise ValueError('本机文件不存在或不是 .apk 文件。')
        size = apk.stat().st_size
        if size <= 0:
            raise ValueError('APK 文件为空。')
        if mode == 'strict' and size > MAX_APK_BYTES:
            raise ValueError('该 APK 超过 100 MiB，严格模式不支持大包反编译；请切换为全面分层模式 (Hybrid)。')
        ident = uuid.uuid4().hex
        folder = self.root / ident
        folder.mkdir(parents=True)
        run = {'id': ident, 'name': apk.name, 'created': utc_now(), 'sha256': sha256(apk),
               'size': size, 'mode': mode, 'source_apk': str(apk),
               'files': {'record': 'run.json', 'events': 'events.jsonl'},
               'stages': dict.fromkeys(STAGES, 'pending'), 'stage': 'inspect', 'busy': False,
               'diagnostics': [], 'error': '', 'behavior': 'not_run', 'signing': 'not_run'}
        with self.lock:
            self.runs[ident] = run
            self.start(ident, 'analyze')
        return ident

    def start(self, ident, action):
        with self.lock:
            run = self.runs[ident]
            if action not in available_actions(run):
                raise Conflict('此阶段当前不可执行，请刷新任务状态。')
            stage = {'analyze': 'inspect', 'build': 'build', 'launch': 'install'}[action]
            attempt = action + '-' + uuid.uuid4().hex[:12]
            (self.root / ident / attempt).mkdir()
            if action == 'analyze':
                run['stages']['convert'] = 'pending'
            if action == 'launch':
                run['stages']['launch'] = 'pending'
                for name in ('screenshot', 'layout', 'launch', 'hdc'):
                    run['files'].pop(name, None)
            self.update(run, stage=stage, result='queued', busy=True, attempt=attempt, error='')
            self.pool.submit(self.execute, run, action, attempt)

    def execute(self, run, action, attempt):
        folder = self.root / run['id']
        output = folder / attempt
        try:
            self.update(run, stage=run['stage'], result='running')
            apk_file = self._input_apk(run, folder)
            if not apk_file.is_file() or sha256(apk_file) != run['sha256']:
                raise ValueError('保存的 APK 与导入时的哈希不符，请重新导入原包。')
            if action == 'analyze':
                self.analyze(run, folder, output)
            elif action == 'build':
                self.build(run, folder, output)
            else:
                self.launch(run, folder, output)
        except Exception as exc:
            self.update(run, stage=run['stage'], result='failed', error=str(exc))
        finally:
            self.update(run, busy=False)

    def command(self, run, folder, output, stage, args, timeout):
        logs = output / (stage + '-command')
        record = run_logged([sys.executable, '-m', 'hongqian', *args], logs, timeout)
        files = {stage + '_' + key: (logs / name).relative_to(folder).as_posix()
                 for key, name in [('command', 'execution.json'), ('stdout', 'stdout.log'), ('stderr', 'stderr.log')]}
        self.update(run, files=files)
        code = record['returncode']
        if code != 0 and not (stage in ('inspect', 'convert') and code == 2):
            detail = record.get('error') or (logs / 'stderr.log').read_text(encoding='utf-8', errors='replace')[-1200:]
            if not detail and stage == 'build':
                try:
                    detail = read_json(logs / 'stdout.log').get('error', '')
                except ValueError:
                    pass
            raise RuntimeError(detail or f'{stage} 命令失败，退出码 {code}，详见执行记录。')
        return code

    def analyze(self, run, folder, output):
        versions = {'fingerprint': converter_fingerprint(), 'python': sys.version}
        if (ROOT / '.git').exists() and shutil.which('git'):
            versions['git_head'] = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
        write_json(output / 'converter.json', versions)
        apk = self._input_apk(run, folder)
        mode = run.get('mode', 'strict')
        inspect = output / 'inspection'
        inspect_args = ['inspect', apk, '--out', inspect]
        if mode == 'hybrid':
            inspect_args.append('--deep')
        code = self.command(run, folder, output, 'inspect', inspect_args, 360 if mode == 'hybrid' else 180)
        report = read_json(inspect / 'inspection.json')
        if report['source']['sha256'] != run['sha256']:
            raise ValueError('预检报告的 APK 哈希不匹配。')
        if mode == 'hybrid':
            if report.get('inspection_status') == 'blocked' and not report.get('manifest') and not report.get('dex_analysis'):
                self.update(run, stage='inspect', result='blocked', diagnostics=report['diagnostics'],
                            files={'inspection': (inspect / 'inspection.json').relative_to(folder).as_posix()})
                return
            mf = report.get('manifest') if isinstance(report.get('manifest'), dict) else {}
            dex = report.get('dex_analysis') if isinstance(report.get('dex_analysis'), dict) else {}
            elf = report.get('elf_analysis') if isinstance(report.get('elf_analysis'), dict) else {}
            deep_summary = {
                'package_name': mf.get('package'),
                'activities': len(mf.get('activities', [])),
                'services': len(mf.get('services', [])),
                'receivers': len(mf.get('receivers', [])),
                'providers': len(mf.get('providers', [])),
                'permissions': len(mf.get('permissions', [])),
                'dex_files': dex.get('dex_count', 0),
                'total_classes': dex.get('total_defined_classes', 0),
                'app_classes': dex.get('application_classes', 0),
                'native_libraries': elf.get('total_so_files', len(elf.get('libraries', []))),
                'native_engines': elf.get('detected_native_engines', []),
                'jni_hooks': elf.get('total_jni_exports', 0),
                'abi_symbols': elf.get('abi_symbol_hits_total', 0),
                'bionic_symbols': len(elf.get('bionic_vs_musl_symbols', [])),
                'porting_mode': (report.get('porting_assessment') or {}).get('recommended_mode'),
            }
            self.update(run, stage='inspect', result='passed', diagnostics=report['diagnostics'],
                        package=deep_summary.get('package_name') or run.get('package'),
                        deep_summary=deep_summary,
                        files={'inspection': (inspect / 'inspection.json').relative_to(folder).as_posix()})
            self.update(run, stage='convert', result='running')
            dest = output / 'conversion'
            code = self.command(run, folder, output, 'convert', ['convert', apk, '--mode', 'hybrid', '--out', dest], 420)
            conv_report = read_json(dest / 'report.json')
            if conv_report.get('source_apk_sha256') != run['sha256']:
                raise ValueError('转换报告的 APK 哈希不匹配。')
            snapshot = output / 'conversion-report.json'
            shutil.copyfile(dest / 'report.json', snapshot)
            project = dest / 'harmony'
            generated = bool(conv_report.get('native_project_generated')) and (project / 'MIGRATION_STATUS.json').is_file()
            if bool(generated) != (code == 0):
                raise ValueError('工程生成结果与命令退出码不一致。')
            files = {'conversion': snapshot.relative_to(folder).as_posix()}
            if (dest / 'migration-ir.json').is_file():
                files['ir'] = (dest / 'migration-ir.json').relative_to(folder).as_posix()
            if (project / 'migration-audit.json').is_file():
                files['audit'] = (project / 'migration-audit.json').relative_to(folder).as_posix()
            if (project / 'MIGRATION_AUDIT.md').is_file():
                files['audit_md'] = (project / 'MIGRATION_AUDIT.md').relative_to(folder).as_posix()
            if (project / 'runtime-contracts.json').is_file():
                files['contracts'] = (project / 'runtime-contracts.json').relative_to(folder).as_posix()
            if (project / 'RUNTIME_CONTRACTS.md').is_file():
                files['contracts_md'] = (project / 'RUNTIME_CONTRACTS.md').relative_to(folder).as_posix()
            project_digest = None
            if generated:
                archive = output / 'harmony-project.zip'
                with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as zipped:
                    for path in sorted(project.rglob('*')):
                        if path.is_file():
                            zipped.write(path, path.relative_to(project))
                project_digest = sha256(archive)
                files['project'] = archive.relative_to(folder).as_posix()
            self.update(run, stage='convert', result='passed' if generated else 'blocked',
                        diagnostics=conv_report.get('diagnostics', []),
                        migration_mode=conv_report.get('migration_mode', 'hybrid_scaffold'),
                        package=conv_report.get('package_name') or deep_summary.get('package_name'),
                        project_sha256=project_digest, files=files)
            return
        halted = report['inspection_status'] == 'blocked'
        if halted != (code == 2):
            raise ValueError('预检报告与命令结果不一致。')
        self.update(run, stage='inspect', result='blocked' if halted else 'passed',
                    diagnostics=report['diagnostics'], files={'inspection': (inspect / 'inspection.json').relative_to(folder).as_posix()})
        if halted:
            return
        self.update(run, stage='convert', result='running')
        dest = output / 'conversion'
        code = self.command(run, folder, output, 'convert', ['convert', apk, '--out', dest], 240)
        report = read_json(dest / 'report.json')
        if report['source_apk_sha256'] != run['sha256']:
            raise ValueError('转换报告的 APK 哈希不匹配。')
        snapshot = output / 'conversion-report.json'
        shutil.copyfile(dest / 'report.json', snapshot)
        generated = report['native_project_generated'] and (dest / 'harmony/migration-ir.json').is_file()
        if bool(generated) != (code == 0):
            raise ValueError('工程生成结果与命令退出码不一致。')
        ir = read_json(dest / 'migration-ir.json')
        files = {'conversion': snapshot.relative_to(folder).as_posix(),
                 'ir': (dest / 'migration-ir.json').relative_to(folder).as_posix()}
        project_digest = None
        if generated:
            archive = output / 'harmony-project.zip'
            project = dest / 'harmony'
            with zipfile.ZipFile(archive, 'x', zipfile.ZIP_DEFLATED) as zipped:
                for path in sorted(project.rglob('*')):
                    if path.is_file():
                        zipped.write(path, path.relative_to(project))
            project_digest = sha256(archive)
            files['project'] = archive.relative_to(folder).as_posix()
        self.update(run, stage='convert', result='passed' if generated else 'blocked',
                    diagnostics=[*run['diagnostics'], *report['diagnostics']],
                    migration_mode='strict_verified' if generated else 'strict_blocked',
                    package=ir['source'].get('package_name'),
                    project_sha256=project_digest, files=files)

    def build(self, run, folder, output):
        archive = folder / run['files']['project']
        if sha256(archive) != run['project_sha256']:
            raise ValueError('生成工程的压缩包与转换时的哈希不符，请重新导入。')
        project = output / 'harmony'
        with zipfile.ZipFile(archive) as zipped:
            zipped.extractall(project)
        self.command(run, folder, output, 'build', ['build', project], 2200)
        build = read_json(output / 'build-command/stdout.log')
        bundle, hap = verify_build_binding(project, build, run['sha256'])
        extra = {}
        if isinstance(run.get('deep_summary'), dict):
            ds = dict(run['deep_summary'])
            native_libs = hap.get('compiled_native_libs') or []
            if native_libs:
                ds['compiled_native_so'] = [f"{item['abi']}/{Path(item['path']).name}" for item in native_libs]
            extra['deep_summary'] = ds
        self.update(run, stage='build', result='passed', bundle=bundle, hap_sha256=hap['sha256'],
                    project=project.relative_to(folder).as_posix(),
                    files={'build': Path(build['evidence_file']).relative_to(folder).as_posix(),
                           'hap': Path(hap['path']).relative_to(folder).as_posix()}, **extra)

    def launch(self, run, folder, output):
        project = folder / run['project']
        build = read_json(folder / run['files']['build'])
        status = read_json(project / 'MIGRATION_STATUS.json')
        if Path(status['build_evidence']).resolve() != (folder / run['files']['build']).resolve():
            raise ValueError('工程当前构建与任务保存的 HAP 不一致，请重新导入。')
        bundle, hap = verify_build_binding(project, build, run['sha256'])
        if run['hap_sha256'] != hap['sha256']:
            raise ValueError('HAP 哈希与构建记录不符。')
        hdc_path = detect_ide() / 'sdk/default/openharmony/toolchains/hdc.exe'
        device = Device(hdc_path, self.target, output)
        self.update(run, files={'hdc': (output / 'commands.jsonl').relative_to(folder).as_posix()})
        try:
            subprocess.run([str(hdc_path), 'tconn', self.target], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            model = device.run('shell', 'param', 'get', 'const.product.model').strip().lower()
        except RuntimeError as exc:
            raise RuntimeError(f'无法连接 {self.target}。请先双击根目录「启动鸿蒙模拟器.cmd」等待桌面就绪后重试。 {exc}') from exc
        if model != 'emulator':
            raise ValueError('所选目标未报告 emulator，无法安装未签名 HAP。')
        device.wait_ready(timeout=45)
        device.run('install', hap['path'], expected='install bundle successfully.', timeout=60)
        self.update(run, stage='install', result='passed')
        self.update(run, stage='launch', result='running')
        ability = read_json(project / 'entry/src/main/module.json5')['module']['mainElement']
        device.run('shell', 'aa', 'start', '-a', ability, '-b', bundle, expected='start ability successfully.')
        deadline = time.monotonic() + 20
        while True:
            tree, layout = device.dump(output, 'launch')
            if app_visible(tree, bundle):
                break
            if time.monotonic() >= deadline:
                raise RuntimeError('系统已接受启动命令，但没有观察到此应用的可见窗口。')
            time.sleep(.4)
        if has_web_node(tree, bundle):
            time.sleep(3.5)
            tree, layout = device.dump(output, 'launch-settled')
        screenshot = device.capture(output, 'launch')
        write_json(output / 'launch.json', {'target': self.target, 'bundle': bundle, 'source_apk_sha256': run['sha256'],
                   'hap_sha256': hap['sha256'], 'layout': str(layout), 'layout_sha256': sha256(layout),
                   'screenshot': screenshot, 'verified_at': utc_now(), 'scope': 'emulator_window_visible',
                   'behavior': 'not_run', 'physical_device': 'not_run', 'signing': 'not_run'})
        self.update(run, stage='launch', result='passed', files={
            'screenshot': Path(screenshot['path']).relative_to(folder).as_posix(),
            'layout': Path(layout).relative_to(folder).as_posix(),
            'launch': (output / 'launch.json').relative_to(folder).as_posix()})

    def artifact(self, ident, key):
        with self.lock:
            relative = self.runs[ident]['files'][key]
        folder = (self.root / ident).resolve()
        path = (folder / relative).resolve()
        if not path.is_relative_to(folder) or not path.is_file():
            raise FileNotFoundError(key)
        if key in ('project', 'hap') and sha256(path) != self.runs[ident][key + '_sha256']:
            raise Conflict('下载文件与本次任务的哈希不符。')
        return path
