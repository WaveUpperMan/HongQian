"""Record local emulator observations against the exact HAP that was built.

This validates our local evidence files and prevents stale-result reuse. It is
recordkeeping, not remote attestation or a claim about a physical device.
"""
import hashlib
import json
from pathlib import Path
import re
import zipfile
import zlib

from .toolchain import _validate_hap


def _read(path):
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _same_path(left, right):
    return Path(left).resolve() == Path(right).resolve()


def _evidence_path(value, run_root):
    path = Path(value).resolve()
    if not path.is_relative_to(run_root) or not path.is_file():
        raise ValueError("UI evidence must be an existing file inside its run directory")
    return path


def _observed_text(tree, bundle, ident):
    matches = []

    def walk(node, owner=None, visible=True):
        if not isinstance(node, dict) or not isinstance(node.get("attributes"), dict):
            raise ValueError("Malformed saved UI tree")
        attributes = node["attributes"]
        owner = attributes.get("bundleName") or owner
        visible = visible and attributes.get("visible") not in (False, "false")
        if (owner == bundle and visible and attributes.get("visible") in (True, "true")
                and attributes.get("id") == ident
                and attributes.get("type") in ("Text", "TextInput")):
            matches.append(attributes.get("text", ""))
        children = node.get("children", [])
        if not isinstance(children, list):
            raise ValueError("Malformed saved UI children")
        for child in children:
            walk(child, owner, visible)

    walk(tree)
    if len(matches) != 1:
        raise ValueError("Saved UI does not uniquely identify the expected app widget")
    return matches[0]


def _validate_steps(result, run_root):
    steps = result.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("Successful emulator evidence requires observed UI steps")
    for step in steps:
        expected = step.get("expected")
        if (not isinstance(expected, dict) or not expected
                or any(not isinstance(v, str) for v in expected.values())
                or expected != step.get("observed")):
            raise ValueError("Emulator step expectations and observations do not agree")
        layout = _read(_evidence_path(step["layout"], run_root))
        actual = {ident: _observed_text(layout, result["bundle_name"], ident) for ident in expected}
        if actual != expected:
            raise ValueError("Saved UI does not match the recorded observation")
        screenshot = step["screenshot"]
        path = _evidence_path(screenshot["path"], run_root)
        data = path.read_bytes()
        if (len(data) < 32 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR"
                or _sha(path) != screenshot["sha256"]):
            raise ValueError("Screenshot is missing, changed, or not a PNG")
        dimensions = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        if (min(dimensions) <= 0
                or dimensions != (screenshot.get("width"), screenshot.get("height"))):
            raise ValueError("Screenshot dimensions do not match the recorded image")


def _markdown(text, updates):
    lines = text.splitlines()
    found = set()
    for index, line in enumerate(lines):
        for key in ("installation", "harmony_emulator_behavior"):
            if line.startswith("| " + key + " |"):
                lines[index] = f"| {key} | {updates[key]} |"
                found.add(key)
    if "harmony_emulator_behavior" not in found:
        for index, line in enumerate(lines):
            if line.startswith("| installation |"):
                lines.insert(index + 1, f"| harmony_emulator_behavior | {updates['harmony_emulator_behavior']} |")
                break
    evidence = updates["emulator_evidence"]
    note = f"Emulator evidence: `{evidence['path']}`; HAP SHA-256: `{evidence['hap_sha256']}`."
    lines = [line for line in lines if not line.startswith("Emulator evidence: ")]
    return "\n".join(lines + ["", note, ""])


