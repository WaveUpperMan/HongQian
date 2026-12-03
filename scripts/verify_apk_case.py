"""Convert one APK, then load an independent text oracle and optionally test a HAP.

The converter child receives one APK and no oracle path. This is an input
boundary, not an OS filesystem sandbox. Host IR, unsigned compilation and local
HarmonyOS emulator observations are reported separately; no Android or physical
device equivalence is established. Expectations are never generated from the IR.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
TEXT_TYPES = {'text', 'input', 'button', 'picker'}
LEAF_TYPES = {'text', 'input', 'button', 'picker', 'slider', 'list'}
DEVICE_TYPES = {'text': 'Text', 'input': 'TextInput', 'button': 'Button', 'picker': 'Text', 'slider': 'Slider', 'list': 'List'}
ORIGIN_TYPES = ('self_authored_fixture', 'external_release', 'upstream_source_built', 'independent_ai_fixture')


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as fh:
        for chunk in iter(lambda: fh.read(4 * 1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def load_script(filename, module_name):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / 'scripts' / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def converter_fingerprint():
    files = {p.relative_to(ROOT).as_posix(): sha256(p) for p in sorted((ROOT / 'src/hongqian').glob('*.py'))}
    return {'files': files, 'sha256': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}


def run_logged(command, directory, timeout=180):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    command = list(map(str, command))
    record = {'argv': command, 'cwd': str(ROOT), 'started_utc': utc_now(), 'returncode': None}
    write_json(directory / 'execution.json', record)
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src'), 'PYTHONIOENCODING': 'utf-8'}
    stdout = stderr = b''
    try:
        cp = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, timeout=timeout)
        record['returncode'], stdout, stderr = cp.returncode, cp.stdout, cp.stderr
    except subprocess.TimeoutExpired as exc:
        stdout, stderr = exc.stdout or b'', exc.stderr or b''
        record['error'] = 'timeout'
    except OSError as exc:
        record['error'] = str(exc)
    for name, data in [('stdout', stdout), ('stderr', stderr)]:
        path = directory / (name + '.log')
        path.write_bytes(data)
        record[name] = {'path': str(path), 'sha256': sha256(path), 'bytes': len(data)}
    record['finished_utc'] = utc_now()
    write_json(directory / 'execution.json', record)
    return record


def _page_controls_map(ir):
    from hongqian.semantics import widgets

    if 'pages' in ir:
        return {p['id']: widgets(p) for p in ir['pages']}
    return {None: widgets(ir)}


def validate_oracle(oracle, ir, expected_apk_sha256):
    """Validate supplied text expectations; never fill missing values from IR."""
    if not isinstance(oracle, dict) or oracle.get('schema_version') != '1.0':
        raise ValueError('Expected text oracle schema_version 1.0')
    if oracle.get('source_apk_sha256') != expected_apk_sha256:
        raise ValueError('Oracle APK hash does not match the converted APK')
    if not isinstance(oracle.get('case_name'), str) or not oracle['case_name'].strip():
        raise ValueError('Oracle requires a case_name')
    traces = oracle.get('traces')
    if not isinstance(traces, list) or not traces:
        raise ValueError('Oracle requires nonempty independent traces')
    is_multipage = 'pages' in ir
    page_map = _page_controls_map(ir)
    names = set()
    for trace in traces:
        if not isinstance(trace, dict) or not isinstance(trace.get('name'), str) or not trace['name']:
            raise ValueError('Each oracle trace needs a nonempty name')
        if trace['name'] in names:
            raise ValueError('Duplicate oracle trace name')
        names.add(trace['name'])
        steps = trace.get('steps')
        if not isinstance(steps, list) or not steps:
            raise ValueError('Each oracle trace requires steps')
        prev_page = None
        for index, step in enumerate(steps):
            if not isinstance(step, dict):
                raise ValueError('Oracle step must be an object')
            if is_multipage:
                cur_page = step.get('page')
                if not isinstance(cur_page, str) or cur_page not in page_map:
                    raise ValueError('Multi-page oracle step requires a valid page ID')
            else:
                cur_page = None
            action_controls = page_map[prev_page] if (is_multipage and index > 0) else page_map[cur_page]
            text_controls = page_map[cur_page]
            action = step.get('action')
            if index == 0:
                if action != {'type': 'start'}:
                    raise ValueError('Each trace must begin with one start action')
                if is_multipage and cur_page != ir['entry_page']:
                    raise ValueError('Multi-page oracle trace must start on entry_page')
            elif (isinstance(action, dict) and set(action) == {'type', 'target', 'value'}
                  and action['type'] == 'input' and isinstance(action['target'], str) and isinstance(action['value'], str)):
                if action_controls.get(action['target'], {}).get('type') != 'input':
                    raise ValueError('Oracle input target is not an IR input')
            elif (isinstance(action, dict) and set(action) == {'type', 'target'}
                  and action['type'] == 'click' and isinstance(action['target'], str)):
                node = action_controls.get(action['target'], {})
                if node.get('type') != 'button' or 'on_click' not in node:
                    raise ValueError('Oracle click target is not a bound IR button')
            elif (isinstance(action, dict) and set(action) == {'type', 'target', 'value'}
                  and action['type'] == 'select' and isinstance(action['target'], str)
                  and type(action['value']) is int):
                node = action_controls.get(action['target'], {})
                if node.get('type') != 'picker' or not (node['min'] <= action['value'] <= node['max']):
                    raise ValueError('Oracle select target is not a valid IR picker/range')
            elif (isinstance(action, dict) and set(action) == {'type', 'target', 'value'}
                  and action['type'] == 'seek' and isinstance(action['target'], str)
                  and type(action['value']) is int and action['value'] >= 0):
                node = action_controls.get(action['target'], {})
                if node.get('type') != 'slider':
                    raise ValueError('Oracle seek target is not a valid IR slider')
            elif (isinstance(action, dict) and set(action) == {'type', 'target', 'index'}
                  and action['type'] == 'list_click' and isinstance(action['target'], str)
                  and type(action['index']) is int and action['index'] >= 0):
                node = action_controls.get(action['target'], {})
                if node.get('type') != 'list' or 'on_item_click' not in node:
                    raise ValueError('Oracle list_click target is not a bound IR list')
            elif isinstance(action, dict) and action in ({'type': 'pause'}, {'type': 'restart'}, {'type': 'back'}):
                pass
            else:
                raise ValueError('Unsupported or repeated oracle action')
            expected = step.get('text')
            if not isinstance(expected, dict) or not expected:
                raise ValueError('Every oracle step requires nonempty text expectations')
            if any(not isinstance(key, str) or text_controls.get(key, {}).get('type') not in TEXT_TYPES
                   or not isinstance(value, str) for key, value in expected.items()):
                raise ValueError('Oracle text requires known text-widget IDs and string values')
            if 'enabled' in step:
                en_map = step['enabled']
                if (not isinstance(en_map, dict) or not en_map
                        or any(not isinstance(key, str) or text_controls.get(key, {}).get('type') not in TEXT_TYPES
                               or type(value) is not bool for key, value in en_map.items())):
                    raise ValueError('Oracle enabled requires known text-widget IDs and bool values')
            if 'visible' in step:
                vis_map = step['visible']
                if (not isinstance(vis_map, dict) or not vis_map
                        or any(not isinstance(key, str) or text_controls.get(key, {}).get('type') not in LEAF_TYPES
                               or type(value) is not bool for key, value in vis_map.items())):
                    raise ValueError('Oracle visible requires known leaf-widget IDs and bool values')
            prev_page = cur_page
    return page_map[None] if not is_multipage else page_map


def actions_for_trace(trace):
    actions = []
    for step in trace['steps'][1:]:
        action = step['action']
        t = action['type']
        if t == 'click':
            actions.append({'click': action['target']})
        elif t == 'input':
            actions.append({'input': action['target'], 'text': action['value']})
        elif t == 'select':
            actions.append({'select': action['target'], 'value': action['value']})
        elif t == 'seek':
            actions.append({'seek': action['target'], 'value': action['value']})
        elif t == 'list_click':
            actions.append({'list_click': action['target'], 'index': action['index']})
        elif t == 'pause':
            actions.append({'pause': True})
        elif t == 'back':
            actions.append({'back': True})
        elif t == 'restart':
            actions.append({'restart': True})
        else:
            raise ValueError('Unsupported oracle action: ' + str(t))
    return actions


def compare_text_snapshots(steps, snapshots):
    mismatches = []
    observations = []
    for index, (step, snapshot) in enumerate(zip(steps, snapshots)):
        expected = step['text']
        actual = {key: snapshot.get('text', {}).get(key) for key in expected}
        obs = {'step': index, 'action': step['action'], 'expected': expected, 'observed': actual}
        enabled_mismatch = False
        if 'enabled' in step:
            exp_en = step['enabled']
            act_en = {key: snapshot.get('enabled', {}).get(key) for key in exp_en}
            obs['expected_enabled'] = exp_en
            obs['observed_enabled'] = act_en
            enabled_mismatch = exp_en != act_en
        visible_mismatch = False
        if 'visible' in step:
            exp_vis = step['visible']
            act_vis = {key: snapshot.get('visible', {}).get(key) for key in exp_vis}
            obs['expected_visible'] = exp_vis
            obs['observed_visible'] = act_vis
            visible_mismatch = exp_vis != act_vis
        if 'page' in step:
            obs['expected_page'] = step['page']
            obs['observed_page'] = snapshot.get('page')
        observations.append(obs)
        if expected != actual or enabled_mismatch or visible_mismatch or ('page' in step and snapshot.get('page') != step['page']):
            mismatches.append({'step': index, 'expected': expected, 'observed': actual,
                               **({'expected_enabled': step['enabled'], 'observed_enabled': obs['observed_enabled']} if enabled_mismatch else {}),
                               **({'expected_visible': step['visible'], 'observed_visible': obs['observed_visible']} if visible_mismatch else {}),
                               **({'expected_page': step['page'], 'observed_page': snapshot.get('page')} if 'page' in step else {})})
    if len(steps) != len(snapshots):
        mismatches.append({'error': 'snapshot_count', 'expected': len(steps), 'actual': len(snapshots)})
    return {'passed': not mismatches, 'snapshots_expected': len(steps),
            'snapshots_checked': min(len(steps), len(snapshots)), 'observations': observations,
            'mismatches': mismatches}


def compare_host(ir, oracle, output):
    from hongqian.semantics import run_trace

    page_map = _page_controls_map(ir)
    all_text_by_page = {pid: {k for k, n in ctrls.items() if n['type'] in TEXT_TYPES} for pid, ctrls in page_map.items()}
    is_multipage = 'pages' in ir
    result = {'status': 'failed', 'scope': 'HOST_IR_ONLY', 'state_fields_checked': False,
              'all_ir_text_widgets_checked': all(
                  set(step['text']) == all_text_by_page[step['page'] if is_multipage else None]
                  for trace in oracle['traces'] for step in trace['steps']
              ),
              'traces': [], 'snapshots_checked': 0, 'snapshots_expected': sum(len(t['steps']) for t in oracle['traces'])}
    for trace in oracle['traces']:
        item = {'name': trace['name'], 'passed': False, 'snapshots_checked': 0, 'snapshots_expected': len(trace['steps'])}
        result['traces'].append(item)
        try:
            actual = run_trace(ir, actions_for_trace(trace))
            item.update(compare_text_snapshots(trace['steps'], actual['snapshots']))
            item['actual_snapshots'] = actual['snapshots']
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            item['error'] = str(exc)
        result['snapshots_checked'] += item['snapshots_checked']
        write_json(output / 'host-comparison.json', result)
    result['passed'] = all(item['passed'] for item in result['traces'])
    result['status'] = 'passed' if result['passed'] else 'failed'
    write_json(output / 'host-comparison.json', result)
    return result


def verify_build_binding(project, build, expected_apk_sha256):
    from hongqian.toolchain import _validate_hap

    if build.get('harmony_build') != 'passed_unsigned' or Path(build['project']).resolve() != project.resolve():
        raise ValueError('Expected a newly passed unsigned build for this generated project')
    if (project / 'migration-ir.json').is_file():
        ir = read_json(project / 'migration-ir.json')
        if ir['source']['sha256'] != expected_apk_sha256:
            raise ValueError('Build project IR references a different source APK')
        manifest_file = 'migration-ir.json'
    elif (project / 'migration-audit.json').is_file():
        audit = read_json(project / 'migration-audit.json')
        audit_sha = ((audit.get('deep_inspection') or {}).get('source') or {}).get('sha256') or (audit.get('source') or {}).get('sha256')
        if audit_sha != expected_apk_sha256:
            raise ValueError('Build project audit references a different source APK')
        manifest_file = 'migration-audit.json'
    else:
        raise ValueError('Build project missing migration-ir.json or migration-audit.json')
    app_file = project / 'AppScope/app.json5'
    if build.get('source_snapshot', {}).get('files', {}).get('AppScope/app.json5') != sha256(app_file):
        raise ValueError('AppScope changed after the recorded build')
    if build.get('source_snapshot', {}).get('files', {}).get(manifest_file) != sha256(project / manifest_file):
        raise ValueError('Build manifest changed after the recorded build')
    bundle = read_json(app_file)['app']['bundleName']
    artifacts = build.get('artifacts', [])
    if len(artifacts) != 1 or artifacts[0].get('signed') is not False:
        raise ValueError('Expected exactly one new unsigned HAP')
    hap = artifacts[0]
    if sha256(hap['path']) != hap['sha256']:
        raise ValueError('Built HAP hash changed')
    _validate_hap(hap['path'], bundle)
    return bundle, hap


def exercise_emulator(project, build, ir, oracle, output, target, ide, image_metadata):
    from hongqian.toolchain import detect_ide

    driver = load_script('verify_harmony_emulator.py', 'apk_case_emulator_driver')
    transport = load_script('validate_sealed_challenges.py', 'apk_case_input_transport')
    validate_oracle(oracle, ir, ir['source']['sha256'])
    page_map = _page_controls_map(ir)
    is_multipage = 'pages' in ir
    bundle, artifact = verify_build_binding(project, build, ir['source']['sha256'])
    directory = output / 'emulator'
    directory.mkdir(exist_ok=False)
    commands = directory / 'driver'
    commands.mkdir()
    result = {'status': 'failed', 'scope': 'HARMONY_EMULATOR_UI_ONLY', 'state_fields_checked': False,
              'installation': 'not_run', 'signing': 'not_run', 'bundle_name': bundle,
              'source_apk_sha256': ir['source']['sha256'], 'hap_sha256': artifact['sha256'],
              'build_evidence': build['evidence_file'], 'snapshots_expected': sum(len(t['steps']) for t in oracle['traces']),
              'snapshots_checked': 0, 'persistence_restarts_verified': 0, 'traces': []}
    device = driver.Device(detect_ide(ide) / 'sdk/default/openharmony/toolchains/hdc.exe', target, commands)
    has_storage = bool(ir.get('storage'))

    def _window_has_bundle(tree, expected_bundle):
        found = False
        def visit(node, owner=None, visible=True):
            nonlocal found
            attrs = node.get('attributes', {})
            owner = attrs.get('bundleName') or owner
            visible = visible and attrs.get('visible') not in (False, 'false')
            if owner == expected_bundle and visible and attrs.get('visible') in (True, 'true'):
                found = True
            for child in node.get('children', []):
                visit(child, owner, visible)
        visit(tree)
        return found

    def _select_picker(trace_dir, step_controls, ident, target_val):
        import time as _time
        node = step_controls[ident]
        lo, hi = node['min'], node['max']
        labels = node.get('labels')
        tree, layout = device.dump(trace_dir, 'before-select-' + ident)
        driver.guard_input_method_consent(tree, layout)
        cur_text = driver.find_widget(tree, bundle, ident, 'Text').get('text', '')
        if labels is not None:
            if cur_text not in labels:
                raise ValueError(f'Picker {ident!r} displayed unexpected label {cur_text!r}')
            cur_val = lo + labels.index(cur_text)
        else:
            cur_val = int(cur_text)
        if cur_val == target_val:
            return
        span = hi - lo + 1
        if hi - lo >= 3:
            fwd = (target_val - cur_val) % span
            bwd = (cur_val - target_val) % span
            btn_id, steps_count = (ident + '_inc', fwd) if fwd <= bwd else (ident + '_dec', bwd)
        else:
            btn_id, steps_count = (ident + '_inc', target_val - cur_val) if target_val > cur_val else (ident + '_dec', cur_val - target_val)
        btn = driver.find_widget(tree, bundle, btn_id, 'Button')
        point = driver.bounds_center(btn.get('bounds', ''), tree['attributes'].get('bounds', ''))
        for _ in range(steps_count):
            device.run('shell', 'uitest', 'uiInput', 'click', *point)
            _time.sleep(0.15)

    def _seek_slider(trace_dir, ident, target_val):
        import time as _time
        for attempt in range(6):
            tree, layout = device.dump(trace_dir, f'before-seek-{ident}-{attempt:02d}')
            driver.guard_input_method_consent(tree, layout)
            cur_text = driver.find_widget(tree, bundle, ident + '_val', 'Text').get('text', '')
            cur_val = int(cur_text)
            if cur_val == target_val:
                return
            btn_id = ident + '_inc' if target_val > cur_val else ident + '_dec'
            steps_count = abs(target_val - cur_val)
            btn = driver.find_widget(tree, bundle, btn_id, 'Button')
            point = driver.bounds_center(btn.get('bounds', ''), tree['attributes'].get('bounds', ''))
            if steps_count == 1:
                device.run('shell', 'uitest', 'uiInput', 'click', *point)
            else:
                remaining = steps_count
                while remaining > 0:
                    chunk = min(remaining, 15)
                    cmd = f'i=0; while [ $i -lt {chunk} ]; do uitest uiInput click {point[0]} {point[1]}; i=$((i+1)); done'
                    device.run('shell', cmd, timeout=60)
                    remaining -= chunk
            _time.sleep(0.25)
        tree, layout = device.dump(trace_dir, f'after-seek-{ident}')
        cur_val = int(driver.find_widget(tree, bundle, ident + '_val', 'Text').get('text', ''))
        if cur_val != target_val:
            raise ValueError(f'Slider {ident!r} reached {cur_val}, expected {target_val}')

    def _find_visible_widget_optional(tree, expected_bundle, ident):
        matches = []
        def visit(node, owner=None, visible=True):
            attrs = node.get('attributes', {})
            owner = attrs.get('bundleName') or owner
            node_vis = visible and attrs.get('visible') not in (False, 'false')
            if owner == expected_bundle and attrs.get('id') == ident:
                matches.append((attrs, node_vis and attrs.get('visible') in (True, 'true')))
            for child in node.get('children', []):
                visit(child, owner, node_vis)
        visit(tree)
        return matches

    def _list_click(trace_dir, ident, index):
        import time as _time
        target_id = f'{ident}_item_{index}'
        prefix = f'{ident}_item_'
        for attempt in range(28):
            tree, layout = device.dump(trace_dir, f'before-list-{ident}-{index}-{attempt:02d}')
            driver.guard_input_method_consent(tree, layout)
            lst_matches = [attrs for attrs, _ in _find_visible_widget_optional(tree, bundle, ident)]
            if not lst_matches:
                raise ValueError(f'List widget {ident!r} not found in layout')
            m_b = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', lst_matches[0].get('bounds', ''))
            if not m_b:
                raise ValueError(f'Invalid list bounds for {ident!r}')
            lx1, ly1, lx2, ly2 = map(int, m_b.groups())
            cx = (lx1 + lx2) // 2
            top_y = ly1 + int((ly2 - ly1) * 0.25)
            mid_y = (ly1 + ly2) // 2
            bot_y = ly1 + int((ly2 - ly1) * 0.75)
            found = [attrs for attrs, vis in _find_visible_widget_optional(tree, bundle, target_id) if vis]
            if found:
                item_bounds = found[0].get('bounds', '')
                orig_bounds = found[0].get('origBounds', '')
                m_i = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', item_bounds)
                if m_i:
                    _, iy1, _, iy2 = map(int, m_i.groups())
                    unclipped = (iy1 >= ly1 and iy2 <= ly2 and (iy2 - iy1) >= 40
                                 and (not orig_bounds or orig_bounds == item_bounds))
                    if unclipped:
                        point = driver.bounds_center(item_bounds, tree['attributes'].get('bounds', ''))
                        device.run('shell', 'uitest', 'uiInput', 'click', *point)
                        _time.sleep(0.25)
                        return
                    if iy1 < ly1 or iy2 <= mid_y:
                        device.run('shell', 'uitest', 'uiInput', 'swipe', cx, top_y, cx, mid_y, 500)
                    else:
                        device.run('shell', 'uitest', 'uiInput', 'swipe', cx, bot_y, cx, mid_y, 500)
                    _time.sleep(0.35)
                    continue
            vis_indices = []
            def collect_idx(node, owner=None):
                attrs = node.get('attributes', {})
                owner = attrs.get('bundleName') or owner
                nid = attrs.get('id', '')
                if owner == bundle and nid.startswith(prefix) and nid[len(prefix):].isdigit():
                    vis_indices.append(int(nid[len(prefix):]))
                for ch in node.get('children', []):
                    collect_idx(ch, owner)
            collect_idx(tree)
            if vis_indices and min(vis_indices) > index:
                device.run('shell', 'uitest', 'uiInput', 'swipe', cx, top_y, cx, bot_y, 600)
            else:
                device.run('shell', 'uitest', 'uiInput', 'swipe', cx, bot_y, cx, top_y, 600)
            _time.sleep(0.35)
        raise ValueError(f'List item {target_id!r} could not be scrolled into view')

    def _pause_to_background(trace_dir, step_label):
        import time as _time
        # KEYCODE_HOME = 1 per SDK @ohos.multimodalInput.keyCode.d.ts
        device.run('shell', 'uitest', 'uiInput', 'keyEvent', 1)
        deadline = _time.monotonic() + 10.0
        while True:
            tree, path = device.dump(trace_dir, step_label)
            if not _window_has_bundle(tree, bundle):
                _time.sleep(0.35)
                return {'label': step_label, 'lifecycle_transition': 'backgrounded_home',
                        'background_confirmed': True, 'layout': str(path),
                        'screenshot': device.capture(trace_dir, step_label)}
            if _time.monotonic() >= deadline:
                raise ValueError(f'Timed out waiting for {bundle} to enter background on pause')
            _time.sleep(0.25)

    try:
        result['hdc_version'] = device.run('-v').strip()
        device.wait_ready()
        properties = {'guest_fullname': 'const.ohos.fullname', 'api_version': 'const.ohos.apiversion',
                      'model': 'const.product.model', 'boot_completed': 'bootevent.boot.completed',
                      'manufacturer': 'const.product.manufacturer', 'release_type': 'const.ohos.releasetype'}
        result['device'] = {name: device.run('shell', 'param', 'get', key).strip() for name, key in properties.items()}
        if result['device']['model'].lower() != 'emulator' or result['device']['boot_completed'] != 'true':
            raise ValueError('Target is not a fully booted local HarmonyOS emulator')
        image = Path(image_metadata)
        result['image_metadata'] = {'path': str(image), 'sha256': sha256(image), 'contents': read_json(image)} if image.is_file() else {'status': 'not_found', 'path': str(image)}
        hap = directory / 'input-unsigned.hap'
        shutil.copy2(artifact['path'], hap)
        if sha256(hap) != artifact['sha256']:
            raise ValueError('Copied HAP does not match the current build')
        result['hap_path'] = str(hap)
        ability = read_json(project / 'entry/src/main/module.json5')['module']['mainElement']
        device.run('install', hap, expected='install bundle successfully.', timeout=60)
        result['installation'] = 'passed_emulator_unsigned'
        for index, trace in enumerate(oracle['traces']):
            trace_dir = directory / f'trace-{index:03d}'
            trace_dir.mkdir()
            replay = {'name': trace['name'], 'status': 'failed', 'steps': [], 'snapshots_expected': len(trace['steps'])}
            result['traces'].append(replay)
            try:
                device.run('shell', 'aa', 'force-stop', bundle, expected='force stop process successfully.')
                if has_storage:
                    device.run('shell', 'bm', 'clean', '-n', bundle, '-d', expected='clean bundle data files successfully.')
                device.run('shell', 'aa', 'start', '-a', ability, '-b', bundle, expected='start ability successfully.')
                for step_index, step in enumerate(trace['steps']):
                    action = step['action']
                    prev_controls = page_map[trace['steps'][step_index - 1]['page']] if (is_multipage and step_index > 0) else page_map[step['page'] if is_multipage else None]
                    step_controls = page_map[step['page'] if is_multipage else None]
                    if action['type'] == 'click':
                        device.click(trace_dir, bundle, action['target'])
                    elif action['type'] == 'input':
                        value = action['value']
                        if not value:
                            transport.fill_empty(device, driver, trace_dir, bundle, action['target'])
                        elif re.fullmatch(r'[A-Za-z0-9+-]+', value):
                            device.fill(trace_dir, bundle, action['target'], value)
                        else:
                            transport.fill_utf8_file(device, driver, trace_dir, bundle, action['target'], value)
                    elif action['type'] == 'select':
                        _select_picker(trace_dir, prev_controls, action['target'], action['value'])
                    elif action['type'] == 'seek':
                        _seek_slider(trace_dir, action['target'], action['value'])
                    elif action['type'] == 'list_click':
                        _list_click(trace_dir, action['target'], action['index'])
                    elif action['type'] == 'pause':
                        observed = _pause_to_background(trace_dir, f'step-{step_index:03d}')
                        replay['steps'].append({'step': step_index, 'action': action, **observed})
                        write_json(trace_dir / 'result.json', replay)
                        continue
                    elif action['type'] == 'back':
                        # KEYCODE_BACK = 2 per SDK @ohos.multimodalInput.keyCode.d.ts
                        device.run('shell', 'uitest', 'uiInput', 'keyEvent', 2)
                    elif action['type'] == 'restart':
                        device.run('shell', 'aa', 'force-stop', bundle, expected='force stop process successfully.')
                        device.run('shell', 'aa', 'start', '-a', ability, '-b', bundle, expected='start ability successfully.')
                    expected = {ident: (DEVICE_TYPES[step_controls[ident]['type']], value) for ident, value in step['text'].items()}
                    if 'enabled' in step or 'visible' in step:
                        expected_en = step.get('enabled')
                        expected_vis = step.get('visible')
                        import time as _time
                        deadline, last_err = _time.monotonic() + 10.0, None
                        observed = None
                        while True:
                            tree, path = device.dump(trace_dir, f'step-{step_index:03d}')
                            driver.guard_input_method_consent(tree, path)
                            try:
                                obs_txt = {ident: driver.find_widget(tree, bundle, ident, typ).get('text', '')
                                           for ident, (typ, _) in expected.items()}
                                wanted_txt = {ident: value for ident, (_, value) in expected.items()}
                                if obs_txt != wanted_txt:
                                    raise ValueError(f'UI mismatch: expected {wanted_txt!r}, observed {obs_txt!r}')
                                extra = {}
                                if expected_en is not None:
                                    obs_en = {ident: driver.find_widget(tree, bundle, ident, DEVICE_TYPES[step_controls[ident]['type']]).get('enabled') in (True, 'true')
                                              for ident in expected_en}
                                    if obs_en != expected_en:
                                        raise ValueError(f'UI enabled mismatch: expected {expected_en!r}, observed {obs_en!r}')
                                    extra['expected_enabled'] = expected_en
                                    extra['observed_enabled'] = obs_en
                                if expected_vis is not None:
                                    obs_vis = {}
                                    for ident in expected_vis:
                                        matches = _find_visible_widget_optional(tree, bundle, ident)
                                        obs_vis[ident] = any(vis for _, vis in matches)
                                    if obs_vis != expected_vis:
                                        raise ValueError(f'UI visible mismatch: expected {expected_vis!r}, observed {obs_vis!r}')
                                    extra['expected_visible'] = expected_vis
                                    extra['observed_visible'] = obs_vis
                                observed = {'label': f'step-{step_index:03d}', 'expected': wanted_txt, 'observed': obs_txt,
                                            **extra, 'layout': str(path), 'screenshot': device.capture(trace_dir, f'step-{step_index:03d}')}
                                break
                            except ValueError as exc:
                                last_err = exc
                            if _time.monotonic() >= deadline:
                                raise ValueError(f'Timed out waiting for step-{step_index:03d}: {last_err}')
                            _time.sleep(0.25)
                    else:
                        observed = device.wait_texts(trace_dir, bundle, expected, f'step-{step_index:03d}')
                    replay['steps'].append({'step': step_index, 'action': action, **({'page': step['page']} if is_multipage else {}), **observed})
                    if action['type'] == 'restart':
                        result['persistence_restarts_verified'] += 1
                    write_json(trace_dir / 'result.json', replay)
                replay['status'] = 'passed_emulator'
            except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
                replay['error'] = str(exc)
                if isinstance(exc, driver.InputMethodConsentBlocked):
                    replay['status'] = 'blocked_input_method_consent'
                    replay['blocker_layout'] = exc.layout
                try:
                    replay['failure_screenshot'] = device.capture(trace_dir, 'failure')
                except (OSError, ValueError, RuntimeError) as capture_error:
                    replay['failure_capture_error'] = str(capture_error)
            replay['snapshots_checked'] = len(replay['steps'])
            replay['snapshots_not_executed'] = len(trace['steps']) - len(replay['steps'])
            result['snapshots_checked'] += replay['snapshots_checked']
            write_json(trace_dir / 'result.json', replay)
            write_json(directory / 'result.json', result)
            if replay['status'] == 'blocked_input_method_consent':
                break
        if len(result['traces']) == len(oracle['traces']) and all(t['status'] == 'passed_emulator' for t in result['traces']):
            result['status'] = 'passed_emulator'
        elif any(t['status'] == 'blocked_input_method_consent' for t in result['traces']):
            result['status'] = 'blocked_input_method_consent'
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        result['error'] = str(exc)
    result['snapshots_not_executed'] = result['snapshots_expected'] - result['snapshots_checked']
    write_json(directory / 'result.json', result)
    return result


def verify_case(apk, output, oracle_path, origin_type, *, expected_apk_sha256=None,
                build=False, emulator=False, target='127.0.0.1:10001', ide=None,
                sdk_version='6.0.0(20)', conversion_timeout=180,
                image_metadata='D:/HarmonyTools/Emulator/images/system-image/HarmonyOS-7.0.0/phone_all_x86/sdk-pkg.json'):
    output = Path(output).resolve()
    if not str(output).isascii():
        raise ValueError('Use a fresh ASCII output directory (D: on the project workstation)')
    if origin_type not in ORIGIN_TYPES:
        raise ValueError('Unknown caller-supplied APK provenance type')
    output.mkdir(parents=True, exist_ok=False)
    apk = Path(apk).resolve()
    summary = {'started_utc': utc_now(), 'scope': 'APK_CASE_VERIFICATION', 'origin_type': origin_type,
               'origin_type_is_caller_supplied': True, 'input_apk': str(apk), 'passed': False,
               'status': 'failed', 'validator_sha256': sha256(__file__), 'python': sys.version,
               'oracle': {'status': 'not_loaded'}, 'host': {'status': 'not_run'},
               'harmony_build': 'not_run', 'emulator': {'status': 'not_run'},
               'signing': 'not_run', 'installation': 'not_run', 'android_device_behavior': 'not_run',
               'physical_harmony_device_behavior': 'not_run', 'device_behavior_comparison': 'not_run',
               'conversion_input_boundary': 'Converter child receives APK, not oracle path or contents; not an OS filesystem sandbox'}
    try:
        digest = sha256(apk)
        summary['source_apk_sha256'] = digest
        if expected_apk_sha256 is not None and expected_apk_sha256 != digest:
            raise ValueError('APK differs from --expected-apk-sha256')
        summary['tool_versions'] = {'python': sys.version, 'javalang': importlib.metadata.version('javalang')}
        summary['tool_versions']['java'] = run_logged(['java', '-version'], output / 'tool-versions/java', 30)
        jars = sorted((ROOT / 'tools/jadx/lib').glob('jadx-*-all.jar'))
        if jars:
            summary['tool_versions']['jadx_jar'] = {'path': str(jars[0]), 'sha256': sha256(jars[0])}
            summary['tool_versions']['jadx'] = run_logged(['java', '-cp', jars[0], 'jadx.cli.JadxCLI', '--version'], output / 'tool-versions/jadx', 30)
        summary['converter_before'] = converter_fingerprint()
        command = [sys.executable, '-m', 'hongqian', 'convert', str(apk), '--out', str(output / 'conversion'), '--sdk-version', sdk_version]
        summary['conversion'] = run_logged(command, output / 'conversion-execution', conversion_timeout)
        summary['conversion']['oracle_supplied_to_child'] = False
        summary['converter_after'] = converter_fingerprint()
        if summary['converter_before'] != summary['converter_after']:
            raise ValueError('Converter changed during the conversion run')
        if sha256(apk) != digest:
            raise ValueError('APK changed during conversion')
        if summary['conversion']['returncode'] != 0:
            summary['status'] = 'blocked_conversion' if summary['conversion']['returncode'] == 2 else 'failed_conversion'
            return summary
        ir_path = output / 'conversion/migration-ir.json'
        report_path = output / 'conversion/report.json'
        ir = read_json(ir_path)
        report = read_json(report_path)
        summary['migration_ir'] = {'path': str(ir_path), 'sha256': sha256(ir_path)}
        # build_project updates conversion/report.json in place with build stages.
        # Bind the conversion-stage digest to an immutable copy instead.
        report_snapshot = output / 'conversion-report-snapshot.json'
        report_snapshot.write_bytes(report_path.read_bytes())
        summary['conversion_report'] = {'path': str(report_snapshot), 'sha256': sha256(report_snapshot),
                                        'phase': 'after_conversion_before_build', 'value': report}
        if ir.get('status') != 'supported' or ir.get('source', {}).get('sha256') != digest or report.get('source_apk_sha256') != digest or not report.get('native_project_generated'):
            raise ValueError('Conversion output does not bind a supported generated project to the input APK')
        # Deliberately the first oracle contents read/hash in this process.
        oracle_path = Path(oracle_path).resolve()
        oracle_bytes = oracle_path.read_bytes()
        oracle = json.loads(oracle_bytes.decode('utf-8-sig'))
        summary['oracle'] = {'status': 'loaded_after_conversion', 'path': str(oracle_path),
                             'sha256': hashlib.sha256(oracle_bytes).hexdigest(), 'loaded_utc': utc_now()}
        (output / 'oracle-snapshot.json').write_bytes(oracle_bytes)
        validate_oracle(oracle, ir, digest)
        summary['case_name'] = oracle['case_name']
        summary['host'] = compare_host(ir, oracle, output)
        summary['passed'] = summary['host']['passed']
        summary['status'] = 'passed_host' if summary['passed'] else 'failed_host'
        if (build or emulator) and summary['passed']:
            from hongqian.toolchain import build_project
            project = output / 'conversion/harmony'
            summary['build'] = build_project(project, ide=ide)
            summary['harmony_build'] = summary['build']['harmony_build']
            summary['passed'] = summary['harmony_build'] == 'passed_unsigned'
            summary['status'] = 'passed_build_unsigned' if summary['passed'] else 'failed_build'
            if summary['passed']:
                verify_build_binding(project, summary['build'], digest)
            if emulator and summary['passed']:
                summary['emulator'] = exercise_emulator(project, summary['build'], ir, oracle, output, target, ide, image_metadata)
                summary['installation'] = summary['emulator']['installation']
                summary['passed'] = summary['emulator']['status'] == 'passed_emulator'
                summary['status'] = 'passed_emulator' if summary['passed'] else 'failed_or_blocked_emulator'
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        summary['passed'] = False
        summary['status'] = 'failed'
        summary['error'] = str(exc)
    finally:
        summary['finished_utc'] = utc_now()
        write_json(output / 'summary.json', summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apk', required=True)
    parser.add_argument('--oracle', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--provenance', required=True, choices=ORIGIN_TYPES)
    parser.add_argument('--expected-apk-sha256')
    parser.add_argument('--build', action='store_true')
    parser.add_argument('--emulator', action='store_true')
    parser.add_argument('--target', default='127.0.0.1:10001')
    parser.add_argument('--ide')
    parser.add_argument('--sdk-version', default='6.0.0(20)')
    parser.add_argument('--conversion-timeout', type=int, default=180)
    parser.add_argument('--image-metadata', default='D:/HarmonyTools/Emulator/images/system-image/HarmonyOS-7.0.0/phone_all_x86/sdk-pkg.json')
    args = parser.parse_args(argv)
    try:
        result = verify_case(args.apk, args.out, args.oracle, args.provenance, expected_apk_sha256=args.expected_apk_sha256,
                             build=args.build, emulator=args.emulator, target=args.target, ide=args.ide,
                             sdk_version=args.sdk_version, conversion_timeout=args.conversion_timeout, image_metadata=args.image_metadata)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({'output': str(Path(args.out).resolve()), 'status': result['status'], 'passed': result['passed'],
                      'host_snapshots_checked': result['host'].get('snapshots_checked', 0),
                      'emulator_snapshots_checked': result['emulator'].get('snapshots_checked', 0),
                      **({'error': result['error']} if 'error' in result else {})}, ensure_ascii=False, indent=2))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
