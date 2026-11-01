"""Exercise four self-built fixtures on a running local HarmonyOS emulator.

This is a fixture test harness, never a converter input. It records immutable
HAP-bound evidence; it does not sign packages or update migration reports.
"""
from datetime import datetime, timezone
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hongqian.toolchain import detect_ide, _validate_hap

FIXTURES = ("counter", "echo", "sum", "counter_variant")
ERROR_OUTPUT = re.compile(
    r"(?im)(?:^\s*(?:\[Fail\]|error:|Error Code:)|msg:error:|\bfailed to\b|"
    r"\bnot connected\b|\bMissing parameter\b|\bUnknown command\b|"
    r"\b(?:DumpLayout|ScreenCap|Scenario simulation)\s+failed\b)"
)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def check_command(returncode, output, expected=None):
    """HDC may return zero even when its device command reports failure."""
    if returncode != 0 or ERROR_OUTPUT.search(output):
        raise RuntimeError(f"Device command failed (exit {returncode}): {output.strip()}")
    if expected is not None and expected not in output:
        raise RuntimeError(f"Device command did not confirm {expected!r}: {output.strip()}")


def bounds_center(bounds, screen_bounds):
    pattern = r"\[([0-9]+),([0-9]+)\]\[([0-9]+),([0-9]+)\]"
    match, screen = re.fullmatch(pattern, bounds), re.fullmatch(pattern, screen_bounds)
    if not match or not screen:
        raise ValueError("Invalid UI bounds")
    left, top, right, bottom = map(int, match.groups())
    sleft, stop, sright, sbottom = map(int, screen.groups())
    if not (sleft <= left < right <= sright and stop <= top < bottom <= sbottom):
        raise ValueError("Widget is empty or outside the screen")
    return (left + right) // 2, (top + bottom) // 2


class InputMethodConsentBlocked(RuntimeError):
    def __init__(self, layout):
        self.layout = str(layout)
        super().__init__("External input-method privacy consent is pending; the harness does not accept it")


def guard_input_method_consent(tree, layout):
    """Stop before typing/clicking through the observed first-use IME dialog."""
    def visit(node, owner=None, visible=True):
        attributes = node.get("attributes", {})
        owner = attributes.get("bundleName") or owner
        visible = visible and attributes.get("visible") not in (False, "false")
        if (owner == "com.huawei.hmos.inputmethod" and visible
                and attributes.get("visible") in (True, "true")
                and attributes.get("id") == "Paf.Permission.button_confirm"):
            raise InputMethodConsentBlocked(layout)
        for child in node.get("children", []):
            visit(child, owner, visible)
    visit(tree)


def find_widget(tree, bundle, ident, expected_type):
    """Use only a unique visible node belonging to the expected app window."""
    matches = []

    def visit(node, owner=None, visible=True):
        if not isinstance(node, dict) or not isinstance(node.get("attributes", {}), dict):
            raise ValueError("Malformed UI tree")
        attributes = node.get("attributes", {})
        owner = attributes.get("bundleName") or owner
        visible = visible and attributes.get("visible") not in (False, "false")
        if (owner == bundle and visible and attributes.get("visible") in (True, "true")
                and attributes.get("id") == ident and attributes.get("type") == expected_type):
            matches.append(attributes)
        children = node.get("children", [])
        if not isinstance(children, list):
            raise ValueError("Malformed UI children")
        for child in children:
            visit(child, owner, visible)

    visit(tree)
    if len(matches) != 1:
        raise ValueError(f"Expected one visible {expected_type} {ident!r} in {bundle}, found {len(matches)}")
    return matches[0]


def validate_png(path):
    data = Path(path).read_bytes()
    if len(data) < 32 or data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ValueError("Screen capture is not a PNG")
    width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if width <= 0 or height <= 0:
        raise ValueError("Screen capture has no pixels")
    return {"width": width, "height": height, "sha256": hashlib.sha256(data).hexdigest()}


