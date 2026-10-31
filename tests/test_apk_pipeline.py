from pathlib import Path
import json
import zipfile
import pytest
from hongqian.frontend import analyze_apk, ROOT
from hongqian.codegen import generate_project
from hongqian.semantics import run_trace


@pytest.fixture(scope="module")
def models():
    apk_root = ROOT / "artifacts/apks"
    if not (apk_root / "counter.apk").exists(): pytest.skip("Build real fixtures first")
    return {name: analyze_apk(apk_root / (name + ".apk")) for name in ["counter", "echo", "sum", "counter_variant", "unsupported_service"]}


def test_real_binary_apks_to_native_project(models, tmp_path):
    for name in ["counter", "echo", "sum", "counter_variant"]:
        ir = models[name]
        assert ir["status"] == "supported", ir["diagnostics"]
        output = generate_project(ir, tmp_path / name)
        assert (output / "entry/src/main/ets/pages/Index.ets").exists()
        with zipfile.ZipFile(ROOT / "artifacts/apks" / (name + ".apk")) as z:
            assert z.read("classes.dex").startswith(b"dex\n")
            assert not z.read("AndroidManifest.xml").startswith(b"<")


def test_apk_payload_changes_are_recovered_not_package_templates(models):
    actions = [{"click": "increment"}, {"click": "increment"}, {"click": "reset"}]
    a = run_trace(models["counter"], actions)
    b = run_trace(models["counter_variant"], actions)
    assert [s["text"]["result"] for s in a["snapshots"]] == ["7", "10", "13", "7"]
    assert [s["text"]["result"] for s in b["snapshots"]] == ["12", "10", "8", "12"]


def test_input_semantics(models):
    result = run_trace(models["echo"], [{"input": "input", "text": "鸿蒙"}, {"click": "echo"}])
    assert result["snapshots"][-1]["text"]["result"] == "Hello, 鸿蒙"
    result = run_trace(models["sum"], [{"input": "left", "text": "-7"}, {"input": "right", "text": "10"}, {"click": "add"}])
    assert result["snapshots"][-1]["text"]["result"] == "3"
    assert result["device_execution"] is False


def test_background_service_is_not_silently_dropped(models):
    assert models["unsupported_service"]["status"] == "blocked"
    assert any("Service" in d["message"] for d in models["unsupported_service"]["diagnostics"])


def test_apk_frontend_rejects_native_multidex_and_traversal(tmp_path):
    for member in ["lib/arm64-v8a/libtest.so", "classes10.dex", "../outside.txt"]:
        apk = tmp_path / "bad.apk"
        with zipfile.ZipFile(apk, "w") as z:
            z.writestr("AndroidManifest.xml", b"test")
            z.writestr("classes.dex", b"dex\n035\0")
            z.writestr(member, b"test")
        ir = analyze_apk(apk)
        assert ir["status"] == "blocked"
        assert ir["diagnostics"]
