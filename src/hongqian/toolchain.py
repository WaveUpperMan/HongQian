"""Build generated projects with an installed toolchain; never provision signing.

Hvigor rejects Chinese project paths, so every attempt uses a fresh ASCII staging
directory. Only a newly produced, structurally valid unsigned HAP counts as built.
"""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import uuid
import zipfile
import zlib


DEFAULT_IDES = ("D:/HarmonyTools/DevEco Studio", "D:/DevEco Studio",
                "C:/Program Files/Huawei/DevEco Studio")
_IGNORED_DIRS = {".git", ".hvigor", "oh_modules", "build", "build-evidence", "__pycache__"}
_PRIVATE_SUFFIXES = {".p12", ".p7b", ".pem", ".key", ".csr", ".cer", ".jks", ".keystore"}


def _json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _write(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def detect_ide(explicit=None):
    candidates = [explicit] if explicit else [os.environ.get("DEVECO_STUDIO_HOME"), *DEFAULT_IDES]
    for candidate in candidates:
        if candidate and (Path(candidate) / "tools/hvigor/bin/hvigorw.js").is_file():
            return Path(candidate).resolve()
    raise FileNotFoundError("DevEco Studio not found; pass --ide or set DEVECO_STUDIO_HOME")


def installation_info(ide):
    ide = Path(ide)
    result = {"ide": str(ide), "sdk": str(ide / "sdk")}
    for label, path in (("deveco", ide / "product-info.json"),
                        ("sdk_package", ide / "sdk/default/sdk-pkg.json"),
                        ("hvigor", ide / "tools/hvigor/hvigor/package.json"),
                        ("hvigor_ohos_plugin", ide / "tools/hvigor/hvigor-ohos-plugin/package.json")):
        if path.is_file():
            data = _json(path)
            result[label] = data.get("data", data) if label == "sdk_package" else {
                key: data[key] for key in ("name", "version", "buildNumber") if key in data}
    return result


def _child_environment(ide, cache_root):
    env = os.environ.copy()
    node_dir, java_dir = ide / "tools/node", ide / "jbr"
    env.update(JAVA_HOME=str(java_dir), NODE_HOME=str(node_dir),
               DEVECO_SDK_HOME=str(ide / "sdk"),
               HVIGOR_USER_HOME=str(cache_root / "hvigor"),
               npm_config_cache=str(cache_root / "npm"))
    env["PATH"] = os.pathsep.join((str(node_dir), str(java_dir / "bin"), env.get("PATH", "")))
    return env


def _run(command, cwd, env, log, timeout):
    """Retain original merged tool output even for failed and timed out commands."""
    with Path(log).open("wb") as stream:
        try:
            completed = subprocess.run([str(x) for x in command], cwd=cwd, env=env,
                                       stdout=stream, stderr=subprocess.STDOUT, timeout=timeout)
            return {"command": [str(x) for x in command], "returncode": completed.returncode,
                    "log": str(log)}
        except subprocess.TimeoutExpired:
            stream.write(b"\nHongQian: command timed out; build is not verified.\n")
            return {"command": [str(x) for x in command], "returncode": None,
                    "error": "timeout", "log": str(log)}
        except OSError as exc:
            stream.write(("\nHongQian: " + str(exc) + "\n").encode("utf-8"))
            return {"command": [str(x) for x in command], "returncode": None,
                    "error": str(exc), "log": str(log)}


def _snapshot(project, staging):
    hashes = {}
    for current, directories, files in os.walk(project):
        directories[:] = sorted(d for d in directories if d not in _IGNORED_DIRS)
        for directory in directories:
            if (Path(current) / directory).is_symlink():
                raise ValueError("Generated project must not contain symbolic links")
        for name in sorted(files):
            source = Path(current) / name
            if source.is_symlink():
                raise ValueError("Generated project must not contain symbolic links")
            if source.suffix.lower() in _PRIVATE_SUFFIXES or name == "local.properties":
                continue
            relative = source.relative_to(project)
            target = staging / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            hashes[relative.as_posix()] = hashlib.sha256(target.read_bytes()).hexdigest()
    digest = hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"sha256": digest, "files": hashes}


def _validate_hap(path, expected_bundle):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if archive.testzip() is not None or not {"module.json", "ets/modules.abc"} <= names:
            raise ValueError("HAP is missing the compiled module or Ark bytecode")
        with archive.open("ets/modules.abc") as bytecode:
            if bytecode.read(8) != b"PANDA\x00\x00\x00":
                raise ValueError("HAP contains invalid Ark bytecode magic")
        module = json.loads(archive.read("module.json").decode("utf-8"))
        if not isinstance(module, dict) or not isinstance(module.get("app"), dict):
            raise ValueError("HAP module.json must contain an app object")
        bundle = module["app"].get("bundleName")
        if bundle != expected_bundle:
            raise ValueError("HAP bundle identity does not match the generated AppScope")
        native_libs = []
        for entry_name in sorted(names):
            if entry_name.startswith("libs/") and entry_name.endswith(".so"):
                blob = archive.read(entry_name)
                if len(blob) < 52 or blob[:4] != b"\x7fELF":
                    raise ValueError(f"HAP native library {entry_name} has invalid ELF magic")
                parts = entry_name.split("/")
                native_libs.append({
                    "path": entry_name,
                    "abi": parts[1] if len(parts) >= 3 else "unknown",
                    "bytes": len(blob),
                    "sha256": hashlib.sha256(blob).hexdigest(),
                })
        return {
            "entries": len(names),
            "bundle_name": bundle,
            "compiled_bytecode_bytes": archive.getinfo("ets/modules.abc").file_size,
            "compiled_native_libs": native_libs,
        }


