"""Reproduce APK-only conversion, then compare an independently sealed oracle.

All converter subprocesses finish before this process opens the oracle. This is
an input boundary, not an OS filesystem sandbox. The optional device stage is
local HarmonyOS-emulator-only; source Android/device parity is not claimed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
TEXT_TYPES = {"text", "input", "button"}
DEVICE_TYPES = {"text": "Text", "input": "TextInput", "button": "Button"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def normalize_actions(trace):
    """Translate the author format; startup is run_trace's initial snapshot."""
    if not isinstance(trace, list) or not trace or trace[0].get("action") != {"type": "start"}:
        raise ValueError("Each oracle trace must begin with exactly one start action")
    actions = []
    for step in trace[1:]:
        action = step.get("action", {})
        if (set(action) == {"type", "target", "value"} and action["type"] == "input"
                and isinstance(action["target"], str) and isinstance(action["value"], str)):
            actions.append({"input": action["target"], "text": action["value"]})
        elif (set(action) == {"type", "target"} and action["type"] == "click"
                and isinstance(action["target"], str)):
            actions.append({"click": action["target"]})
        else:
            raise ValueError("Unsupported oracle action: " + repr(action))
    return actions


def widget_map(layout):
    result = {}

    def visit(node):
        ident, typ = node.get("id"), node.get("type")
        if not isinstance(ident, str) or ident in result or typ not in {"column", "row", *TEXT_TYPES}:
            raise ValueError("Invalid or duplicate oracle widget")
        result[ident] = node
        for child in node.get("children", []):
            visit(child)

    visit(layout)
    return result


def canonical_layout(node):
    """Compare semantic layout and binding, ignoring cosmetic metadata only."""
    value = {"type": node["type"], "id": node["id"]}
    if node["type"] in TEXT_TYPES:
        value["text"] = node.get("text", "")
    if "on_click" in node:
        value["on_click"] = node["on_click"]
    if node["type"] in {"column", "row"}:
        value["children"] = [canonical_layout(child) for child in node.get("children", [])]
    return value


def expected_widgets(layout, step):
    """Include static labels/buttons as well as the oracle's dynamic widgets."""
    controls = widget_map(layout)
    expected = {ident: node.get("text", "") for ident, node in controls.items() if node["type"] in TEXT_TYPES}
    values = step.get("widgets")
    if not isinstance(values, dict) or not set(values) <= set(expected):
        raise ValueError("Oracle snapshot references unknown/non-text widgets")
    expected.update(values)
    if any(not isinstance(value, str) for value in expected.values()):
        raise ValueError("Oracle widget strings must be strings")
    return expected


def mapping_differences(expected, actual):
    differences = {}
    for key in sorted(set(expected) | set(actual)):
        if key not in expected:
            differences[key] = {"error": "unexpected", "actual": actual[key]}
        elif key not in actual:
            differences[key] = {"error": "missing", "expected": expected[key]}
        elif type(expected[key]) is not type(actual[key]) or expected[key] != actual[key]:
            differences[key] = {"expected": expected[key], "actual": actual[key]}
    return differences


def compare_snapshots(trace, actual, layout):
    mismatches = []
    for index, (step, snapshot) in enumerate(zip(trace, actual)):
        state = mapping_differences(step["state"], snapshot["state"])
        texts = mapping_differences(expected_widgets(layout, step), snapshot["text"])
        if state or texts:
            mismatches.append({"step": index, "action": step["action"], "state": state, "widgets": texts})
    if len(trace) != len(actual):
        mismatches.append({"error": "snapshot_count", "expected": len(trace), "actual": len(actual)})
    return {"passed": not mismatches, "expected_snapshots": len(trace),
            "compared_snapshots": min(len(trace), len(actual)), "mismatches": mismatches}


