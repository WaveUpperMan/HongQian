"""Real binary DEX multi-page explicit Intent regression, not an external-app/device claim."""
import json
import os
from pathlib import Path
import zipfile

import pytest

from hongqian.frontend import analyze_apk
from hongqian.semantics import run_trace


def test_real_multipage_ledger_apk_navigation_extras_resume_and_restart():
    value = os.environ.get("HONGQIAN_MULTIPAGE_APK")
    if not value:
        pytest.skip("Set HONGQIAN_MULTIPAGE_APK to an APK built by scripts/build_multipage_fixture.py")
    apk = Path(value)
    assert apk.is_file(), "Explicit multipage APK must exist"
    with zipfile.ZipFile(apk) as z:
        assert z.read("classes.dex").startswith(b"dex\n")
        assert not z.read("AndroidManifest.xml").lstrip().startswith(b"<")
    ir = analyze_apk(apk)
    assert ir["status"] == "supported", json.dumps(ir["diagnostics"], ensure_ascii=False)
    assert ir["entry_page"] == "MainActivity"
    assert [p["id"] for p in ir["pages"]] == ["MainActivity", "DetailActivity"]
    trace = run_trace(ir, [
        {"input": "item_name", "text": "鸿蒙书"},
        {"input": "item_price", "text": "55"},
        {"click": "open_detail"},
        {"click": "add_ten"},
        {"click": "confirm_save"},
        {"restart": True},
        {"input": "item_name", "text": "Pen"},
        {"input": "item_price", "text": "20"},
        {"click": "open_detail"},
        {"click": "cancel_back"},
        {"click": "open_detail"},
        {"back": True},
        {"click": "reset_store"},
        {"restart": True},
    ])
    assert trace["device_execution"] is False
    assert trace["snapshots"][3]["page"] == "DetailActivity"
    assert trace["snapshots"][3]["text"]["detail_title"] == "Item: 鸿蒙书"
    assert trace["snapshots"][3]["text"]["detail_amount"] == "Amount=55 (VIP)"
    assert trace["snapshots"][4]["text"]["detail_amount"] == "Amount=65 (VIP)"
    assert trace["snapshots"][5]["page"] == "MainActivity"
    assert trace["snapshots"][5]["text"]["summary"] == "鸿蒙书=65"
    assert trace["snapshots"][6]["text"]["summary"] == "鸿蒙书=65"
    assert trace["snapshots"][10]["text"]["summary"] == "鸿蒙书=65"
    assert trace["snapshots"][12]["page"] == "MainActivity"
    assert trace["snapshots"][12]["text"]["summary"] == "鸿蒙书=65"
    assert trace["snapshots"][14]["text"]["summary"] == "No record"
