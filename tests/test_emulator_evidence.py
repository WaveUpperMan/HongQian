"""Prevent stale HAPs or missing UI evidence from becoming runtime claims."""
import base64
import hashlib
import json
from pathlib import Path
import shutil
import zipfile

import pytest

from hongqian.emulator_evidence import record_emulator_result


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def evidence(tmp_path):
    project = tmp_path / "validation/counter/harmony"
    project.mkdir(parents=True)
    source_hash, bundle = "a" * 64, "org.hongqian.test"
    scope = project / "AppScope/app.json5"
    write(scope, {"app": {"bundleName": bundle}})
    write(project / "migration-ir.json", {"source": {"sha256": source_hash}})
    build_path = project / "build-evidence/attempt/build-result.json"
    build_path.parent.mkdir(parents=True)
    hap = build_path.parent / "entry-default-unsigned.hap"
    with zipfile.ZipFile(hap, "w") as archive:
        archive.writestr("module.json", json.dumps({"app": {"bundleName": bundle}}))
        archive.writestr("ets/modules.abc", b"PANDA\x00\x00\x00compiled")
    build = {"project": str(project), "harmony_build": "passed_unsigned",
             "artifacts": [{"path": str(hap), "sha256": sha(hap), "signed": False}],
             "source_snapshot": {"files": {"AppScope/app.json5": sha(scope)}}}
    write(build_path, build)
    status = {"source_apk_sha256": source_hash, "native_project_generated": True,
              "harmony_build": "passed_unsigned", "build_evidence": str(build_path),
              "signing": "not_run", "installation": "not_run", "harmony_device_behavior": "not_run",
              "android_device_behavior": "not_run", "device_behavior_comparison": "not_run"}
    write(project / "MIGRATION_STATUS.json", status)
    write(project.parent / "report.json", status)
    (project.parent / "report.md").write_text("| Stage | Result |\n|---|---|\n| installation | not_run |\n", encoding="utf-8")
    directory = tmp_path / "device-run/counter"
    directory.mkdir(parents=True)
    shutil.copy2(hap, directory / "input-unsigned.hap")
    layout = directory / "initial.json"
    tree = {"attributes": {}, "children": [{"attributes": {"bundleName": bundle, "visible": "true"},
            "children": [{"attributes": {"visible": "true", "id": "result", "type": "Text", "text": "7"}}]}]}
    write(layout, tree)
    png = directory / "initial.png"
    png.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jB7kAAAAASUVORK5CYII="))
    result = {"fixture": "counter", "project": str(project), "bundle_name": bundle,
              "source_apk_sha256": source_hash, "build_evidence": str(build_path),
              "hap_path": str(hap), "hap_sha256": sha(hap), "passed": True,
              "installation": "passed_emulator_unsigned", "emulator_behavior": "passed_emulator", "signing": "not_run",
              "steps": [{"label": "initial", "expected": {"result": "7"}, "observed": {"result": "7"},
                         "layout": str(layout), "screenshot": {"path": str(png), "sha256": sha(png), "width": 1, "height": 1}}]}
    result_path = directory / "result.json"
    write(result_path, result)
    summary = {"scope": "HARMONY_EMULATOR_ONLY", "target": "127.0.0.1:10001",
               "device": {"model": "emulator", "boot_completed": "true"},
               "passed": False, "fixtures": {"counter": result, "echo": {"passed": False}}}
    write(directory.parent / "summary.json", summary)
    return project, result_path


def replace_result(path, change):
    result = read(path)
    change(result)
    write(path, result)
    summary = read(path.parent.parent / "summary.json")
    summary["fixtures"]["counter"] = result
    write(path.parent.parent / "summary.json", summary)


def originals(project):
    return {path: path.read_bytes() for path in (project / "MIGRATION_STATUS.json", project.parent / "report.json", project.parent / "report.md")}


def test_passed_fixture_is_recorded_even_when_another_fixture_failed(evidence):
    project, result_path = evidence
    recorded = record_emulator_result(result_path)
    assert recorded["harmony_emulator_behavior"] == "passed"
    assert recorded["installation"] == "passed_emulator_unsigned"
    assert recorded["signing"] == recorded["harmony_device_behavior"] == recorded["device_behavior_comparison"] == "not_run"
    for path in (project / "MIGRATION_STATUS.json", project.parent / "report.json"):
        report = read(path)
        assert report["emulator_evidence"]["hap_sha256"] == read(result_path)["hap_sha256"]
        assert report["android_device_behavior"] == "not_run"
    text = (project.parent / "report.md").read_text(encoding="utf-8")
    assert "| harmony_emulator_behavior | passed |" in text
    assert "Emulator evidence:" in text
    record_emulator_result(result_path)
    assert (project.parent / "report.md").read_text(encoding="utf-8").count("Emulator evidence:") == 1


@pytest.mark.parametrize("change", [
    lambda r: r.update(passed=False),
    lambda r: r.update(hap_sha256="b" * 64),
    lambda r: r.update(build_evidence=str(Path(r["project"]) / "old-build.json")),
    lambda r: r.update(source_apk_sha256="b" * 64),
    lambda r: r["steps"][0]["observed"].update(result="10"),
    lambda r: r.pop("steps"),
])
def test_failed_or_stale_results_leave_all_reports_unchanged(evidence, change):
    project, result_path = evidence
    before = originals(project)
    replace_result(result_path, change)
    with pytest.raises(ValueError):
        record_emulator_result(result_path)
    assert originals(project) == before


@pytest.mark.parametrize("tamper", ["layout", "screenshot", "copied_hap", "physical_target", "wrong_owner"])
def test_changed_or_nonemulator_evidence_is_rejected_before_writing(evidence, tamper):
    project, result_path = evidence
    before = originals(project)
    result = read(result_path)
    if tamper in ("layout", "wrong_owner"):
        path = Path(result["steps"][0]["layout"])
        tree = read(path)
        if tamper == "layout":
            tree["children"][0]["children"][0]["attributes"]["text"] = "10"
        else:
            tree["children"][0]["attributes"]["bundleName"] = "org.some.other"
        write(path, tree)
    elif tamper == "screenshot":
        Path(result["steps"][0]["screenshot"]["path"]).write_bytes(b"changed")
    elif tamper == "copied_hap":
        (result_path.parent / "input-unsigned.hap").write_bytes(b"other")
    else:
        path = result_path.parent.parent / "summary.json"
        summary = read(path)
        summary["target"] = "192.168.1.5:10001"
        write(path, summary)
    with pytest.raises(ValueError):
        record_emulator_result(result_path)
    assert originals(project) == before