def record_emulator_result(result_path):
    """Record validated evidence, reporting malformed metadata as a rejection."""
    try:
        return _record_emulator_result(result_path)
    except (KeyError, TypeError, AttributeError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
        raise ValueError("Malformed emulator evidence: " + str(exc)) from exc


def _record_emulator_result(result_path):
    """Record a passed fixture result after all evidence and HAP checks succeed."""
    path = Path(result_path).resolve()
    result = _read(path)
    if (result.get("passed") is not True
            or result.get("installation") != "passed_emulator_unsigned"
            or result.get("emulator_behavior") != "passed_emulator"
            or result.get("signing") != "not_run"):
        raise ValueError("Only passed, unsigned emulator results can be recorded")
    run_root = path.parent.parent
    summary = _read(run_root / "summary.json")
    target = summary.get("target", "")
    match = re.fullmatch(r"(?:127\.0\.0\.1|localhost):([0-9]{1,5})", target)
    if (summary.get("scope") != "HARMONY_EMULATOR_ONLY"
            or not match or not 1 <= int(match.group(1)) <= 65535
            or summary.get("device", {}).get("model", "").lower() != "emulator"
            or summary.get("device", {}).get("boot_completed") != "true"
            or summary.get("fixtures", {}).get(result.get("fixture")) != result):
        raise ValueError("Result lacks matching local emulator run evidence")

    project = Path(result["project"]).resolve()
    status_path = project / "MIGRATION_STATUS.json"
    status = _read(status_path)
    build_path = Path(result["build_evidence"]).resolve()
    if not status.get("native_project_generated") or status.get("harmony_build") != "passed_unsigned":
        raise ValueError("Project has no current successful unsigned build")
    if not _same_path(status["build_evidence"], build_path):
        raise ValueError("Emulator evidence refers to an older build")
    build = _read(build_path)
    if build.get("harmony_build") != "passed_unsigned" or not _same_path(build["project"], project):
        raise ValueError("Build evidence belongs to another project or did not pass")
    source_hash = result["source_apk_sha256"]
    if (not re.fullmatch(r"[0-9a-f]{64}", source_hash)
            or status.get("source_apk_sha256") != source_hash
            or _read(project / "migration-ir.json").get("source", {}).get("sha256") != source_hash):
        raise ValueError("Emulator evidence does not match the current source APK")
    scope_path = project / "AppScope/app.json5"
    bundle = _read(scope_path)["app"]["bundleName"]
    if (bundle != result["bundle_name"]
            or build.get("source_snapshot", {}).get("files", {}).get("AppScope/app.json5") != _sha(scope_path)):
        raise ValueError("AppScope changed after the recorded build")
    artifacts = build.get("artifacts", [])
    if (len(artifacts) != 1 or artifacts[0].get("signed") is not False
            or artifacts[0].get("sha256") != result["hap_sha256"]
            or not _same_path(artifacts[0]["path"], result["hap_path"])
            or _sha(result["hap_path"]) != result["hap_sha256"]
            or _sha(path.parent / "input-unsigned.hap") != result["hap_sha256"]):
        raise ValueError("Emulator evidence does not match the current HAP")
    _validate_hap(result["hap_path"], bundle)
    _validate_steps(result, run_root)

    report_path = project.parent / "report.json"
    report = _read(report_path) if report_path.is_file() else None
    if report is not None and report.get("source_apk_sha256") != source_hash:
        raise ValueError("Parent migration report belongs to another APK")
    markdown_path = project.parent / "report.md"
    markdown = markdown_path.read_text(encoding="utf-8") if markdown_path.is_file() else None
    updates = {"installation": "passed_emulator_unsigned", "harmony_emulator_behavior": "passed",
               "emulator_evidence": {"path": str(path), "hap_sha256": result["hap_sha256"], "target": target}}
    # All validation occurs above. Existing physical-device, Android and signing
    # evidence is not inferred from this emulator result or overwritten by it.
    status.update(updates)
    _write(status_path, status)
    if report is not None:
        report.update(updates)
        _write(report_path, report)
    if markdown is not None:
        markdown_path.write_text(_markdown(markdown, updates), encoding="utf-8")
    return {"project": str(project), **updates, "signing": status.get("signing", "not_run"),
            "harmony_device_behavior": status.get("harmony_device_behavior", "not_run"),
            "device_behavior_comparison": status.get("device_behavior_comparison", "not_run")}
