"""Real binary APK local-storage regression, not an external-app/device claim."""
import json
import os
from pathlib import Path
import zipfile

import pytest

from hongqian.frontend import analyze_apk
from hongqian.semantics import run_trace


def test_real_storage_note_apk_persists_across_restart_and_clear():
    value = os.environ.get("HONGQIAN_STORAGE_APK")
    if not value:
        pytest.skip("Set HONGQIAN_STORAGE_APK to an APK built by scripts/build_storage_fixture.py")
    apk = Path(value)
    assert apk.is_file(), "Explicit storage APK must exist"
    with zipfile.ZipFile(apk) as z:
        assert z.read("classes.dex").startswith(b"dex\n")
        assert not z.read("AndroidManifest.xml").lstrip().startswith(b"<")
    ir = analyze_apk(apk)
    assert ir["status"] == "supported", json.dumps(ir["diagnostics"], ensure_ascii=False)
    stores = {s["store"] for s in ir.get("storage", [])}
    assert stores == {"hq_notes_store", "activity:MainActivity"}
    trace = run_trace(ir, [
        {"input": "note", "text": "Hello 鸿蒙"},
        {"click": "save"},
        {"restart": True},
        {"input": "note", "text": "Unsaved edit"},
        {"restart": True},
        {"input": "note", "text": "Second save"},
        {"click": "save"},
        {"restart": True},
        {"click": "clear"},
        {"restart": True},
    ])
    assert trace["device_execution"] is False
    assert [s["text"]["status"] for s in trace["snapshots"]] == [
        "Empty",
        "Empty",
        "Saved #1: Hello 鸿蒙",
        "Saved #1: Hello 鸿蒙",
        "Saved #1: Hello 鸿蒙",
        "Saved #1: Hello 鸿蒙",
        "Saved #1: Hello 鸿蒙",
        "Saved #2: Second save",
        "Saved #2: Second save",
        "Empty",
        "Empty",
    ]
    assert trace["snapshots"][3]["text"]["note"] == "Hello 鸿蒙"
    assert trace["snapshots"][5]["text"]["note"] == "Hello 鸿蒙"
    assert trace["snapshots"][8]["text"]["note"] == "Second save"
    assert trace["snapshots"][10]["text"]["note"] == ""