class Device:
    def __init__(self, hdc, target, evidence):
        if not re.fullmatch(r"(?:127\.0\.0\.1|localhost):[0-9]{1,5}", target):
            raise ValueError("This emulator-only harness requires an explicit loopback TCP target")
        port = int(target.rsplit(":", 1)[1])
        if not 1 <= port <= 65535:
            raise ValueError("Invalid local target port")
        self.hdc, self.target, self.evidence = str(hdc), target, Path(evidence)
        self.sequence = 0
        self.token = uuid.uuid4().hex[:12]

    def run(self, *args, expected=None, timeout=30):
        self.sequence += 1
        command = [self.hdc, "-t", self.target, *map(str, args)]
        path = self.evidence / f"command-{self.sequence:04d}.log"
        record = {"command": command, "log": str(path)}
        try:
            completed = subprocess.run(command, capture_output=True, text=True,
                                       encoding="utf-8", errors="replace", timeout=timeout)
            output = completed.stdout + completed.stderr
            record.update(returncode=completed.returncode, output=output)
        except subprocess.TimeoutExpired as exc:
            def decoded(value):
                return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
            output = decoded(exc.stdout) + decoded(exc.stderr)
            record.update(returncode=None, output=output, error="timeout")
        except OSError as exc:
            output = str(exc)
            record.update(returncode=None, output=output, error=str(exc))
        path.write_text(json.dumps(command, ensure_ascii=False) + "\n" + output, encoding="utf-8")
        with (self.evidence / "commands.jsonl").open("a", encoding="utf-8") as ledger:
            ledger.write(json.dumps(record, ensure_ascii=False) + "\n")
        check_command(record["returncode"], output, expected)
        return output

    def dump(self, directory, label):
        # Every dump uses a unique device name and local filename, so stale
        # output cannot satisfy a new observation.
        name = f"{self.token}-{self.sequence + 1:04d}-{label}"
        remote = f"/data/local/tmp/hongqian-{name}.json"
        local = Path(directory) / f"{name}.json"
        self.run("shell", "uitest", "dumpLayout", "-p", remote, expected="DumpLayout saved to:")
        self.run("file", "recv", remote, local, expected="FileTransfer finish")
        tree = read_json(local)
        if not isinstance(tree, dict) or "attributes" not in tree:
            raise ValueError("Device returned no UI tree")
        return tree, local

    def wait_ready(self, timeout=180):
        deadline = time.monotonic() + timeout
        while True:
            value = self.run("shell", "param", "get", "bootevent.boot.completed").strip()
            if value == "true":
                return value
            if time.monotonic() >= deadline:
                raise ValueError("Emulator did not confirm bootevent.boot.completed=true")
            time.sleep(0.5)

    def capture(self, directory, label):
        name = f"{self.token}-{self.sequence + 1:04d}-{label}"
        remote = f"/data/local/tmp/hongqian-{name}.png"
        local = Path(directory) / f"{name}.png"
        self.run("shell", "uitest", "screenCap", "-p", remote, expected="ScreenCap saved to")
        self.run("file", "recv", remote, local, expected="FileTransfer finish")
        return {"path": str(local), **validate_png(local)}

    def wait_texts(self, directory, bundle, expected, label, timeout=10):
        deadline, last_error = time.monotonic() + timeout, None
        while True:
            tree, path = self.dump(directory, label)
            guard_input_method_consent(tree, path)
            try:
                observed = {ident: find_widget(tree, bundle, ident, typ).get("text", "")
                            for ident, (typ, _) in expected.items()}
                wanted = {ident: value for ident, (_, value) in expected.items()}
                if observed != wanted:
                    raise ValueError(f"UI mismatch: expected {wanted!r}, observed {observed!r}")
                return {"label": label, "expected": wanted, "observed": observed,
                        "layout": str(path), "screenshot": self.capture(directory, label)}
            except ValueError as exc:
                last_error = exc
            if time.monotonic() >= deadline:
                raise ValueError(f"Timed out waiting for {label}: {last_error}")
            time.sleep(0.25)

    def click(self, directory, bundle, ident):
        tree, layout = self.dump(directory, "before-click-" + ident)
        guard_input_method_consent(tree, layout)
        widget = find_widget(tree, bundle, ident, "Button")
        if widget.get("enabled") not in (True, "true") or widget.get("clickable") not in (True, "true"):
            raise ValueError("Button is not enabled and clickable")
        point = bounds_center(widget.get("bounds", ""), tree["attributes"].get("bounds", ""))
        self.run("shell", "uitest", "uiInput", "click", *point)

    def fill(self, directory, bundle, ident, value):
        if not value.isascii() or not re.fullmatch(r"[A-Za-z0-9+-]+", value):
            raise ValueError("Smoke-test input is restricted to simple ASCII text")
        tree, layout = self.dump(directory, "before-input-" + ident)
        guard_input_method_consent(tree, layout)
        widget = find_widget(tree, bundle, ident, "TextInput")
        if widget.get("enabled") not in (True, "true"):
            raise ValueError("TextInput is not enabled")
        point = bounds_center(widget.get("bounds", ""), tree["attributes"].get("bounds", ""))
        # Keep focus and text injection separate: first-use IME consent may
        # appear after focusing, and must never receive automatic key input.
        self.run("shell", "uitest", "uiInput", "click", *point)
        time.sleep(0.6)
        tree, layout = self.dump(directory, "focused-input-" + ident)
        guard_input_method_consent(tree, layout)
        widget = find_widget(tree, bundle, ident, "TextInput")
        if widget.get("focused") not in (True, "true"):
            raise ValueError("Target TextInput did not retain focus; no text was injected")
        if widget.get("text"):
            # KeyCode values are from the installed SDK's keyCode.d.ts.
            self.run("shell", "uitest", "uiInput", "keyEvent", 2072, 2017)
            self.run("shell", "uitest", "uiInput", "keyEvent", 2055)
        self.run("shell", "uitest", "uiInput", "text", value)