def converter_fingerprint():
    files = {p.relative_to(ROOT).as_posix(): sha256(p) for p in sorted((ROOT / "src/hongqian").glob("*.py"))}
    return {"files": files, "sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}


def convert_cases(manifest, manifest_path, output, sdk_version, timeout):
    """No oracle path or oracle contents are passed to converter children."""
    prepared, seen = [], set()
    for case in manifest.get("cases", []):
        name = case.get("case_name", "")
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) or name in seen:
            raise ValueError("Invalid or duplicate sealed case name")
        seen.add(name)
        apk = Path(case["apk_path"])
        if not apk.is_absolute():
            apk = manifest_path.parent / apk
        apk = apk.resolve()
        if not re.fullmatch(r"[a-f0-9]{64}", case["sha256"]) or sha256(apk) != case["sha256"]:
            raise ValueError("Sealed APK hash mismatch: " + name)
        prepared.append((name, apk, case["sha256"]))
    if not prepared:
        raise ValueError("Sealed manifest has no cases")
    results = {}
    for name, apk, digest in prepared:
        dest = output / name
        command = [sys.executable, "-m", "hongqian", "convert", str(apk), "--out", str(dest), "--sdk-version", sdk_version]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        env["PYTHONIOENCODING"] = "utf-8"
        started = utc_now()
        try:
            process = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                                     text=True, encoding="utf-8", errors="replace", timeout=timeout)
            code, stdout, stderr, error = process.returncode, process.stdout, process.stderr, None
        except subprocess.TimeoutExpired as exc:
            def decoded(value):
                return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
            code, stdout, stderr, error = None, decoded(exc.stdout), decoded(exc.stderr), "conversion timeout"
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "convert.stdout.log").write_text(stdout, encoding="utf-8")
        (dest / "convert.stderr.log").write_text(stderr, encoding="utf-8")
        result = {"case_name": name, "apk_path": str(apk), "source_apk_sha256": digest,
                  "conversion": {"argv": command, "started_utc": started, "finished_utc": utc_now(),
                                 "returncode": code, "input_artifacts": [{"kind": "apk", "sha256": digest}],
                                 "oracle_supplied_to_child": False},
                  "project": str(dest / "harmony"), "host": {"status": "not_run"},
                  "emulator": {"status": "not_run"}}
        if error:
            result["conversion"]["error"] = error
        for filename in ("migration-ir.json", "report.json"):
            path = dest / filename
            if path.is_file():
                result[filename] = {"path": str(path), "sha256": sha256(path)}
        if (dest / "report.json").is_file():
            result["conversion"]["report"] = read_json(dest / "report.json")
        if sha256(apk) != digest:
            raise ValueError("APK changed during conversion: " + name)
        write_json(dest / "conversion-execution.json", result["conversion"])
        results[name] = result
    return results


def compare_host(case_name, oracle_case, result, output):
    from hongqian.semantics import run_trace

    ir_path = output / case_name / "migration-ir.json"
    if not ir_path.is_file() or result["conversion"]["returncode"] != 0:
        return {"status": "blocked_conversion", "passed": False, "snapshots_checked": 0}
    ir = read_json(ir_path)
    if ir.get("source", {}).get("sha256") != result["source_apk_sha256"]:
        raise ValueError("Generated IR source hash mismatch")
    layout_matches = canonical_layout(oracle_case["layout"]) == canonical_layout(ir["ui"])
    traces = []
    for index, trace in enumerate(oracle_case["traces"]):
        actions = normalize_actions(trace)
        actual = run_trace(ir, actions)
        traces.append({"trace_index": index, "actions": actions,
                       **compare_snapshots(trace, actual["snapshots"], oracle_case["layout"]),
                       "actual_snapshots": actual["snapshots"]})
    host = {"status": "passed" if layout_matches and all(trace["passed"] for trace in traces) else "failed",
            "passed": layout_matches and all(trace["passed"] for trace in traces),
            "scope": "HOST_IR_ONLY", "layout_matches": layout_matches,
            "state_fields_checked": True, "all_text_widget_values_checked": True,
            "snapshots_checked": sum(trace["compared_snapshots"] for trace in traces), "traces": traces}
    write_json(output / case_name / "host-comparison.json", host)
    return host


