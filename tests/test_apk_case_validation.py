"""Oracle validation/integrity checks; no device operations or source-derived expectations."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/verify_apk_case.py'
SPEC = importlib.util.spec_from_file_location('apk_case_validation', SCRIPT)
validation = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(validation)

IR = {'schema_version': '0.1', 'status': 'supported', 'source': {'sha256': 'a' * 64},
      'ui': {'type': 'column', 'id': 'root', 'children': [
          {'type': 'text', 'id': 'result', 'text': 'pending'},
          {'type': 'input', 'id': 'amount', 'text': '2'},
          {'type': 'button', 'id': 'go', 'text': 'Go', 'on_click': 'perform'}]},
      'state': [], 'on_start': [], 'diagnostics': [],
      'handlers': [{'name': 'perform', 'operations': [
          {'op': 'set_text', 'target': 'result', 'expr': {'kind': 'input', 'id': 'amount'}}]}]}


def oracle():
    return {'schema_version': '1.0', 'case_name': 'unit_probe', 'source_apk_sha256': 'a' * 64,
            'traces': [{'name': 'basic', 'steps': [
                {'action': {'type': 'start'}, 'text': {'result': 'pending', 'amount': '2', 'go': 'Go'}},
                {'action': {'type': 'input', 'target': 'amount', 'value': '海🌊'}, 'text': {'result': 'pending', 'amount': '海🌊', 'go': 'Go'}},
                {'action': {'type': 'click', 'target': 'go'}, 'text': {'result': '海🌊', 'amount': '海🌊', 'go': 'Go'}}]}]}


def test_text_oracle_compares_static_buttons_and_input_before_click(tmp_path):
    expected = oracle()
    validation.validate_oracle(expected, IR, 'a' * 64)
    result = validation.compare_host(IR, expected, tmp_path)
    assert result['passed'] and result['snapshots_checked'] == 3
    assert result['state_fields_checked'] is False
    assert result['all_ir_text_widgets_checked'] is True
    expected['traces'][0]['steps'][1]['text']['result'] = 'premature update'
    assert validation.compare_host(IR, expected, tmp_path)['status'] == 'failed'


def test_partial_text_oracle_is_reported_as_partial_coverage(tmp_path):
    expected = oracle()
    for step in expected['traces'][0]['steps']:
        step['text'].pop('go')
    validation.validate_oracle(expected, IR, 'a' * 64)
    result = validation.compare_host(IR, expected, tmp_path)
    assert result['passed'] and result['all_ir_text_widgets_checked'] is False


@pytest.mark.parametrize('mutate', [
    lambda o: o.update(source_apk_sha256='b' * 64),
    lambda o: o.update(traces=[]),
    lambda o: o['traces'][0]['steps'][0].update(action={'type': 'click', 'target': 'go'}),
    lambda o: o['traces'][0]['steps'][1].update(action={'type': 'start'}),
    lambda o: o['traces'][0]['steps'][1]['action'].update(target='result'),
    lambda o: o['traces'][0]['steps'][1]['action'].update(target=[]),
    lambda o: o['traces'][0]['steps'][2]['action'].update(target='amount'),
    lambda o: o['traces'][0]['steps'][0].update(text={}),
    lambda o: o['traces'][0]['steps'][0]['text'].update(root='not text'),
    lambda o: o['traces'][0]['steps'][0]['text'].update(result=7),
])
def test_invalid_oracle_hash_actions_and_expectations_fail_closed(mutate):
    expected = oracle()
    mutate(expected)
    with pytest.raises(ValueError):
        validation.validate_oracle(expected, IR, 'a' * 64)


def test_missing_or_extra_snapshots_fail_instead_of_truncating():
    steps = oracle()['traces'][0]['steps']
    result = validation.compare_text_snapshots(steps, [{'text': steps[0]['text']}])
    assert not result['passed'] and result['mismatches'][-1]['error'] == 'snapshot_count'


def test_existing_output_is_rejected_before_reading_inputs(tmp_path):
    output = tmp_path / 'already-existing'
    output.mkdir()
    with pytest.raises((ValueError, FileExistsError)):
        validation.verify_case(tmp_path / 'missing.apk', output, tmp_path / 'missing-oracle.json', 'self_authored_fixture')


def test_conversion_finishes_before_oracle_is_opened_and_child_gets_only_apk(tmp_path, monkeypatch):
    output = tmp_path / 'verification'
    apk = tmp_path / 'input.apk'
    apk.write_bytes(b'unit-only-not-an-apk')
    digest = validation.sha256(apk)
    oracle_file = tmp_path / 'oracle.json'
    data = oracle()
    data['source_apk_sha256'] = digest
    oracle_file.write_text(json.dumps(data), encoding='utf-8')
    expected_ir = deepcopy(IR)
    expected_ir['source']['sha256'] = digest
    conversion_finished = False
    read_bytes = Path.read_bytes

    def guarded_read(path):
        if path == oracle_file:
            assert conversion_finished, 'Oracle opened before converter finished'
        return read_bytes(path)

    def child(command, directory, timeout=180):
        nonlocal conversion_finished
        if '-m' in command:
            assert str(oracle_file) not in command
            assert command[command.index('convert') + 1] == str(apk.resolve())
            dest = Path(command[command.index('--out') + 1])
            dest.mkdir(parents=True)
            validation.write_json(dest / 'migration-ir.json', expected_ir)
            validation.write_json(dest / 'report.json', {'source_apk_sha256': digest, 'native_project_generated': True})
            conversion_finished = True
        return {'returncode': 0, 'argv': list(map(str, command))}

    monkeypatch.setattr(Path, 'read_bytes', guarded_read)
    monkeypatch.setattr(validation, 'run_logged', child)
    result = validation.verify_case(apk, output, oracle_file, 'self_authored_fixture')
    assert result['passed'], result
    assert result['oracle']['status'] == 'loaded_after_conversion'
    assert result['conversion']['oracle_supplied_to_child'] is False
    # A later build updates its own report; the conversion-stage evidence stays valid.
    validation.write_json(output / 'conversion/report.json', {'harmony_build': 'passed_unsigned'})
    snapshot = result['conversion_report']
    assert validation.sha256(snapshot['path']) == snapshot['sha256']
    assert validation.read_json(snapshot['path'])['native_project_generated'] is True
