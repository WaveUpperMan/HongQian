"""Bounded ZIP-only APK preflight inventory, without execution or decoding.

A clean preflight still requires semantic analysis. File names and a DEX magic
header do not establish Android validity, signature trust or HarmonyOS support.
"""
import hashlib
import html
import json
from pathlib import Path
import posixpath
import re
import zipfile
import zlib


MAX_APK_BYTES = 100 * 1024 * 1024
MAX_EXPANDED_BYTES = 200 * 1024 * 1024
MAX_ENTRIES = 20000
APK_COMPRESSION = {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}


def inspect_apk(apk_path):
    """Inventory archive evidence only; never return a 'supported' verdict."""
    apk = Path(apk_path).resolve()
    if not apk.is_file():
        raise ValueError("Input must be an existing APK file")
    size = apk.stat().st_size
    report = {
        "schema_version": "0.1",
        "inspection_kind": "archive_only_preflight",
        "source": {"input_apk": str(apk), "bytes": size, "sha256": None},
        "inspection_status": "requires_semantic_analysis",
        "inventory": {"zip_entries": None, "expanded_bytes": None,
                      "manifest_present": False, "dex_files": [],
                      "main_dex_header": None, "native_libraries": [],
                      "native_abis": {}, "embedded_code_candidates": []},
        "diagnostics": [],
        "verification": {"manifest_decoding": "not_run", "apk_signature": "not_verified",
                         "full_archive_content_integrity": "not_verified",
                         "semantic_analysis": "not_run", "harmony_build": "not_run",
                         "signing": "not_run", "installation": "not_run",
                         "device_behavior_comparison": "not_run"},
        "note": "Archive inventory is not APK validity, signature verification or HarmonyOS compatibility."
    }

    def diagnostic(code, message, action, paths=None, severity="error"):
        item = {"severity": severity, "code": code, "message": message, "action": action}
        if paths:
            item["paths"] = paths
        report["diagnostics"].append(item)

    if size > MAX_APK_BYTES:
        diagnostic("APK_SIZE_LIMIT", "APK exceeds the 100 MiB inspection limit.",
                   "Use a bounded input; no archive contents or digest were read.")
        report["source"]["sha256_status"] = "not_computed_size_limit"
    else:
        with apk.open("rb") as stream:
            report["source"]["sha256"] = hashlib.file_digest(stream, "sha256").hexdigest()
        try:
            with zipfile.ZipFile(apk) as archive:
                members = archive.infolist()
                inventory = report["inventory"]
                inventory["zip_entries"] = len(members)
                inventory["expanded_bytes"] = sum(member.file_size for member in members)
                limited = len(members) > MAX_ENTRIES or inventory["expanded_bytes"] > MAX_EXPANDED_BYTES
                if limited:
                    diagnostic("APK_EXPANSION_LIMIT", "Archive exceeds 20,000 entries or 200 MiB expanded data.",
                               "Reduce or independently inspect the archive; payload headers were not decompressed.")
                names = {}
                unsafe, encrypted, compression = [], [], []
                dex_members = []
                for member in members:
                    # ZipInfo.filename is sanitized on Windows (backslashes and
                    # NUL suffixes can disappear); inspect the archived name.
                    raw = member.orig_filename
                    slash = raw.replace("\\", "/")
                    normalized = posixpath.normpath(slash).rstrip("/")
                    if ("\\" in raw or "\x00" in raw or slash.startswith("/") or ":" in slash
                            or any(part in {".", ".."} for part in slash.split("/"))
                            or normalized in {"", "."}):
                        unsafe.append(raw)
                    names.setdefault(normalized, []).append(raw)
                    if member.flag_bits & 0x41:
                        encrypted.append(raw)
                    if member.compress_type not in APK_COMPRESSION:
                        compression.append({"path": raw, "method": member.compress_type})
                    if member.is_dir():
                        continue
                    if slash == "AndroidManifest.xml":
                        inventory["manifest_present"] = True
                    if slash.endswith(".dex"):
                        role = "main" if slash == "classes.dex" else "secondary" if re.fullmatch(r"classes[0-9]+\.dex", slash) else "embedded"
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
                    if slash.startswith("assets/") and slash.lower().endswith((".dex", ".apk", ".jar", ".so")):
                        inventory["embedded_code_candidates"].append({"path": raw, "bytes": member.file_size})
                if unsafe:
                    diagnostic("UNSAFE_APK_PATH", "Archive contains non-canonical or unsafe extraction paths.",
                               "Reject traversal, absolute/drive paths and backslash ambiguities before decoding.", unsafe)
                duplicates = [{"normalized_path": name, "entries": raw_names}
                              for name, raw_names in names.items() if len(raw_names) > 1]
                if duplicates:
                    diagnostic("DUPLICATE_ZIP_PATH", "Multiple archive entries resolve to the same normalized path.",
                               "Reject ambiguous contents; do not let extraction order choose application code.", duplicates)
                if encrypted:
                    diagnostic("ENCRYPTED_ZIP_ENTRY", "Encrypted archive entries cannot be inspected safely by this pipeline.",
                               "Obtain an ordinary, inspectable APK from its developer.", encrypted)
                if compression:
                    diagnostic("UNSUPPORTED_ZIP_COMPRESSION", "Entries use compression other than stored/deflate.",
                               "Use an ordinary APK ZIP encoding; no unsupported entry was decompressed.", compression)
                if not inventory["manifest_present"]:
                    diagnostic("MISSING_MANIFEST", "The archive has no root AndroidManifest.xml file.",
                               "Supply the complete APK; package structure has not passed the input boundary.")
                main = [m for m in dex_members if m.filename == "classes.dex"]
                if not main:
                    diagnostic("MISSING_MAIN_DEX", "The archive has no root classes.dex file.",
                               "Resource-only/split packages are outside the current single-APK input boundary.")
                secondaries = [m.filename for m in dex_members if m.filename != "classes.dex"]
                if secondaries:
                    diagnostic("MULTIDEX", "Secondary root DEX files require dependency and whole-program analysis.",
                               "Extend semantic coverage for every DEX; merely merging or repacking files is insufficient.", secondaries)
                if inventory["native_libraries"]:
                    diagnostic("JNI_NATIVE_LIBS", "The APK contains Android native libraries; automatic native migration is unsupported.",
                               "Port/rebuild native code for HarmonyOS ABIs and review JNI, Android runtime and libc dependencies.",
                               [item["path"] for item in inventory["native_libraries"]])
                if inventory["embedded_code_candidates"]:
                    diagnostic("EMBEDDED_CODE_CANDIDATES", "Assets contain code-like files; names alone do not prove dynamic loading.",
                               "Inspect application calls and payloads before deciding whether these assets execute.",
                               [item["path"] for item in inventory["embedded_code_candidates"]], severity="warning")
                # Never read duplicate/encrypted/unsupported/oversized payloads.
                if len(main) == 1 and not limited and not unsafe and not duplicates and not encrypted and not compression:
                    try:
                        with archive.open(main[0]) as stream:
                            header = stream.read(8)
                        matches = re.fullmatch(rb"dex\n[0-9]{3}\x00", header) is not None
                        inventory["main_dex_header"] = {"hex": header.hex(), "magic_matches": matches,
                                                        "version": header[4:7].decode("ascii") if matches else None}
                        if not matches:
                            diagnostic("INVALID_DEX_HEADER", "classes.dex does not have the expected eight-byte DEX magic header.",
                                       "Obtain valid bytecode; no semantic conversion was attempted.")
                    except (OSError, RuntimeError, zipfile.BadZipFile, zlib.error, EOFError) as exc:
                        diagnostic("UNREADABLE_MAIN_DEX", "Cannot read the main DEX header: " + str(exc),
                                   "Check archive integrity or obtain an uncorrupted APK.")
        except (zipfile.BadZipFile, OSError, ValueError, EOFError) as exc:
            diagnostic("INVALID_APK_ARCHIVE", "Cannot read the ZIP directory: " + str(exc),
                       "Obtain a complete APK; no contents were executed or extracted.")
    if any(item["severity"] == "error" for item in report["diagnostics"]):
        report["inspection_status"] = "blocked"
    return report