def fixture_artifact(validation, name):
    if name not in FIXTURES:
        raise ValueError("Unknown self-built fixture")
    project = Path(validation) / name / "harmony"
    status = read_json(project / "MIGRATION_STATUS.json")
    build_path = Path(status["build_evidence"])
    build = read_json(build_path)
    if status.get("harmony_build") != "passed_unsigned" or build.get("harmony_build") != "passed_unsigned":
        raise ValueError("Fixture has no successful unsigned build evidence")
    if Path(build["project"]).resolve() != project.resolve():
        raise ValueError("Build evidence belongs to a different project")
    scope = project / "AppScope/app.json5"
    if build.get("source_snapshot", {}).get("files", {}).get("AppScope/app.json5") != hashlib.sha256(scope.read_bytes()).hexdigest():
        raise ValueError("AppScope changed after the recorded build")
    bundle = read_json(scope)["app"]["bundleName"]
    ir_hash = read_json(project / "migration-ir.json")["source"]["sha256"]
    if status.get("source_apk_sha256") != ir_hash:
        raise ValueError("APK hash does not match the generated IR")
    artifacts = build.get("artifacts", [])
    if len(artifacts) != 1 or artifacts[0].get("signed") is not False:
        raise ValueError("Expected exactly one recorded unsigned HAP")
    artifact = artifacts[0]
    hap = Path(artifact["path"])
    if hashlib.sha256(hap.read_bytes()).hexdigest() != artifact.get("sha256"):
        raise ValueError("HAP changed after the recorded build")
    _validate_hap(hap, bundle)
    return {"fixture": name, "project": str(project.resolve()), "bundle_name": bundle,
            "source_apk_sha256": ir_hash, "build_evidence": str(build_path),
            "hap_path": str(hap), "hap_sha256": artifact["sha256"]}


