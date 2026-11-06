"""Observable numeric/error behavior and rejection of unproved input domains."""
from copy import deepcopy
import json
import re
import shutil
import subprocess

import pytest

from hongqian.codegen import render_page
from hongqian.semantics import Unsupported, run_trace, validate_ir


def number_input(ident):
    return {'kind': 'parse_double', 'expr': {'kind': 'input', 'id': ident}}


def model(operator='/'):
    return {'schema_version': '0.1', 'status': 'supported', 'state': [],
            'diagnostics': [], 'on_start': [],
            'ui': {'id': 'root', 'type': 'column', 'children': [
                {'id': 'left', 'type': 'input', 'text': '0', 'input_filter': 'digits'},
                {'id': 'right', 'type': 'input', 'text': '0', 'input_filter': 'digits'},
                {'id': 'result', 'type': 'text', 'text': 'Ready'},
                {'id': 'go', 'type': 'button', 'text': 'Go', 'on_click': 'compute'}]},
            'handlers': [{'name': 'compute', 'operations': [{'op': 'try', 'body': [
                {'op': 'set_text', 'target': 'result', 'expr': {'kind': 'to_string', 'expr': {
                    'kind': 'binary', 'operator': operator, 'left': number_input('left'),
                    'right': number_input('right')}}}], 'catch': [
                {'op': 'set_text', 'target': 'result', 'expr': {'kind': 'literal', 'value': 'Invalid'}}]}]}]}


@pytest.mark.parametrize('left,right,operator,expected', [
    ('1', '3', '/', '0.3333333333333333'), ('1', '0', '/', 'Infinity'),
    ('0', '0', '/', 'NaN'), ('0', '1', '-', '-1.0'),
    ('', '1', '/', 'Invalid'), ('1', '', '/', 'Invalid'),
    ('9' * 400, '9' * 400, '-', 'NaN'), ('2', '9' * 400, '/', '0.0'),
    ('9' * 400, '2', '%', 'NaN'), ('9', '4', '%', '1.0'),
    ('9007199254740993', '1', '+', '9.007199254740992E15'),
])
def test_numeric_behavior_matches_emitted_handler(tmp_path, left, right, operator, expected):
    ir = model(operator)
    actions = [{'input': 'left', 'text': left}, {'input': 'right', 'text': right}, {'click': 'go'}]
    snapshots = run_trace(ir, actions)['snapshots']
    assert snapshots[2]['text']['result'] == 'Ready'
    assert snapshots[3]['text']['result'] == expected
    if not shutil.which('node'):
        pytest.skip('Node required for generated handler execution')
    core = render_page(ir).split('  build() {', 1)[0] + '}\n'
    for before, after in [('@Entry\n', ''), ('@Component\n', ''), ('struct Index', 'class Index'),
                          ('@State ', ''), ('private ', '')]:
        core = core.replace(before, after)
    core = re.sub(r':\s*(?:number|string|boolean|void)(?:\[\])?', '', core)
    core += 'const app = new Index(); app.aboutToAppear();\n'
    core += 'app.w_left = ' + json.dumps(left) + '; app.w_right = ' + json.dumps(right) + ';\n'
    core += 'app.h_compute(); console.log(app.w_result);\n'
    script = tmp_path / 'probe.js'
    script.write_text(core, encoding='utf-8')
    result = subprocess.run(['node', script], capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def test_parse_double_requires_proven_digit_control():
    ir = model()
    del ir['ui']['children'][0]['input_filter']
    with pytest.raises(Unsupported, match='digits-filtered'):
        validate_ir(ir)


def test_input_filter_is_not_applied_to_unrestricted_text_widgets():
    ir = model()
    result = run_trace(ir, [{'input': 'left', 'text': '-12.3a４'}])
    assert result['snapshots'][-1]['text']['left'] == '123'
    assert result['snapshots'][-1]['text']['result'] == 'Ready'
    ir['handlers'] = []
    ir['ui']['children'].pop()
    del ir['ui']['children'][0]['input_filter']
    assert run_trace(ir, [{'input': 'left', 'text': '-12.3a４'}])['snapshots'][-1]['text']['left'] == '-12.3a４'


def test_catch_preserves_prior_updates_and_skips_failed_tail():
    ir = model()
    body = ir['handlers'][0]['operations'][0]['body']
    body.insert(0, {'op': 'set_text', 'target': 'right', 'expr': {'kind': 'literal', 'value': '7'}})
    body.append({'op': 'set_text', 'target': 'right', 'expr': {'kind': 'literal', 'value': '9'}})
    result = run_trace(ir, [{'input': 'left', 'text': ''}, {'click': 'go'}])['snapshots'][-1]
    assert result['text']['result'] == 'Invalid'
    assert result['text']['right'] == '7'