def _cell(value):
    return html.escape(str(value)).replace("|", "&#124;").replace("`", "&#96;").replace("\x00", "\\0").replace("\r", "\\r").replace("\n", "\\n")


def render_inspection(report):
    source, inventory = report["source"], report["inventory"]
    lines = ["# APK preflight inventory", "", f"Input: {_cell(source['input_apk'])}",
             f"SHA-256: {_cell(source['sha256'] or 'not computed')}",
             f"Status: **{report['inspection_status']}**", "", report["note"], "",
             "| Archive evidence | Value |", "|---|---|",
             f"| APK bytes | {source['bytes']} |", f"| ZIP entries | {inventory['zip_entries']} |",
             f"| Declared expanded bytes | {inventory['expanded_bytes']} |",
             f"| Root manifest present | {inventory['manifest_present']} |", "", "## Findings", ""]
    if not report["diagnostics"]:
        lines += ["No archive-level blocker found. Semantic analysis is still required.", ""]
    for item in report["diagnostics"]:
        lines += [f"- **{item['severity']} / {item['code']}**: {_cell(item['message'])}",
                  "  Action: " + _cell(item["action"])]
        if item.get("paths") and item["code"] not in {"JNI_NATIVE_LIBS", "MULTIDEX", "EMBEDDED_CODE_CANDIDATES"}:
            lines.append("  Entries: " + "; ".join(_cell(value) for value in item["paths"]))
    for title, records, keys in [("DEX files", inventory["dex_files"], ("path", "bytes", "role")),
                                  ("Native libraries", inventory["native_libraries"], ("path", "abi", "bytes")),
                                  ("Embedded code candidates", inventory["embedded_code_candidates"], ("path", "bytes"))]:
        lines += ["", "## " + title, "", "| " + " | ".join(keys) + " |", "|" + "---|" * len(keys)]
        lines += ["| " + " | ".join(_cell(record[key]) for key in keys) + " |" for record in records]
    lines += ["", "APK signatures, manifest semantics, full payload integrity, HarmonyOS compilation, signing, installation and device behavior were not verified.", ""]
    return "\n".join(lines)


def write_inspection_report(apk_path, output_dir):
    destination = Path(output_dir)
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise FileExistsError("Output directory is not empty; choose a new directory")
    report = inspect_apk(apk_path)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "inspection.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (destination / "inspection.md").write_text(render_inspection(report), encoding="utf-8")
    return report
