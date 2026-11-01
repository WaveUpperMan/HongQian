import json
import struct
import warnings
import zipfile

import pytest

from hongqian import inspection
from hongqian.cli import main


def apk_zip(path, additions=(), compression=zipfile.ZIP_DEFLATED, main=b"dex\n035\0bytecode-not-fully-validated"):
    with zipfile.ZipFile(path, "w", compression=compression) as archive:
        archive.writestr("AndroidManifest.xml", b"binary-manifest-not-decoded")
        archive.writestr("classes.dex", main)
        for name, payload in additions:
            archive.writestr(name, payload)
    return path


def codes(report):
    return {item["code"] for item in report["diagnostics"]}


def test_no_archive_blocker_never_becomes_compatibility_or_signature_success(tmp_path):
    apk = apk_zip(tmp_path / "minimal.apk")
    report = inspection.inspect_apk(apk)
    assert report["inspection_status"] == "requires_semantic_analysis"
    assert report["inventory"]["main_dex_header"]["magic_matches"] is True
    assert report["inventory"]["main_dex_header"]["version"] == "035"
    assert report["verification"]["apk_signature"] == "not_verified"
    assert report["verification"]["manifest_decoding"] == report["verification"]["harmony_build"] == "not_run"
    assert "not APK validity" in report["note"]
    assert not report["diagnostics"]


def test_all_dependency_families_and_abi_sizes_are_reported_together(tmp_path):
    apk = apk_zip(tmp_path / "complex.apk", [
        ("classes2.dex", b"dex\n035\0more"),
        ("lib/arm64-v8a/libbusiness.so", b"native-a"),
        ("lib/x86_64/libbusiness.so", b"native-bb"),
        ("lib/arm64-v8a/libother.so", b"x"),
        ("assets/plugin.jar", b"may-be-data"),
        ("assets/plugin/secondary.dex", b"dex\n035\0"),
    ])
    report = inspection.inspect_apk(apk)
    assert report["inspection_status"] == "blocked"
    assert {"MULTIDEX", "JNI_NATIVE_LIBS", "EMBEDDED_CODE_CANDIDATES"} <= codes(report)
    assert report["inventory"]["native_abis"] == {
        "arm64-v8a": {"files": 2, "bytes": 9}, "x86_64": {"files": 1, "bytes": 9}}
    assert len(report["inventory"]["dex_files"]) == 3
    assert len(report["inventory"]["embedded_code_candidates"]) == 2
    warning = next(item for item in report["diagnostics"] if item["code"] == "EMBEDDED_CODE_CANDIDATES")
    assert warning["severity"] == "warning" and "do not prove" in warning["message"]


@pytest.mark.parametrize("path", ["../outside.txt", "/absolute.txt", "C:/drive.txt", "C:\\drive.txt", "assets\\payload.jar"])
def test_unsafe_paths_block_without_extracting_anything(tmp_path, path):
    stored = path.replace("\\", "/")
    apk = apk_zip(tmp_path / "bad-path.apk", [(stored, b"payload")])
    if "\\" in path:
        # ZipInfo also sanitizes names while writing on Windows. Patch equal-
        # length header names to create the malicious archive actually tested.
        apk.write_bytes(apk.read_bytes().replace(stored.encode(), path.encode()))
    report = inspection.inspect_apk(apk)
    assert report["inspection_status"] == "blocked"
    assert "UNSAFE_APK_PATH" in codes(report)
    assert report["inventory"]["main_dex_header"] is None
    assert {p.name for p in tmp_path.iterdir()} == {"bad-path.apk"}


def test_duplicates_are_detected_after_path_normalization(tmp_path):
    apk = apk_zip(tmp_path / "duplicate.apk", [("assets/x.jar", b"first"), ("assets/./x.jar", b"second")])
    report = inspection.inspect_apk(apk)
    assert "DUPLICATE_ZIP_PATH" in codes(report)
    diagnostic = next(item for item in report["diagnostics"] if item["code"] == "DUPLICATE_ZIP_PATH")
    assert diagnostic["paths"][0]["normalized_path"] == "assets/x.jar"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        apk_zip(apk, [("classes.dex", b"other main")])
    report = inspection.inspect_apk(apk)
    assert "DUPLICATE_ZIP_PATH" in codes(report)
    assert report["inventory"]["main_dex_header"] is None


