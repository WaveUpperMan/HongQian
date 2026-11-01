"""Check minimum-SDK configuration without a local HarmonyOS toolchain."""

import json

import pytest

from hongqian.codegen import generate_project


@pytest.fixture
def supported_ir():
    return {
        "schema_version": "0.1",
        "source": {"sha256": "a" * 64},
        "status": "supported",
        "ui": {"type": "column", "id": "root", "children": []},
        "state": [],
        "on_start": [],
        "handlers": [],
        "diagnostics": [],
    }


@pytest.mark.parametrize("minimum_sdk", ["6.0.0(20)", "6.1.1(24)", "26.0.0"])
def test_minimum_sdk_does_not_pin_the_compiler_sdk(tmp_path, supported_ir, minimum_sdk):
    project = generate_project(supported_ir, tmp_path / "project", sdk_version=minimum_sdk)
    profile = json.loads((project / "build-profile.json5").read_text(encoding="utf-8"))
    product = profile["app"]["products"][0]

    assert product["compatibleSdkVersion"] == minimum_sdk
    assert product["runtimeOS"] == "HarmonyOS"
    assert "compileSdkVersion" not in product
    assert "targetSdkVersion" not in product
    assert profile["app"]["signingConfigs"] == []
    status = json.loads((project / "MIGRATION_STATUS.json").read_text(encoding="utf-8"))
    assert status["sdk_version_requested"] == minimum_sdk
    assert status["harmony_build"] == status["signing"] == "not_run"


def test_default_sdk_remains_the_minimum_compatible_version(tmp_path, supported_ir):
    project = generate_project(supported_ir, tmp_path / "project")
    profile = json.loads((project / "build-profile.json5").read_text(encoding="utf-8"))

    assert profile["app"]["products"][0]["compatibleSdkVersion"] == "6.0.0(20)"


@pytest.mark.parametrize(
    "invalid_sdk",
    [
        "",
        "20",
        "26.0",
        "26.0.0.0",
        "6.0.0()",
        "6.0.0(20",
        "6.0.0(20)(21)",
        "26.0.0-beta1",
        " 26.0.0",
        "26.0.0 ",
        "26.0.0\n",
        "２６.0.0",
        "../26.0.0",
        '26.0.0\",\"compileSdkVersion\":\"6.0.0(20)',
        "26.0.0;malicious()",
        "26.0.0$(malicious)",
        None,
        20,
    ],
)
def test_invalid_minimum_sdk_is_rejected_before_writing_files(tmp_path, supported_ir, invalid_sdk):
    destination = tmp_path / "project"

    with pytest.raises(ValueError, match="minimum SDK version"):
        generate_project(supported_ir, destination, sdk_version=invalid_sdk)

    assert not destination.exists()