def emulator_module():
    path = ROOT / "scripts/verify_harmony_emulator.py"
    spec = importlib.util.spec_from_file_location("sealed_emulator_driver", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fill_empty(device, driver, directory, bundle, ident):
    """Clear through observed focus and existing SDK-backed keycodes only."""
    tree, path = device.dump(directory, "before-empty-" + ident)
    driver.guard_input_method_consent(tree, path)
    widget = driver.find_widget(tree, bundle, ident, "TextInput")
    if widget.get("enabled") not in (True, "true"):
        raise ValueError("TextInput is not enabled")
    point = driver.bounds_center(widget.get("bounds", ""), tree["attributes"].get("bounds", ""))
    device.run("shell", "uitest", "uiInput", "click", *point)
    time.sleep(0.6)
    tree, path = device.dump(directory, "focused-empty-" + ident)
    driver.guard_input_method_consent(tree, path)
    widget = driver.find_widget(tree, bundle, ident, "TextInput")
    if widget.get("focused") not in (True, "true"):
        raise ValueError("TextInput did not retain focus; no key input sent")
    if widget.get("text"):
        device.run("shell", "uitest", "uiInput", "keyEvent", 2072, 2017)
        device.run("shell", "uitest", "uiInput", "keyEvent", 2055)


def fill_utf8_file(device, driver, directory, bundle, ident, value):
    """Keep non-ANSI text out of Windows HDC argv and out of shell syntax."""
    if not isinstance(value, str) or any(c in value for c in "\x00\r\n"):
        raise ValueError("This input transport requires a single line without NUL")
    fill_empty(device, driver, directory, bundle, ident)
    if not value:
        return
    name = f"hongqian-{device.token}-{device.sequence + 1:04d}-input.txt"
    local = Path(directory) / name
    local.write_bytes(value.encode("utf-8"))
    remote = "/data/local/tmp/" + name
    device.run("file", "send", local, remote, expected="FileTransfer finish")
    # The command contains only our generated ASCII path. Quoted command
    # substitution passes file bytes as one argument; text is never shell code.
    device.run("shell", 'uitest uiInput text "$(cat ' + remote + ')"')


def exercise_case(device, driver, case_name, oracle_case, ir, build, output):
    directory = output / case_name / "emulator"
    directory.mkdir(parents=True, exist_ok=False)
    project = output / case_name / "harmony"
    bundle = read_json(project / "AppScope/app.json5")["app"]["bundleName"]
    ability = read_json(project / "entry/src/main/module.json5")["module"]["mainElement"]
    artifacts = build.get("artifacts", [])
    if len(artifacts) != 1 or artifacts[0].get("signed") is not False:
        raise ValueError("Expected one newly built unsigned HAP")
    artifact = artifacts[0]
    hap = directory / "input-unsigned.hap"
    if sha256(artifact["path"]) != artifact["sha256"]:
        raise ValueError("Build artifact hash mismatch")
    shutil.copy2(artifact["path"], hap)
    if sha256(hap) != artifact["sha256"]:
        raise ValueError("ASCII HAP copy hash mismatch")
    driver._validate_hap(hap, bundle)
    controls = widget_map(ir["ui"])
    result = {"status": "failed", "bundle_name": bundle, "ability": ability,
              "source_apk_sha256": ir["source"]["sha256"], "hap_path": str(hap),
              "hap_sha256": artifact["sha256"], "build_evidence": build["evidence_file"],
              "installation": "not_run", "signing": "not_run", "state_fields_checked": False,
              "scope": "HARMONY_EMULATOR_UI_ONLY", "traces": []}
    try:
        device.run("install", hap, expected="install bundle successfully.", timeout=60)
        result["installation"] = "passed_emulator_unsigned"
        for trace_index, trace in enumerate(oracle_case["traces"]):
            normalize_actions(trace)
            trace_dir = directory / f"trace-{trace_index}"
            trace_dir.mkdir()
            replay = {"trace_index": trace_index, "expected_snapshots": len(trace), "status": "failed", "steps": []}
            result["traces"].append(replay)
            try:
                device.run("shell", "aa", "force-stop", bundle, expected="force stop process successfully.")
                device.run("shell", "aa", "start", "-a", ability, "-b", bundle, expected="start ability successfully.")
                for step_index, step in enumerate(trace):
                    action = step["action"]
                    if action["type"] == "click":
                        if controls.get(action["target"], {}).get("type") != "button":
                            raise ValueError("Oracle click target is not an IR button")
                        device.click(trace_dir, bundle, action["target"])
                    elif action["type"] == "input":
                        if controls.get(action["target"], {}).get("type") != "input":
                            raise ValueError("Oracle input target is not an IR input")
                        if action["value"] == "":
                            fill_empty(device, driver, trace_dir, bundle, action["target"])
                        elif re.fullmatch(r"[A-Za-z0-9+-]+", action["value"]):
                            device.fill(trace_dir, bundle, action["target"], action["value"])
                        else:
                            fill_utf8_file(device, driver, trace_dir, bundle, action["target"], action["value"])
                    values = expected_widgets(oracle_case["layout"], step)
                    expected = {ident: (DEVICE_TYPES[controls[ident]["type"]], value) for ident, value in values.items()}
                    observation = device.wait_texts(trace_dir, bundle, expected, f"step-{step_index:03d}")
                    replay["steps"].append({"step": step_index, "action": action, **observation})
                    write_json(trace_dir / "trace-result.json", replay)
                else:
                    replay["status"] = "passed_emulator"
            except (OSError, ValueError, RuntimeError, KeyError) as exc:
                replay["error"] = str(exc)
                if isinstance(exc, driver.InputMethodConsentBlocked):
                    replay["status"] = "blocked_input_method_consent"
                    replay["blocker"] = {"layout": exc.layout}
                try:
                    replay["failure_screenshot"] = device.capture(trace_dir, "failure")
                except (OSError, ValueError, RuntimeError) as capture_error:
                    replay["failure_capture_error"] = str(capture_error)
            replay["snapshots_checked"] = len(replay["steps"])
            replay["snapshots_not_executed"] = len(trace) - len(replay["steps"])
            write_json(trace_dir / "trace-result.json", replay)
        statuses = {trace["status"] for trace in result["traces"]}
        result["status"] = "passed_emulator" if statuses == {"passed_emulator"} else "partial" if any(s.startswith("blocked_") for s in statuses) and "failed" not in statuses else "failed"
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        result["error"] = str(exc)
    result["snapshots_checked"] = sum(len(trace["steps"]) for trace in result["traces"])
    result["snapshots_expected"] = sum(len(trace) for trace in oracle_case["traces"])
    result["snapshots_not_executed"] = result["snapshots_expected"] - result["snapshots_checked"]
    write_json(directory / "result.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--oracle", required=True)
    parser.add_argument("--out", required=True, help="Fresh ASCII directory on D:")
    parser.add_argument("--build", action="store_true", help="Build unsigned HAPs without device actions")
    parser.add_argument("--emulator", action="store_true", help="Also build and replay on a local emulator")
    parser.add_argument("--target", default="127.0.0.1:10001")
    parser.add_argument("--ide")
    parser.add_argument("--sdk-version", default="6.0.0(20)")
    parser.add_argument("--conversion-timeout", type=int, default=180)
    parser.add_argument("--image-metadata", default="D:/HarmonyTools/Emulator/images/system-image/HarmonyOS-7.0.0/phone_all_x86/sdk-pkg.json")
    args = parser.parse_args(argv)
    output = Path(args.out).resolve()
    if not str(output).isascii() or (os.name == "nt" and output.drive.lower() != "d:"):
        parser.error("Use a fresh ASCII output directory on D:")
    output.mkdir(parents=True, exist_ok=False)
    summary = {"run_utc": utc_now(), "scope": "INDEPENDENT_AI_AUTHORED_SEALED_CHALLENGE",
               "external_real_application": False, "human_blind_test": False,
               "authoring_isolation": "Applies to authoring before initial freeze; validator reads APIs after unsealing",
               "conversion_input_boundary": "Each CLI child receives one APK; oracle is opened only after all children exit; no OS filesystem sandbox",
               "signing": "not_run", "physical_device_behavior": "not_run",
               "android_device_behavior": "not_run", "device_behavior_comparison": "not_run",
               "passed": False, "cases": {}, "emulator": {"status": "not_run"}}
    try:
        manifest_path = Path(args.manifest).resolve()
        manifest = read_json(manifest_path)
        summary["manifest"] = {"path": str(manifest_path), "sha256": sha256(manifest_path)}
        summary["validator_sha256"] = sha256(__file__)
        summary["converter_before"] = converter_fingerprint()
        summary["cases"] = convert_cases(manifest, manifest_path, output, args.sdk_version, args.conversion_timeout)
        summary["conversions_finished_utc"] = utc_now()
        summary["converter_after"] = converter_fingerprint()
        if summary["converter_before"] != summary["converter_after"]:
            raise ValueError("Converter implementation changed during conversion run")
        # Deliberately the first read/hash of oracle contents in this process.
        oracle_path = Path(args.oracle).resolve()
        oracle = read_json(oracle_path)
        summary["oracle_loaded_utc"] = utc_now()
        summary["oracle"] = {"path": str(oracle_path), "sha256": sha256(oracle_path)}
        sealed_oracle_hash = manifest.get("source_build_provenance", {}).get("oracle_sha256")
        if sealed_oracle_hash and summary["oracle"]["sha256"] != sealed_oracle_hash:
            raise ValueError("Oracle hash differs from sealed manifest")
        if set(oracle["cases"]) != set(summary["cases"]):
            raise ValueError("Oracle and sealed manifest case sets differ")
        for name, result in summary["cases"].items():
            result["host"] = compare_host(name, oracle["cases"][name], result, output)
        if args.build or args.emulator:
            from hongqian.toolchain import build_project
            for name, result in summary["cases"].items():
                if result["host"].get("passed"):
                    result["build"] = build_project(output / name / "harmony", ide=args.ide)
        if args.emulator:
            from hongqian.toolchain import detect_ide
            driver = emulator_module()
            directory = output / "emulator-driver"
            directory.mkdir()
            device = driver.Device(detect_ide(args.ide) / "sdk/default/openharmony/toolchains/hdc.exe", args.target, directory)
            summary["emulator"] = {"status": "running", "target": args.target, "hdc_version": device.run("-v").strip()}
            device.wait_ready()
            properties = {"guest_fullname": "const.ohos.fullname", "api_version": "const.ohos.apiversion",
                          "release_type": "const.ohos.releasetype", "model": "const.product.model",
                          "manufacturer": "const.product.manufacturer", "boot_completed": "bootevent.boot.completed"}
            summary["emulator"]["device"] = {name: device.run("shell", "param", "get", key).strip() for name, key in properties.items()}
            info = summary["emulator"]["device"]
            if info["model"].lower() != "emulator" or info["boot_completed"] != "true":
                raise ValueError("Target is not a booted local emulator")
            image = Path(args.image_metadata)
            summary["emulator"]["image_metadata"] = {"path": str(image), "sha256": sha256(image), "contents": read_json(image)} if image.is_file() else {"status": "not_found", "path": str(image)}
            for name, result in summary["cases"].items():
                if result.get("build", {}).get("harmony_build") == "passed_unsigned":
                    result["emulator"] = exercise_case(device, driver, name, oracle["cases"][name], read_json(output / name / "migration-ir.json"), result["build"], output)
            stages = [case["emulator"].get("status") for case in summary["cases"].values()]
            summary["emulator"]["status"] = "passed_emulator" if all(stage == "passed_emulator" for stage in stages) else "partial_or_failed"
        summary["host_snapshots_checked"] = sum(case["host"].get("snapshots_checked", 0) for case in summary["cases"].values())
        summary["emulator_snapshots_checked"] = sum(case["emulator"].get("snapshots_checked", 0) for case in summary["cases"].values())
        summary["emulator_snapshots_not_executed"] = sum(case["emulator"].get("snapshots_not_executed", 0) for case in summary["cases"].values())
        summary["passed"] = all(case["host"].get("passed") for case in summary["cases"].values())
        if args.build or args.emulator:
            summary["passed"] &= all(case.get("build", {}).get("harmony_build") == "passed_unsigned" for case in summary["cases"].values())
        if args.emulator:
            summary["passed"] &= summary["emulator"]["status"] == "passed_emulator"
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        summary["error"] = str(exc)
    summary["finished_utc"] = utc_now()
    write_json(output / "summary.json", summary)
    print(json.dumps({"output": str(output), "passed": summary["passed"],
                      "host_snapshots_checked": summary.get("host_snapshots_checked", 0),
                      "emulator_snapshots_checked": summary.get("emulator_snapshots_checked", 0),
                      "emulator_status": summary["emulator"]["status"],
                      **({"error": summary["error"]} if "error" in summary else {})}, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