def test_archived_nul_name_is_not_hidden_by_zipinfo_sanitization(tmp_path):
    apk = apk_zip(tmp_path / "nul.apk", [("assets/payloadXjar", b"data")])
    apk.write_bytes(apk.read_bytes().replace(b"assets/payloadXjar", b"assets/payload\x00jar"))
    report = inspection.inspect_apk(apk)
    assert "UNSAFE_APK_PATH" in codes(report)
    assert report["inventory"]["main_dex_header"] is None
    assert "\\0" in inspection.render_inspection(report)


def test_expansion_limits_prevent_payload_header_reads(tmp_path, monkeypatch):
    apk = apk_zip(tmp_path / "expanded.apk", [("assets/compressible", b"x" * 4096)])
    monkeypatch.setattr(inspection, "MAX_EXPANDED_BYTES", 1024)
    original = zipfile.ZipFile.open

    def must_not_read(*args, **kwargs):
        raise AssertionError("Expansion-limited content must not be opened")

    monkeypatch.setattr(zipfile.ZipFile, "open", must_not_read)
    report = inspection.inspect_apk(apk)
    assert "APK_EXPANSION_LIMIT" in codes(report)
    assert report["inventory"]["expanded_bytes"] > 4096
    assert report["inventory"]["main_dex_header"] is None
    monkeypatch.setattr(zipfile.ZipFile, "open", original)


def test_entry_and_input_size_limits_are_separate(tmp_path, monkeypatch):
    apk = apk_zip(tmp_path / "limits.apk")
    monkeypatch.setattr(inspection, "MAX_ENTRIES", 1)
    assert "APK_EXPANSION_LIMIT" in codes(inspection.inspect_apk(apk))
    monkeypatch.setattr(inspection, "MAX_APK_BYTES", 1)
    report = inspection.inspect_apk(apk)
    assert codes(report) == {"APK_SIZE_LIMIT"}
    assert report["source"]["sha256"] is None
    assert report["source"]["sha256_status"] == "not_computed_size_limit"


def test_encrypted_and_non_apk_compression_are_explicit_blockers(tmp_path):
    apk = apk_zip(tmp_path / "encrypted.apk", compression=zipfile.ZIP_STORED)
    data = bytearray(apk.read_bytes())
    for signature, offset in [(b"PK\x03\x04", 6), (b"PK\x01\x02", 8)]:
        start = 0
        while (position := data.find(signature, start)) != -1:
            struct.pack_into("<H", data, position + offset, struct.unpack_from("<H", data, position + offset)[0] | 1)
            start = position + 4
    apk.write_bytes(data)
    report = inspection.inspect_apk(apk)
    assert "ENCRYPTED_ZIP_ENTRY" in codes(report)
    assert report["inventory"]["main_dex_header"] is None
    compressed = apk_zip(tmp_path / "bzip.apk", compression=zipfile.ZIP_BZIP2)
    report = inspection.inspect_apk(compressed)
    assert "UNSUPPORTED_ZIP_COMPRESSION" in codes(report)
    assert report["inventory"]["main_dex_header"] is None


def test_missing_structure_bad_zip_and_bad_dex_keep_distinct_findings(tmp_path):
    empty = tmp_path / "empty.apk"
    with zipfile.ZipFile(empty, "w"):
        pass
    assert {"MISSING_MANIFEST", "MISSING_MAIN_DEX"} <= codes(inspection.inspect_apk(empty))
    invalid = tmp_path / "invalid.apk"
    invalid.write_bytes(b"not a zip")
    assert codes(inspection.inspect_apk(invalid)) == {"INVALID_APK_ARCHIVE"}
    bad_dex = apk_zip(tmp_path / "bad-dex.apk", main=b"bad magic")
    assert "INVALID_DEX_HEADER" in codes(inspection.inspect_apk(bad_dex))


def test_cli_report_has_full_inventory_and_refuses_overwrite(tmp_path, capsys):
    apk = apk_zip(tmp_path / "app.apk", [("lib/arm64-v8a/libtest.so", b"native")])
    output = tmp_path / "report"
    assert main(["inspect", str(apk), "--out", str(output)]) == 2
    result = json.loads((output / "inspection.json").read_text(encoding="utf-8"))
    markdown = (output / "inspection.md").read_text(encoding="utf-8")
    assert result["inspection_status"] == "blocked"
    assert "lib/arm64-v8a/libtest.so" in markdown
    original = (output / "inspection.json").read_bytes()
    assert main(["inspect", str(apk), "--out", str(output)]) == 1
    assert (output / "inspection.json").read_bytes() == original
    assert "not empty" in capsys.readouterr().err
