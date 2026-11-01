"""Evidence checks for the fixture harness; these do not execute a device."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/verify_harmony_emulator.py"
SPEC = importlib.util.spec_from_file_location("emulator_smoke", SCRIPT)
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


def widget(ident="result", text="7", bundle=None, visible="true", typ="Text", children=None):
    attributes = {"id": ident, "text": text, "type": typ, "visible": visible,
                  "bounds": "[10,20][30,40]", "enabled": "true", "clickable": "true"}
    if bundle is not None:
        attributes["bundleName"] = bundle
    return {"attributes": attributes, "children": children or []}


def test_selector_keeps_the_app_window_boundary():
    tree = widget(ident="", bundle="org.example.owned", children=[
        widget(), widget(ident="", bundle="other.app", children=[widget(text="wrong")])])
    assert smoke.find_widget(tree, "org.example.owned", "result", "Text")["text"] == "7"
    with pytest.raises(ValueError, match="found 0"):
        smoke.find_widget(tree, "not.present", "result", "Text")


def test_hidden_or_duplicate_widgets_are_never_guessed():
    hidden = widget(ident="", bundle="org.example.owned", visible="false", children=[widget()])
    with pytest.raises(ValueError, match="found 0"):
        smoke.find_widget(hidden, "org.example.owned", "result", "Text")
    duplicate = widget(ident="", bundle="org.example.owned", children=[widget(), widget()])
    with pytest.raises(ValueError, match="found 2"):
        smoke.find_widget(duplicate, "org.example.owned", "result", "Text")


@pytest.mark.parametrize("bounds", ["[0,0][0,20]", "[0,0][200,200]", "[-2,0][20,20]", "invalid"])
def test_empty_or_offscreen_ui_bounds_are_rejected(bounds):
    with pytest.raises(ValueError):
        smoke.bounds_center(bounds, "[0,0][100,100]")
    assert smoke.bounds_center("[10,20][30,40]", "[0,0][100,100]") == (20, 30)


@pytest.mark.parametrize("output", [
    "[Info] msg:error: failed to install bundle. code:301 error: user not exist.",
    "error: failed to start ability.\nError Code:10106102",
    "[Fail]Connect failed", "DumpLayout failed:Get window nodes failed",
])
def test_hdc_zero_exit_status_does_not_hide_device_failure(output):
    with pytest.raises(RuntimeError):
        smoke.check_command(0, output)


def test_positive_success_message_is_required_for_installation():
    smoke.check_command(0, "No Error")
    smoke.check_command(0, "msg:install bundle successfully.", "install bundle successfully.")
    with pytest.raises(RuntimeError, match="did not confirm"):
        smoke.check_command(0, "AppMod finish", "install bundle successfully.")


def test_device_timeout_retains_the_failed_command(tmp_path, monkeypatch):
    import subprocess

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1, output=b"partial original output")

    monkeypatch.setattr(smoke.subprocess, "run", timeout)
    device = smoke.Device("hdc.exe", "127.0.0.1:10001", tmp_path)
    with pytest.raises(RuntimeError):
        device.run("shell", "param", "get", "bootevent.boot.completed")
    record = json.loads((tmp_path / "commands.jsonl").read_text(encoding="utf-8"))
    assert record["returncode"] is None and record["error"] == "timeout"
    assert "partial original output" in Path(record["log"]).read_text(encoding="utf-8")


def test_emulator_status_is_not_assigned_to_an_arbitrary_target(tmp_path):
    for target in ("device-usb-serial", "10.1.2.3:10001", "127.0.0.1:99999"):
        with pytest.raises(ValueError):
            smoke.Device("hdc.exe", target, tmp_path)


def test_screenshot_confirmation_requires_an_actual_png(tmp_path):
    fake = tmp_path / "empty.png"
    fake.write_bytes(b"")
    with pytest.raises(ValueError, match="not a PNG"):
        smoke.validate_png(fake)


def test_a_report_cannot_accept_a_hap_modified_after_build(tmp_path):
    import hashlib

    project = tmp_path / "counter/harmony"
    (project / "AppScope").mkdir(parents=True)
    scope = project / "AppScope/app.json5"
    scope.write_text('{"app":{"bundleName":"org.example.owned"}}', encoding="utf-8")
    (project / "migration-ir.json").write_text('{"source":{"sha256":"apk-hash"}}', encoding="utf-8")
    hap = project / "old.hap"
    hap.write_bytes(b"changed bytes")
    build_path = project / "build-result.json"
    smoke.write_json(build_path, {
        "harmony_build": "passed_unsigned", "project": str(project),
        "source_snapshot": {"files": {"AppScope/app.json5": hashlib.sha256(scope.read_bytes()).hexdigest()}},
        "artifacts": [{"path": str(hap), "sha256": "stale-hash", "signed": False}],
    })
    smoke.write_json(project / "MIGRATION_STATUS.json", {
        "harmony_build": "passed_unsigned", "source_apk_sha256": "apk-hash", "build_evidence": str(build_path),
    })
    with pytest.raises(ValueError, match="HAP changed"):
        smoke.fixture_artifact(tmp_path, "counter")


def test_input_method_consent_stops_before_typing_or_accepting(tmp_path, monkeypatch):
    bundle = "org.example.owned"
    before = widget(ident="", bundle=bundle, children=[widget(ident="input", typ="TextInput")])
    before["attributes"]["bounds"] = "[0,0][100,100]"
    consent = widget(ident="", bundle="com.huawei.hmos.inputmethod", children=[
        widget(ident="Paf.Permission.button_confirm", typ="Button", text="同意")])
    dumps = iter([(before, "before.json"), (consent, "privacy.json")])
    device = smoke.Device("hdc.exe", "127.0.0.1:10001", tmp_path)
    calls = []
    monkeypatch.setattr(device, "dump", lambda *args: next(dumps))
    monkeypatch.setattr(device, "run", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    with pytest.raises(smoke.InputMethodConsentBlocked):
        device.fill(tmp_path, bundle, "input", "Harmony")
    assert calls == [("shell", "uitest", "uiInput", "click", 20, 30)]


def test_fill_replaces_existing_text_using_verified_keycodes(tmp_path, monkeypatch):
    bundle = "org.example.owned"
    tree = widget(ident="", bundle=bundle, children=[widget(ident="input", typ="TextInput", text="0")])
    tree["attributes"]["bounds"] = "[0,0][100,100]"
    tree["children"][0]["attributes"]["focused"] = "true"
    device = smoke.Device("hdc.exe", "127.0.0.1:10001", tmp_path)
    calls = []
    monkeypatch.setattr(device, "dump", lambda *args: (tree, "layout.json"))
    monkeypatch.setattr(device, "run", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    device.fill(tmp_path, bundle, "input", "1")
    assert calls == [
        ("shell", "uitest", "uiInput", "click", 20, 30),
        ("shell", "uitest", "uiInput", "keyEvent", 2072, 2017),
        ("shell", "uitest", "uiInput", "keyEvent", 2055),
        ("shell", "uitest", "uiInput", "text", "1"),
    ]


def test_lost_focus_prevents_key_injection(tmp_path, monkeypatch):
    tree = widget(ident="", bundle="org.example.owned", children=[widget(ident="input", typ="TextInput")])
    tree["attributes"]["bounds"] = "[0,0][100,100]"
    device = smoke.Device("hdc.exe", "127.0.0.1:10001", tmp_path)
    calls = []
    monkeypatch.setattr(device, "dump", lambda *args: (tree, "layout.json"))
    monkeypatch.setattr(device, "run", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(smoke.time, "sleep", lambda _: None)
    with pytest.raises(ValueError, match="did not retain focus"):
        device.fill(tmp_path, "org.example.owned", "input", "Harmony")
    assert all("text" not in call and "keyEvent" not in call for call in calls)