def exercise(device, metadata, directory):
    name, bundle = metadata["fixture"], metadata["bundle_name"]
    result = {**metadata, "installation": "not_run", "emulator_behavior": "not_run",
              "signing": "not_run", "physical_device_behavior": "not_run",
              "android_device_behavior": "not_run", "device_behavior_comparison": "not_run", "steps": []}
    try:
        hap = Path(directory) / "input-unsigned.hap"
        shutil.copy2(metadata["hap_path"], hap)
        if hashlib.sha256(hap.read_bytes()).hexdigest() != metadata["hap_sha256"]:
            raise ValueError("Copied HAP hash mismatch")
        device.run("install", hap, expected="install bundle successfully.", timeout=60)
        result["installation"] = "passed_emulator_unsigned"
        device.run("shell", "aa", "force-stop", bundle, expected="force stop process successfully.")
        device.run("shell", "aa", "start", "-a", "EntryAbility", "-b", bundle, expected="start ability successfully.")
        result["emulator_behavior"] = "failed"

        def observe(label, text, inputs=None):
            expected = {"result": ("Text", text)}
            expected.update({ident: ("TextInput", value) for ident, value in (inputs or {}).items()})
            result["steps"].append(device.wait_texts(directory, bundle, expected, label))

        if name in ("counter", "counter_variant"):
            values = ("7", "10", "13", "7") if name == "counter" else ("12", "10", "8", "12")
            observe("initial", values[0])
            for index, (ident, text) in enumerate(zip(("increment", "increment", "reset"), values[1:]), 1):
                device.click(directory, bundle, ident)
                observe(f"click-{index}-{ident}", text)
        elif name == "echo":
            observe("initial", "Ready", {"input": ""})
            device.fill(directory, bundle, "input", "Harmony")
            observe("input-before-click", "Ready", {"input": "Harmony"})
            device.click(directory, bundle, "echo")
            observe("echo-Harmony", "Hello, Harmony", {"input": "Harmony"})
            device.fill(directory, bundle, "input", "Again")
            observe("changed-input-preserves-result", "Hello, Harmony", {"input": "Again"})
            device.click(directory, bundle, "echo")
            observe("echo-Again", "Hello, Again", {"input": "Again"})
        else:
            observe("initial", "0", {"left": "0", "right": "0"})
            device.fill(directory, bundle, "left", "2147483647")
            observe("left-input", "0", {"left": "2147483647", "right": "0"})
            device.fill(directory, bundle, "right", "1")
            observe("right-input", "0", {"left": "2147483647", "right": "1"})
            device.click(directory, bundle, "add")
            observe("int32-overflow", "-2147483648", {"left": "2147483647", "right": "1"})
        result["emulator_behavior"] = "passed_emulator"
        result["passed"] = True
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        result.update(passed=False, error=str(exc))
        if isinstance(exc, InputMethodConsentBlocked):
            result["emulator_behavior"] = "blocked_input_method_consent"
            result["blocker"] = {"type": "external_input_method_privacy_consent", "layout": exc.layout}
        if result["installation"] == "not_run":
            result["installation"] = "failed"
        try:
            result["failure_screenshot"] = device.capture(directory, "failure")
        except (OSError, ValueError, RuntimeError) as capture_error:
            result["failure_capture_error"] = str(capture_error)
    write_json(Path(directory) / "result.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation", help="A completed validation directory; default output/latest-validation.txt")
    parser.add_argument("--target", default="127.0.0.1:10001")
    parser.add_argument("--out", required=True, help="A new ASCII evidence directory on D:")
    parser.add_argument("--ide", help="DevEco Studio installation directory")
    parser.add_argument("--fixtures", nargs="+", choices=FIXTURES, default=list(FIXTURES))
    args = parser.parse_args(argv)
    output = Path(args.out).resolve()
    if not str(output).isascii():
        parser.error("Use an ASCII evidence directory")
    output.mkdir(parents=True, exist_ok=False)
    summary = {"run_utc": datetime.now(timezone.utc).isoformat(), "scope": "HARMONY_EMULATOR_ONLY",
               "target": args.target, "signing": "not_run", "physical_device_behavior": "not_run",
               "android_device_behavior": "not_run", "device_behavior_comparison": "not_run",
               "fixture_families": len(set(args.fixtures) - {"counter_variant"}),
               "fixture_variants": int("counter_variant" in args.fixtures), "fixtures": {}, "passed": False}
    try:
        validation = Path(args.validation) if args.validation else Path((ROOT / "output/latest-validation.txt").read_text(encoding="utf-8").strip())
        summary["validation"] = str(validation.resolve())
        ide = detect_ide(args.ide)
        hdc = ide / "sdk/default/openharmony/toolchains/hdc.exe"
        device = Device(hdc, args.target, output)
        summary["hdc_version"] = device.run("-v").strip()
        device.wait_ready()
        properties = {"guest_fullname": "const.ohos.fullname", "api_version": "const.ohos.apiversion",
                      "release_type": "const.ohos.releasetype", "model": "const.product.model",
                      "manufacturer": "const.product.manufacturer", "boot_completed": "bootevent.boot.completed"}
        summary["device"] = {name: device.run("shell", "param", "get", key).strip() for name, key in properties.items()}
        if summary["device"]["model"].lower() != "emulator" or summary["device"]["boot_completed"] != "true":
            raise ValueError("Target is not a fully booted local emulator")
        image_metadata = Path("D:/HarmonyTools/Emulator/images/system-image/HarmonyOS-7.0.0/phone_all_x86/sdk-pkg.json")
        if image_metadata.is_file():
            summary["installed_image_package"] = read_json(image_metadata).get("data")
        for name in args.fixtures:
            directory = output / name
            directory.mkdir()
            try:
                metadata = fixture_artifact(validation, name)
                summary["fixtures"][name] = exercise(device, metadata, directory)
            except (OSError, ValueError, KeyError) as exc:
                failure = {"fixture": name, "passed": False, "error": str(exc), "installation": "not_run", "emulator_behavior": "not_run"}
                write_json(directory / "result.json", failure)
                summary["fixtures"][name] = failure
        summary["passed"] = bool(summary["fixtures"]) and all(r["passed"] for r in summary["fixtures"].values())
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        summary["error"] = str(exc)
    write_json(output / "summary.json", summary)
    print(json.dumps({"evidence": str(output), "passed": summary["passed"],
                      "fixtures": {name: result.get("emulator_behavior") for name, result in summary["fixtures"].items()},
                      **({"error": summary["error"]} if "error" in summary else {})}, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
