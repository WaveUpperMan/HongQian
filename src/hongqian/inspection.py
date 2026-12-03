"""Bounded ZIP-only and deep binary APK preflight inventory.

Default `inspect_apk(apk_path)` preserves strict bounded preflight rules
(100 MiB / 200 MiB expanded / 20,000 entries). Passing `deep=True` enables
streaming GB-scale inventory plus pure-Python AXML Manifest, MultiDEX class/API
surface, and ELF32/ELF64 native library (.so) analysis without unpacking bulk
game/media assets.
"""
from __future__ import annotations

from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import posixpath
import re
import zipfile
import zlib

from .axml import parse_manifest_bytes
from .dex_analysis import analyze_dex_bytes, derive_app_prefixes, merge_dex_analyses
from .elf_analysis import analyze_elf_bytes, summarize_elf_reports

MAX_APK_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 20000
MAX_DEEP_MANIFEST_BYTES = 8 * 1024 * 1024
MAX_DEEP_DEX_BYTES = 64 * 1024 * 1024
MAX_DEEP_ELF_BYTES = 128 * 1024 * 1024
APK_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}


def inspect_apk(apk_path, *, deep: bool = False, compute_hash: bool = True):
    """Inventory archive evidence; when `deep=True`, also decode AXML/DEX/ELF safely."""
    apk = Path(apk_path).resolve()
    if not apk.is_file():
        raise ValueError("Input must be an existing APK file")
    size = apk.stat().st_size
    report = {
        "schema_version": "0.2" if deep else "0.1",
        "inspection_kind": "deep_binary_preflight" if deep else "archive_only_preflight",
        "source": {"input_apk": str(apk), "bytes": size, "sha256": None},
        "inspection_status": "requires_semantic_analysis",
        "inventory": {
            "zip_entries": None,
            "expanded_bytes": None,
            "manifest_present": False,
            "dex_files": [],
            "main_dex_header": None,
            "native_libraries": [],
            "native_abis": {},
            "embedded_code_candidates": [],
        },
        "diagnostics": [],
        "verification": {
            "manifest_decoding": "not_run",
            "apk_signature": "not_verified",
            "full_archive_content_integrity": "not_verified",
            "semantic_analysis": "not_run",
            "harmony_build": "not_run",
            "signing": "not_run",
            "installation": "not_run",
            "device_behavior_comparison": "not_run",
        },
        "note": (
            "Deep binary inspection parses AXML/DEX/ELF metadata without running Android or HarmonyOS binaries; "
            "it is not APK signature verification or functional equivalence."
            if deep
            else "Archive inventory is not APK validity, signature verification or HarmonyOS compatibility."
        ),
    }

    def diagnostic(code, message, action, paths=None, severity="error"):
        item = {"severity": severity, "code": code, "message": message, "action": action}
        if paths:
            item["paths"] = paths
        report["diagnostics"].append(item)

    if not deep and size > MAX_APK_BYTES:
        diagnostic(
            "APK_SIZE_LIMIT",
            "APK exceeds the 100 MiB inspection limit.",
            "Use a bounded input or re-run with --deep for streaming multi-GB binary analysis.",
        )
        report["source"]["sha256_status"] = "not_computed_size_limit"
    else:
        if compute_hash:
            with apk.open("rb") as stream:
                report["source"]["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        else:
            report["source"]["sha256_status"] = "skipped_by_flag"
        try:
            with zipfile.ZipFile(apk) as archive:
                members = archive.infolist()
                inventory = report["inventory"]
                inventory["zip_entries"] = len(members)
                inventory["expanded_bytes"] = sum(member.file_size for member in members)
                limited = (not deep) and (
                    len(members) > MAX_ENTRIES or inventory["expanded_bytes"] > MAX_EXPANDED_BYTES
                )
                if limited:
                    diagnostic(
                        "APK_EXPANSION_LIMIT",
                        "Archive exceeds 20,000 entries or 200 MiB expanded data.",
                        "Reduce or re-run with --deep for streaming metadata inspection.",
                    )
                names: dict[str, list[str]] = {}
                unsafe, encrypted, compression = [], [], []
                dex_members: list[zipfile.ZipInfo] = []
                elf_members: list[zipfile.ZipInfo] = []
                manifest_member: zipfile.ZipInfo | None = None
                top_dir_counts: Counter[str] = Counter()
                top_dir_bytes: Counter[str] = Counter()
                drawable_files: list[dict] = []
                layout_files: list[str] = []

                for member in members:
                    raw = member.orig_filename
                    slash = raw.replace("\\", "/")
                    normalized = posixpath.normpath(slash).rstrip("/")
                    if (
                        "\\" in raw
                        or "\x00" in raw
                        or slash.startswith("/")
                        or ":" in slash
                        or any(part in {".", ".."} for part in slash.split("/"))
                        or normalized in {"", "."}
                    ):
                        unsafe.append(raw)
                    names.setdefault(normalized, []).append(raw)
                    if member.flag_bits & 0x41:
                        encrypted.append(raw)
                    if member.compress_type not in APK_COMPRESSION:
                        compression.append({"path": raw, "method": member.compress_type})
                    if member.is_dir():
                        continue
                    top_dir = slash.split("/", 1)[0] if "/" in slash else "<root>"
                    top_dir_counts[top_dir] += 1
                    top_dir_bytes[top_dir] += member.file_size
                    if slash == "AndroidManifest.xml":
                        inventory["manifest_present"] = True
                        manifest_member = member
                    if slash.endswith(".dex"):
                        role = (
                            "main"
                            if slash == "classes.dex"
                            else "secondary"
                            if re.fullmatch(r"classes[0-9]+\.dex", slash)
                            else "embedded"
                        )
                        inventory["dex_files"].append({"path": raw, "bytes": member.file_size, "role": role})
                        if role in {"main", "secondary"}:
                            dex_members.append(member)
                    if slash.startswith("lib/") and slash.endswith(".so"):
                        parts = slash.split("/")
                        abi = parts[1] if len(parts) >= 3 else "unknown"
                        inventory["native_libraries"].append({"path": raw, "abi": abi, "bytes": member.file_size})
                        abi_info = inventory["native_abis"].setdefault(abi, {"files": 0, "bytes": 0})
                        abi_info["files"] += 1
                        abi_info["bytes"] += member.file_size
                        elf_members.append(member)
                    if slash.startswith("assets/") and slash.lower().endswith((".dex", ".apk", ".jar", ".so")):
                        inventory["embedded_code_candidates"].append({"path": raw, "bytes": member.file_size})
                    if deep:
                        if slash.startswith("res/") and slash.lower().endswith((".png", ".webp", ".jpg", ".jpeg")):
                            if len(drawable_files) < 200:
                                drawable_files.append({"path": raw, "bytes": member.file_size})
                        if slash.startswith("res/layout") and slash.endswith(".xml"):
                            layout_files.append(raw)

                if unsafe:
                    diagnostic(
                        "UNSAFE_APK_PATH",
                        "Archive contains non-canonical or unsafe extraction paths.",
                        "Reject traversal, absolute/drive paths and backslash ambiguities before decoding.",
                        unsafe,
                    )
                duplicates = [
                    {"normalized_path": name, "entries": raw_names}
                    for name, raw_names in names.items()
                    if len(raw_names) > 1
                ]
                if duplicates:
                    diagnostic(
                        "DUPLICATE_ZIP_PATH",
                        "Multiple archive entries resolve to the same normalized path.",
                        "Reject ambiguous contents; do not let extraction order choose application code.",
                        duplicates,
                    )
                if encrypted:
                    diagnostic(
                        "ENCRYPTED_ZIP_ENTRY",
                        "Encrypted archive entries cannot be inspected safely by this pipeline.",
                        "Obtain an ordinary, inspectable APK from its developer.",
                        encrypted,
                    )
                if compression:
                    diagnostic(
                        "UNSUPPORTED_ZIP_COMPRESSION",
                        "Entries use compression other than stored/deflate.",
                        "Use an ordinary APK ZIP encoding; no unsupported entry was decompressed.",
                        compression,
                    )
                if not inventory["manifest_present"]:
                    diagnostic(
                        "MISSING_MANIFEST",
                        "The archive has no root AndroidManifest.xml file.",
                        "Supply the complete APK; package structure has not passed the input boundary.",
                    )
                main = [m for m in dex_members if m.filename == "classes.dex"]
                if not main:
                    diagnostic(
                        "MISSING_MAIN_DEX",
                        "The archive has no root classes.dex file.",
                        "Resource-only/split packages are outside the current single-APK input boundary.",
                    )
                secondaries = [m.filename for m in dex_members if m.filename != "classes.dex"]
                if secondaries:
                    diagnostic(
                        "MULTIDEX",
                        "Secondary root DEX files require dependency and whole-program analysis.",
                        "Use --mode hybrid for layered MultiDEX scaffolding or filter framework DEX packages.",
                        secondaries,
                    )
                if inventory["native_libraries"]:
                    diagnostic(
                        "JNI_NATIVE_LIBS",
                        "The APK contains Android native libraries; automatic native migration is unsupported.",
                        "Review ELF DT_NEEDED / JNI exports and rebuild C/C++ sources with HarmonyOS NDK.",
                        [item["path"] for item in inventory["native_libraries"]],
                    )
                if inventory["embedded_code_candidates"]:
                    diagnostic(
                        "EMBEDDED_CODE_CANDIDATES",
                        "Assets contain code-like files; names alone do not prove dynamic loading.",
                        "Inspect application calls and payloads before deciding whether these assets execute.",
                        [item["path"] for item in inventory["embedded_code_candidates"]],
                        severity="warning",
                    )

                safe_to_read = not unsafe and not duplicates and not encrypted and not compression
                if len(main) == 1 and not limited and safe_to_read:
                    try:
                        with archive.open(main[0]) as stream:
                            header = stream.read(8)
                        matches = re.fullmatch(rb"dex\n[0-9]{3}\x00", header) is not None
                        inventory["main_dex_header"] = {
                            "hex": header.hex(),
                            "magic_matches": matches,
                            "version": header[4:7].decode("ascii") if matches else None,
                        }
                        if not matches:
                            diagnostic(
                                "INVALID_DEX_HEADER",
                                "classes.dex does not have the expected eight-byte DEX magic header.",
                                "Obtain valid bytecode; no semantic conversion was attempted.",
                            )
                    except (OSError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
                        diagnostic(
                            "UNREADABLE_MAIN_DEX",
                            "Cannot read the main DEX header: " + str(exc),
                            "Check archive integrity or obtain an uncorrupted APK.",
                        )

                if deep and safe_to_read:
                    inventory["top_directories"] = [
                        {"directory": d, "files": top_dir_counts[d], "bytes": b}
                        for d, b in top_dir_bytes.most_common(12)
                    ]
                    inventory["drawable_count_sampled"] = len(drawable_files)
                    inventory["layout_xml_count"] = len(layout_files)
                    inventory["layout_xml_sample"] = sorted(layout_files)[:40]

                    manifest_info = None
                    if manifest_member is not None and manifest_member.file_size <= MAX_DEEP_MANIFEST_BYTES:
                        try:
                            manifest_info = parse_manifest_bytes(archive.read(manifest_member))
                            report["manifest"] = manifest_info
                            report["verification"]["manifest_decoding"] = "passed_axml_binary"
                        except (OSError, ValueError, zipfile.BadZipFile, zlib.error) as exc:
                            report["manifest"] = {"error": str(exc)}
                            report["verification"]["manifest_decoding"] = "failed"
                            diagnostic(
                                "AXML_DECODE_FAILED",
                                f"Binary AndroidManifest.xml decode failed: {exc}",
                                "Inspect manifest structure independently.",
                                severity="warning",
                            )

                    app_pkg = manifest_info["package"] if isinstance(manifest_info, dict) and "package" in manifest_info else ""
                    launcher_acts = (
                        manifest_info.get("launcher_activities", []) if isinstance(manifest_info, dict) else []
                    )
                    app_prefixes = derive_app_prefixes(app_pkg, launcher_acts)
                    dex_reports = []
                    for dm in sorted(dex_members, key=lambda x: x.filename):
                        if dm.file_size > MAX_DEEP_DEX_BYTES:
                            continue
                        try:
                            dex_reports.append(
                                analyze_dex_bytes(
                                    dm.filename,
                                    archive.read(dm),
                                    app_pkg,
                                    extra_app_prefixes=app_prefixes,
                                )
                            )
                        except (OSError, ValueError, zipfile.BadZipFile, zlib.error):
                            continue
                    if dex_reports:
                        report["dex_analysis"] = merge_dex_analyses(dex_reports)

                    elf_reports = []
                    for em in sorted(elf_members, key=lambda x: x.filename):
                        if em.file_size > MAX_DEEP_ELF_BYTES:
                            continue
                        try:
                            elf_reports.append(analyze_elf_bytes(em.filename, archive.read(em)))
                        except (OSError, ValueError, zipfile.BadZipFile, zlib.error):
                            continue
                    if elf_reports:
                        report["elf_analysis"] = summarize_elf_reports(elf_reports)

                    report["porting_assessment"] = _build_porting_assessment(report)
        except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
            diagnostic(
                "INVALID_APK_ARCHIVE",
                "Cannot read the ZIP directory: " + str(exc),
                "Obtain a complete APK; no contents were executed or extracted.",
            )
    if any(item["severity"] == "error" for item in report["diagnostics"]):
        report["inspection_status"] = "blocked"
    return report


def _build_porting_assessment(report: dict) -> dict:
    """Classify APK complexity and recommend strict vs hybrid migration strategy."""
    inv = report["inventory"]
    mf = report.get("manifest") if isinstance(report.get("manifest"), dict) else {}
    dex = report.get("dex_analysis") if isinstance(report.get("dex_analysis"), dict) else {}
    elf = report.get("elf_analysis") if isinstance(report.get("elf_analysis"), dict) else {}

    has_native = bool(inv.get("native_libraries"))
    is_multidex = len([d for d in inv.get("dex_files", []) if d["role"] in {"main", "secondary"}]) > 1
    has_bg = bool(mf.get("services") or mf.get("receivers") or mf.get("providers"))
    uses_androidx = bool(dex.get("uses_androidx"))
    uses_kotlin = bool(dex.get("uses_kotlin"))
    uses_gms = bool(dex.get("uses_gms_or_firebase"))
    engines = elf.get("detected_native_engines", [])

    if not has_native and not is_multidex and not has_bg and not uses_androidx and not uses_gms:
        tier = "strict_verified_candidate"
        recommended_mode = "strict"
        summary = "Single-DEX pure-Java APK without native libraries or background components; eligible for strict verified conversion."
    elif has_native:
        tier = "native_ndk_hybrid"
        recommended_mode = "hybrid"
        engine_note = f" (detected engines: {', '.join(engines)})" if engines else ""
        summary = (
            f"Contains {len(inv['native_libraries'])} native .so libraries across {sorted(inv['native_abis'])}{engine_note}; "
            "cannot be losslessly converted from APK alone. Use --mode hybrid to generate HarmonyOS Stage-Model scaffold, "
            "permission/route mapping, and NDK CMake/JNI porting plan."
        )
    else:
        tier = "modern_jvm_hybrid"
        recommended_mode = "hybrid"
        summary = (
            "Modern Android JVM/Kotlin/AndroidX or multi-component APK outside strict single-DEX grammar; "
            "use --mode hybrid for layered HarmonyOS Stage-Model scaffolding and API gap mapping."
        )

    return {
        "tier": tier,
        "recommended_mode": recommended_mode,
        "has_native_code": has_native,
        "is_multidex": is_multidex,
        "uses_kotlin": uses_kotlin,
        "uses_androidx": uses_androidx,
        "uses_gms_or_firebase": uses_gms,
        "has_background_components": has_bg,
        "detected_native_engines": engines,
        "summary": summary,
    }


def _cell(value):
    return (
        html.escape(str(value))
        .replace("|", "&#124;")
        .replace("`", "&#96;")
        .replace("\x00", "\\0")
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )


def render_inspection(report):
    source, inventory = report["source"], report["inventory"]
    lines = [
        "# APK preflight inventory",
        "",
        f"Input: {_cell(source['input_apk'])}",
        f"SHA-256: {_cell(source['sha256'] or source.get('sha256_status', 'not computed'))}",
        f"Status: **{report['inspection_status']}** (`{report['inspection_kind']}`)",
        "",
        report["note"],
        "",
        "| Archive evidence | Value |",
        "|---|---|",
        f"| APK bytes | {source['bytes']} |",
        f"| ZIP entries | {inventory['zip_entries']} |",
        f"| Declared expanded bytes | {inventory['expanded_bytes']} |",
        f"| Root manifest present | {inventory['manifest_present']} |",
        "",
        "## Findings",
        "",
    ]
    if not report["diagnostics"]:
        lines += ["No archive-level blocker found. Semantic analysis is still required.", ""]
    for item in report["diagnostics"]:
        lines += [
            f"- **{item['severity']} / {item['code']}**: {_cell(item['message'])}",
            "  Action: " + _cell(item["action"]),
        ]
        if item.get("paths") and item["code"] not in {"JNI_NATIVE_LIBS", "MULTIDEX", "EMBEDDED_CODE_CANDIDATES"}:
            lines.append("  Entries: " + "; ".join(_cell(value) for value in item["paths"]))

    assessment = report.get("porting_assessment")
    if isinstance(assessment, dict):
        lines += [
            "",
            "## Porting Assessment",
            "",
            f"- Tier: `{assessment['tier']}` (recommended mode: `{assessment['recommended_mode']}`)",
            f"- Summary: {_cell(assessment['summary'])}",
        ]

    mf = report.get("manifest")
    if isinstance(mf, dict) and "package" in mf:
        lines += [
            "",
            "## Decoded AndroidManifest.xml (Binary AXML)",
            "",
            "| Field | Value |",
            "|---|---|",
            f"| Package | `{_cell(mf['package'])}` |",
            f"| Version | `{_cell(mf.get('version_name'))}` (code `{_cell(mf.get('version_code'))}`) |",
            f"| SDK | min `{_cell(mf.get('min_sdk'))}` / target `{_cell(mf.get('target_sdk'))}` / compile `{_cell(mf.get('compile_sdk'))}` |",
            f"| OpenGL ES | `{_cell(mf.get('gl_es_version') or 'none')}` |",
            f"| Launcher Activities | {', '.join('`' + _cell(a) + '`' for a in mf.get('launcher_activities', [])) or 'none'} |",
            f"| Components | {len(mf.get('activities', []))} Activities, {len(mf.get('services', []))} Services, {len(mf.get('receivers', []))} Receivers, {len(mf.get('providers', []))} Providers |",
            f"| Permissions | {len(mf.get('permissions', []))} declared |",
        ]

    dex = report.get("dex_analysis")
    if isinstance(dex, dict):
        lines += [
            "",
            "## MultiDEX & Framework Surface",
            "",
            f"- Total DEX files: **{dex['dex_count']}**, defined classes: **{dex['total_defined_classes']}** "
            f"(app: **{dex['application_classes']}** / {dex['application_ratio_percent']}%, libraries: **{dex['library_classes']}**)",
            f"- Flags: Kotlin=`{dex['uses_kotlin']}`, AndroidX=`{dex['uses_androidx']}`, GMS/Firebase=`{dex['uses_gms_or_firebase']}`",
            "",
            "| Android API / SDK | Referenced Types | HarmonyOS Counterpart | Porting Level |",
            "|---|---|---|---|",
        ]
        for api in dex.get("api_surface", [])[:20]:
            lines.append(
                f"| {_cell(api['android_api'])} | {api['referenced_types']} | {_cell(api['harmony_counterpart'])} | `{api['porting_level']}` |"
            )

    elf = report.get("elf_analysis")
    if isinstance(elf, dict):
        lines += [
            "",
            "## ELF Native Library & NDK Porting Matrix",
            "",
            f"- Native libraries: **{elf['total_so_files']}** across `{_cell(elf['abi_counts'])}`",
            f"- Detected native engines: {', '.join('`' + _cell(e) + '`' for e in elf['detected_native_engines']) or 'none'}",
            f"- Exported `Java_*` JNI hooks: **{elf['total_jni_exports']}**",
            "",
            "| Android Shared Lib (`DT_NEEDED`) | HarmonyOS NDK Target | Porting Level | Guidance |",
            "|---|---|---|---|",
        ]
        for dep in elf.get("ndk_dependency_matrix", []):
            lines.append(
                f"| `{_cell(dep['android_lib'])}` | {_cell(dep['harmony_ndk_target'])} | `{dep['porting_level']}` | {_cell(dep['guidance'])} |"
            )

    for title, records, keys in [
        ("DEX files", inventory["dex_files"], ("path", "bytes", "role")),
        ("Native libraries", inventory["native_libraries"], ("path", "abi", "bytes")),
        ("Embedded code candidates", inventory["embedded_code_candidates"], ("path", "bytes")),
    ]:
        lines += ["", "## " + title, "", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
        lines += ["| " + " | ".join(_cell(record[key]) for key in keys) + " |" for record in records]
    lines += [
        "",
        "APK signatures, full payload integrity, HarmonyOS compilation, signing, installation and device behavior were not verified.",
        "",
    ]
    return "\n".join(lines)


def write_inspection_report(apk_path, output_dir, *, deep: bool = False, compute_hash: bool = True):
    destination = Path(output_dir)
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise FileExistsError("Output directory is not empty; choose a new directory")
    report = inspect_apk(apk_path, deep=deep, compute_hash=compute_hash)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "inspection.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (destination / "inspection.md").write_text(render_inspection(report), encoding="utf-8")
    return report