def _update_status(project, result):
    status_path = project / "MIGRATION_STATUS.json"
    status = _json(status_path)
    stage = result["harmony_build"]
    updates = {"harmony_build": stage, "signing": "not_run", "installation": "not_run",
               "harmony_emulator_behavior": "not_run",
               "harmony_device_behavior": "not_run", "device_behavior_comparison": "not_run",
               "build_evidence": result["evidence_file"]}
    status.update(updates)
    status.pop("emulator_evidence", None)
    _write(status_path, status)
    parent_report = project.parent / "report.json"
    if parent_report.is_file():
        report = _json(parent_report)
        if report.get("source_apk_sha256") == status.get("source_apk_sha256"):
            report.update(updates)
            report.pop("emulator_evidence", None)
            _write(parent_report, report)
            markdown = project.parent / "report.md"
            if markdown.is_file():
                lines = markdown.read_text(encoding="utf-8").splitlines()
                lines = [line for line in lines if not line.startswith("Emulator evidence: ")]
                for index, line in enumerate(lines):
                    for key, value in updates.items():
                        if line.startswith("| " + key + " |"):
                            lines[index] = f"| {key} | {value} |"
                lines += ["", f"Build evidence: `{result['evidence_file']}`", ""]
                markdown.write_text("\n".join(lines), encoding="utf-8")


def build_project(project_dir, ide=None, work_root="D:/HarmonyTools/builds",
                  cache_root="D:/HarmonyTools/caches", timeout=900):
    project = Path(project_dir).resolve()
    if not (project / "MIGRATION_STATUS.json").is_file():
        raise ValueError("Expected a HongQian generated project with MIGRATION_STATUS.json")
    profile = _json(project / "build-profile.json5")
    if profile.get("app", {}).get("signingConfigs"):
        raise ValueError("Unsigned build refuses signingConfigs; use DevEco Studio for account signing")
    ide = detect_ide(ide)
    work_root, cache_root = Path(work_root).resolve(), Path(cache_root).resolve()
    if not str(work_root).isascii() or not str(cache_root).isascii() or " " in str(cache_root):
        raise ValueError("Use ASCII work/cache paths; cache path must contain no spaces")
    if work_root.is_relative_to(project) or cache_root.is_relative_to(project):
        raise ValueError("Build staging and caches must be outside the generated project")
    attempt = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    staging = work_root / attempt
    staging.mkdir(parents=True, exist_ok=False)
    evidence = project / "build-evidence" / attempt
    evidence.mkdir(parents=True, exist_ok=False)
    result = {"attempt_utc": attempt, "project": str(project), "staging_project": str(staging),
              "evidence_file": str(evidence / "build-result.json"),
              "toolchain": installation_info(ide), "harmony_build": "failed", "signing": "not_run",
              "installation": "not_run", "harmony_device_behavior": "not_run",
              "harmony_emulator_behavior": "not_run",
              "device_behavior_comparison": "not_run", "artifacts": [],
              "note": "Unsigned compilation only; no installation or device behavior is established."}
    try:
        app_scope = _json(project / "AppScope/app.json5")
        if not isinstance(app_scope, dict) or not isinstance(app_scope.get("app"), dict):
            raise ValueError("Generated AppScope must contain an app object")
        expected_bundle = app_scope["app"].get("bundleName")
        if not isinstance(expected_bundle, str) or not expected_bundle:
            raise ValueError("Generated AppScope is missing its bundle identity")
        result["source_snapshot"] = _snapshot(project, staging)
        _write(evidence / "source-snapshot.json", result["source_snapshot"])
        env = _child_environment(ide, cache_root)
        for directory in (cache_root / "hvigor", cache_root / "ohpm"):
            directory.mkdir(parents=True, exist_ok=True)
        node = ide / "tools/node/node.exe"
        result["versions"] = {}
        for name, command in (("node", [node, "--version"]),
                              ("java", [ide / "jbr/bin/java.exe", "--version"]),
                              ("ohpm", [node, ide / "tools/ohpm/bin/pm-cli.js", "--version"])):
            log = evidence / (name + "-version.log")
            result["versions"][name] = _run(command, staging, env, log, 30)
            result["versions"][name]["output"] = log.read_text(encoding="utf-8", errors="replace").strip()
        install = _run([node, ide / "tools/ohpm/bin/pm-cli.js", "install", "--all", "--cache", cache_root / "ohpm"],
                       staging, env, evidence / "ohpm-install.log", timeout)
        result["dependency_install"] = install
        if install["returncode"] != 0:
            raise ValueError("Dependency installation failed; see ohpm-install.log")
        build = _run([node, ide / "tools/hvigor/bin/hvigorw.js", "assembleHap", "--mode", "module",
                      "-p", "module=entry@default", "-p", "product=default", "-p", "buildMode=debug",
                      "--no-daemon", "--stacktrace"], staging, env, evidence / "hvigor-build.log", timeout)
        result["build_command"] = build
        if build["returncode"] != 0:
            raise ValueError("HarmonyOS compilation failed; see hvigor-build.log")
        # The staging directory was created empty, so no prior HAP can satisfy this check.
        haps = sorted((staging / "entry/build/default/outputs/default").glob("*-unsigned.hap"))
        if not haps:
            raise ValueError("Build returned zero but produced no fresh unsigned HAP")
        for hap in haps:
            details = _validate_hap(hap, expected_bundle)
            target = evidence / hap.name
            shutil.copy2(hap, target)
            result["artifacts"].append({"path": str(target), "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                                        "bytes": target.stat().st_size, "signed": False, **details})
        result["harmony_build"] = "passed_unsigned"
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, zlib.error) as exc:
        result["error"] = str(exc)
    _write(evidence / "build-result.json", result)
    _update_status(project, result)
    return result
