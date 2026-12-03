"""Command-line entry points with explicit verification stages."""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from . import __version__
from .frontend import analyze_apk, ROOT
from .codegen import generate_project
from .semantics import run_trace
from .toolchain import DEFAULT_IDES, build_project
from .emulator_evidence import record_emulator_result
from .hybrid import convert_hybrid
from .inspection import write_inspection_report


def write_json(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def doctor():
    jars = list((ROOT / "tools/jadx/lib").glob("jadx-*-all.jar"))
    ide_candidates = [Path(x) for x in [os.environ.get("DEVECO_STUDIO_HOME", "__not_set__"), *DEFAULT_IDES]]
    sdk_candidates = [Path(os.environ.get(x, "__not_set__")) for x in ["DEVECO_SDK_HOME", "HARMONYOS_SDK_HOME"]]
    sdk_candidates += [p / "sdk" for p in ide_candidates if p.is_dir()]
    return {"hongqian": __version__, "python": sys.version.split()[0], "project_root": str(ROOT),
            "java": shutil.which("java"), "javac": shutil.which("javac"), "node": shutil.which("node"),
            "jadx": str(jars[0]) if jars else None, "hdc_on_path": shutil.which("hdc"),
            "deveco_studio_detected": [str(p) for p in ide_candidates if p.is_dir()],
            "harmony_sdk_configured": [str(p) for p in sdk_candidates if p.is_dir()],
            "note": "Detection is not HarmonyOS compilation, signing, or device validation."}


def migrate(apk, output, convert=False, sdk_version="6.0.0(20)", jadx=None):
    dest = Path(output)
    if dest.exists() and any(dest.iterdir()): raise FileExistsError("Output directory is not empty; choose a new directory")
    dest.mkdir(parents=True, exist_ok=True)
    ir = analyze_apk(apk, jadx)
    write_json(dest / "migration-ir.json", ir)
    generated = False
    if convert and ir["status"] == "supported":
        generate_project(ir, dest / "harmony", sdk_version, source_apk=apk)
        generated = True
    report = {"input_apk": str(Path(apk).resolve()), "source_apk_sha256": ir["source"]["sha256"],
              "apk_analysis": ir["status"], "native_project_generated": generated,
              "harmony_build": "not_run", "signing": "not_run", "installation": "not_run",
              "android_device_behavior": "not_run", "harmony_device_behavior": "not_run",
              "harmony_emulator_behavior": "not_run",
              "device_behavior_comparison": "not_run", "diagnostics": ir["diagnostics"]}
    write_json(dest / "report.json", report)
    lines = ["# APK migration report", "", f"APK SHA-256: `{ir['source']['sha256']}`", "", "| Stage | Result |", "|---|---|"]
    for key, value in report.items():
        if key not in {"diagnostics", "input_apk", "source_apk_sha256"}: lines.append(f"| {key} | {value} |")
    lines += ["", "## Diagnostics", ""]
    for d in ir["diagnostics"]: lines.append(f"- **{d['severity']} / {d['code']}**: {d['message']}")
    lines += ["", "Supported means the input passed the current bounded grammar, not general Android compatibility.", "No cross-device functional-equivalence claim is made. See docs/support-matrix.md.", ""]
    (dest / "report.md").write_text("\n".join(lines), encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="HongQian APK-only bounded migration prototype")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Read-only environment report")
    inspect = sub.add_parser("inspect", help="ZIP-only or deep binary (AXML/DEX/ELF) APK dependency inventory")
    inspect.add_argument("apk")
    inspect.add_argument("--out", required=True, help="Empty directory for inspection.json and inspection.md")
    inspect.add_argument("--deep", action="store_true", help="Enable streaming GB-scale AXML, MultiDEX, and ELF .so binary analysis")
    inspect.add_argument("--fast-hash", action="store_true", help="Skip full-file SHA-256 hashing during --deep inspection of multi-GB APKs")
    record = sub.add_parser("record-emulator", help="Record passed HAP-bound emulator evidence, not physical-device verification")
    record.add_argument("result", help="Per-fixture result.json from verify_harmony_emulator.py")
    build = sub.add_parser("build", help="Compile a generated project into an unsigned HAP, not installation")
    build.add_argument("project", help="The generated harmony project directory")
    build.add_argument("--ide", help="DevEco Studio installation directory")
    build.add_argument("--work-root", default="D:/HarmonyTools/builds", help="ASCII path for fresh build staging")
    build.add_argument("--cache-root", default="D:/HarmonyTools/caches", help="ASCII cache path without spaces")
    for verb in ["analyze", "convert"]:
        p = sub.add_parser(verb)
        p.add_argument("apk")
        p.add_argument("--out", required=True)
        p.add_argument("--jadx", help="Path to the JADX all-in-one JAR")
        p.add_argument("--sdk-version", default="6.0.0(20)")
        if verb == "convert":
            p.add_argument("--mode", choices=["strict", "hybrid"], default="strict",
                           help="strict: bounded deterministic migration (default); hybrid: GB-scale layered ArkUI + NDK scaffold")
            p.add_argument("--fast-hash", action="store_true", help="Skip full-file SHA-256 in hybrid mode for multi-GB APKs")
    trace = sub.add_parser("trace", help="Host IR interpreter only, NOT a device test")
    trace.add_argument("ir")
    trace.add_argument("actions", help="JSON file containing an array of input/click actions")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor": result = doctor()
        elif args.command == "inspect":
            result = write_inspection_report(args.apk, args.out, deep=args.deep, compute_hash=not args.fast_hash)
        elif args.command == "record-emulator": result = record_emulator_result(args.result)
        elif args.command == "build":
            result = build_project(args.project, args.ide, args.work_root, args.cache_root)
        elif args.command == "trace":
            result = run_trace(json.loads(Path(args.ir).read_text(encoding="utf-8")), json.loads(Path(args.actions).read_text(encoding="utf-8")))
        elif args.command == "convert" and args.mode == "hybrid":
            result = convert_hybrid(args.apk, args.out, sdk_version=args.sdk_version, jadx=args.jadx, compute_hash=not args.fast_hash)
        else:
            result = migrate(args.apk, args.out, args.command == "convert", args.sdk_version, args.jadx)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get("apk_analysis") == "blocked" or (args.command == "inspect" and not args.deep and result.get("inspection_status") == "blocked") else 1 if result.get("harmony_build") == "failed" else 0
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__": raise SystemExit(main())
