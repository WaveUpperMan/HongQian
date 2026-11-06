"""Real binary APK listener regression, not an external-app/device claim."""
import json
import os
from pathlib import Path
import zipfile

import pytest

from hongqian.frontend import analyze_apk
from hongqian.semantics import run_trace, widgets


def test_real_anonymous_listener_apk_keeps_capture_and_click_timing():
    value = os.environ.get('HONGQIAN_LISTENER_APK')
    if not value:
        pytest.skip('Set HONGQIAN_LISTENER_APK to an APK built by scripts/build_listener_fixture.py')
    apk = Path(value)
    assert apk.is_file(), 'Explicit listener APK must exist'
    with zipfile.ZipFile(apk) as z:
        assert z.read('classes.dex').startswith(b'dex\n')
        assert not z.read('AndroidManifest.xml').lstrip().startswith(b'<')
    # Converter receives only the APK; fixture sources/expected values stay in this test.
    ir = analyze_apk(apk)
    assert ir['status'] == 'supported', json.dumps(ir['diagnostics'], ensure_ascii=False)
    assert len(ir['handlers']) == 2
    assert widgets(ir)['add']['on_click'] != widgets(ir)['reset']['on_click']
    actions = [{'input': 'amount', 'text': '3'}, {'click': 'add'}, {'click': 'add'},
               {'input': 'amount', 'text': '-4'}, {'click': 'add'}, {'click': 'reset'}]
    result = run_trace(ir, actions)
    assert result['device_execution'] is False
    assert [s['state']['count'] for s in result['snapshots']] == [7, 7, 10, 13, 13, 9, 7]
    assert [s['text']['result'] for s in result['snapshots']] == [
        'Count=7', 'Count=7', 'Count=10:3', 'Count=13:3', 'Count=13:3', 'Count=9:-4', 'Count=7:-4']
