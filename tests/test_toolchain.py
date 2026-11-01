"""Build evidence must describe this attempt, not an old file or skipped signing."""
import json
from pathlib import Path
import zipfile

import pytest

from hongqian import toolchain


@pytest.fixture
def build_setup(tmp_path, monkeypatch):
    project = tmp_path / "中文工程" / "harmony"
    project.mkdir(parents=True)
    (project / "MIGRATION_STATUS.json").write_text(json.dumps({
        "source_apk_sha256": "a" * 64, "harmony_build": "not_run", "signing": "not_run",
        "installation": "not_run", "device_behavior_comparison": "not_run"}))
    (project / "build-profile.json5").write_text('{"app":{"signingConfigs":[]}}')
    (project / "AppScope").mkdir()
    (project / "AppScope/app.json5").write_text('{"app":{"bundleName":"org.hongqian.test"}}')
    (project / "Index.ets").write_text("generated source")
    (project.parent / "report.json").write_text(json.dumps({"source_apk_sha256": "a" * 64,
                                                          "harmony_build": "not_run"}))
    ide = tmp_path / "DevEco Studio"
    (ide / "tools/hvigor/bin").mkdir(parents=True)
    (ide / "tools/hvigor/bin/hvigorw.js").write_text("tool")
    monkeypatch.setenv("HOME", "original-home")
    monkeypatch.setenv("USERPROFILE", "original-profile")
    return project, ide, tmp_path / "work", tmp_path / "cache"


def fake_tools(monkeypatch, *, build_code=0, produce=True, invalid=False,
               module_json='{"app":{"bundleName":"org.hongqian.test"}}',
               bytecode=b"PANDA\x00\x00\x00compiled"):
    calls = []

    def run(command, cwd, env, log, timeout):
        calls.append((command, cwd, env))
        assert env["HOME"] == "original-home"
        assert env["USERPROFILE"] == "original-profile"
        assert str(cwd).isascii()
        assert " " not in env["HVIGOR_USER_HOME"]
        Path(log).write_text("test tool output\n", encoding="utf-8")
        is_build = "assembleHap" in command
        if is_build and produce:
            output = Path(cwd) / "entry/build/default/outputs/default"
            output.mkdir(parents=True)
            with zipfile.ZipFile(output / "entry-default-unsigned.hap", "w") as archive:
                archive.writestr("module.json", module_json)
                if not invalid:
                    archive.writestr("ets/modules.abc", bytecode)
        return {"command": [str(x) for x in command], "returncode": build_code if is_build else 0,
                "log": str(log)}

    monkeypatch.setattr(toolchain, "_run", run)
    return calls


def test_fresh_build_copies_code_records_hashes_and_keeps_signing_separate(build_setup, monkeypatch):
    project, ide, work, cache = build_setup
    (project / "private.p12").write_bytes(b"do-not-copy")
    calls = fake_tools(monkeypatch)
    result = toolchain.build_project(project, ide, work, cache)
    stage = Path(result["staging_project"])
    assert (stage / "Index.ets").read_text(encoding="utf-8") == "generated source"
    assert not (stage / "private.p12").exists()
    assert "private.p12" not in result["source_snapshot"]["files"]
    assert result["harmony_build"] == "passed_unsigned"
    assert result["signing"] == result["installation"] == "not_run"
    assert len(result["artifacts"]) == 1
    assert result["artifacts"][0]["signed"] is False
    assert Path(result["artifacts"][0]["path"]).is_file()
    assert json.loads((project.parent / "report.json").read_text(encoding="utf-8"))["harmony_build"] == "passed_unsigned"
    assert len(calls) == 5


def test_old_hap_cannot_satisfy_a_new_build(build_setup, monkeypatch):
    project, ide, work, cache = build_setup
    old = project / "entry/build/default/outputs/default/old-unsigned.hap"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"stale")
    fake_tools(monkeypatch, produce=False)
    result = toolchain.build_project(project, ide, work, cache)
    assert result["harmony_build"] == "failed"
    assert "no fresh unsigned HAP" in result["error"]
    assert result["artifacts"] == []
    assert old.read_bytes() == b"stale"


@pytest.mark.parametrize("code,invalid", [(4, False), (0, True)])
def test_failed_or_uncompiled_output_never_marks_build_passed(build_setup, monkeypatch, code, invalid):
    project, ide, work, cache = build_setup
    fake_tools(monkeypatch, build_code=code, invalid=invalid)
    result = toolchain.build_project(project, ide, work, cache)
    assert result["harmony_build"] == "failed"
    assert result["artifacts"] == []
    assert Path(result["evidence_file"]).is_file()
    assert json.loads((project / "MIGRATION_STATUS.json").read_text(encoding="utf-8"))["harmony_build"] == "failed"


def test_unsigned_runner_refuses_account_signing_configuration(build_setup, monkeypatch):
    project, ide, work, cache = build_setup
    (project / "build-profile.json5").write_text('{"app":{"signingConfigs":[{"name":"private"}]}}')
    fake_tools(monkeypatch)
    with pytest.raises(ValueError, match="refuses signingConfigs"):
        toolchain.build_project(project, ide, work, cache)
    assert not work.exists()


def test_repeated_builds_use_distinct_empty_staging_directories(build_setup, monkeypatch):
    project, ide, work, cache = build_setup
    fake_tools(monkeypatch)
    first = toolchain.build_project(project, ide, work, cache)
    fake_tools(monkeypatch, produce=False)
    second = toolchain.build_project(project, ide, work, cache)
    assert first["harmony_build"] == "passed_unsigned"
    assert second["harmony_build"] == "failed"
    assert first["staging_project"] != second["staging_project"]
    assert Path(first["artifacts"][0]["path"]).is_file()


def test_new_artifact_does_not_inherit_old_harmony_device_result(build_setup, monkeypatch):
    project, ide, work, cache = build_setup
    for path in (project / "MIGRATION_STATUS.json", project.parent / "report.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        report.update(harmony_device_behavior="passed", installation="passed",
                      harmony_emulator_behavior="passed", emulator_evidence={"path": "old-result.json", "hap_sha256": "old"},
                      device_behavior_comparison="passed", android_device_behavior="passed")
        path.write_text(json.dumps(report), encoding="utf-8")
    fake_tools(monkeypatch)
    result = toolchain.build_project(project, ide, work, cache)
    assert result["harmony_build"] == "passed_unsigned"
    for path in (project / "MIGRATION_STATUS.json", project.parent / "report.json"):
        report = json.loads(path.read_text(encoding="utf-8"))
        assert report["harmony_device_behavior"] == report["installation"] == "not_run"
        assert report["harmony_emulator_behavior"] == "not_run"
        assert "emulator_evidence" not in report
        assert report["device_behavior_comparison"] == "not_run"
        assert report["android_device_behavior"] == "passed"


@pytest.mark.parametrize("module_json,bytecode", [
    ('{"app":{"bundleName":"org.some.other"}}', b"PANDA\x00\x00\x00compiled"),
    ('{"app":{"bundleName":"org.hongqian.test"}}', b"arbitrary nonempty data"),
    ('invalid json', b"PANDA\x00\x00\x00compiled"),
    ('[]', b"PANDA\x00\x00\x00compiled"),
])
def test_hap_must_contain_valid_bytecode_and_the_expected_bundle(build_setup, monkeypatch, module_json, bytecode):
    project, ide, work, cache = build_setup
    fake_tools(monkeypatch, module_json=module_json, bytecode=bytecode)
    result = toolchain.build_project(project, ide, work, cache)
    assert result["harmony_build"] == "failed"
    assert result["artifacts"] == []
    assert Path(result["evidence_file"]).is_file()


@pytest.mark.parametrize("error", [RuntimeError("encrypted ZIP"), NotImplementedError("compression method")])
def test_unsupported_zip_retains_a_failed_attempt_report(build_setup, monkeypatch, error):
    project, ide, work, cache = build_setup
    fake_tools(monkeypatch)

    def reject_archive(*args):
        raise error

    monkeypatch.setattr(toolchain, "_validate_hap", reject_archive)
    result = toolchain.build_project(project, ide, work, cache)
    assert result["harmony_build"] == "failed"
    assert result["error"] == str(error)
    assert Path(result["evidence_file"]).is_file()
