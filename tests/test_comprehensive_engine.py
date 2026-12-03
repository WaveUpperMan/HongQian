"""Comprehensive tests for GB-scale deep binary analysis, hybrid layered scaffolding,
bounded local-asset WebView -> @kit.ArkWeb migration, and dual-mode workbench.
"""
import base64
from functools import partial
import hashlib
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import struct
import sys
from threading import Thread
import zipfile

import pytest

from hongqian.axml import (
    ANDROID_NS,
    RES_STRING_POOL_TYPE,
    RES_XML_END_ELEMENT_TYPE,
    RES_XML_RESOURCE_MAP_TYPE,
    RES_XML_START_ELEMENT_TYPE,
    RES_XML_TYPE,
    TYPE_INT_BOOLEAN,
    TYPE_INT_DEC,
    TYPE_STRING,
    parse_manifest_bytes,
)
from hongqian.codegen import generate_project, render_page
from hongqian.dex_analysis import analyze_dex_bytes, derive_app_prefixes, merge_dex_analyses
from hongqian.elf_analysis import analyze_elf_bytes, summarize_elf_reports
from hongqian.frontend import analyze_decoded
from hongqian.hybrid import convert_hybrid
from hongqian.inspection import inspect_apk
from hongqian.semantics import Unsupported, run_trace, validate_ir

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workbench import Handler
from workbench_jobs import Workspace


# ---------------------------------------------------------------------------
# Synthetic binary builders (AXML, DEX, ELF64) — zero external dependencies
# ---------------------------------------------------------------------------

def _build_synthetic_axml(
    package="com.demo.game",
    activity="com.demo.game.GameActivity",
    permissions=("android.permission.INTERNET", "android.permission.CAMERA"),
    min_sdk=24,
    target_sdk=35,
):
    """Build a minimal spec-valid UTF-8 AXML AndroidManifest.xml."""
    strings = [
        ANDROID_NS,
        "manifest",
        "package",
        "uses-sdk",
        "minSdkVersion",
        "targetSdkVersion",
        "uses-permission",
        "name",
        "application",
        "activity",
        "intent-filter",
        "action",
        "category",
        "android.intent.action.MAIN",
        "android.intent.category.LAUNCHER",
        "exported",
        package,
        activity,
        *permissions,
    ]
    idx = {s: i for i, s in enumerate(strings)}

    # UTF-8 string pool
    encoded = []
    offsets = []
    cur = 0
    for s in strings:
        raw = s.encode("utf-8")
        offsets.append(cur)
        entry = bytes([len(s), len(raw)]) + raw + b"\x00"
        encoded.append(entry)
        cur += len(entry)
    pool_blob = b"".join(encoded)
    while len(pool_blob) % 4:
        pool_blob += b"\x00"
    sp_header = 28
    strings_start = sp_header + 4 * len(strings)
    sp_size = strings_start + len(pool_blob)
    sp_chunk = (
        struct.pack("<HHIIIIII", RES_STRING_POOL_TYPE, sp_header, sp_size, len(strings), 0, 1 << 8, strings_start, 0)
        + b"".join(struct.pack("<I", o) for o in offsets)
        + pool_blob
    )

    # Resource map (empty minimal)
    rm_chunk = struct.pack("<HHI", RES_XML_RESOURCE_MAP_TYPE, 8, 8)

    def start_el(tag, attrs):
        attr_bytes = b""
        for ns, aname, vtype, vdata, raw_idx in attrs:
            ns_i = idx[ns] if ns else 0xFFFFFFFF
            attr_bytes += struct.pack("<IIIHBBI", ns_i, idx[aname], raw_idx, 8, 0, vtype, vdata)
        body_size = 36 + len(attr_bytes)
        return (
            struct.pack("<HHIIIIIHHHHHH", RES_XML_START_ELEMENT_TYPE, 16, body_size, 1, 0xFFFFFFFF,
                        0xFFFFFFFF, idx[tag], 20, 20, len(attrs), 0, 0, 0)
            + attr_bytes
        )

    def end_el(tag):
        return struct.pack("<HHIIIII", RES_XML_END_ELEMENT_TYPE, 16, 24, 1, 0xFFFFFFFF, 0xFFFFFFFF, idx[tag])

    chunks = [sp_chunk, rm_chunk]
    chunks.append(start_el("manifest", [(None, "package", TYPE_STRING, idx[package], idx[package])]))
    chunks.append(start_el("uses-sdk", [
        (ANDROID_NS, "minSdkVersion", TYPE_INT_DEC, min_sdk, 0xFFFFFFFF),
        (ANDROID_NS, "targetSdkVersion", TYPE_INT_DEC, target_sdk, 0xFFFFFFFF),
    ]))
    chunks.append(end_el("uses-sdk"))
    for p in permissions:
        chunks.append(start_el("uses-permission", [(ANDROID_NS, "name", TYPE_STRING, idx[p], idx[p])]))
        chunks.append(end_el("uses-permission"))
    chunks.append(start_el("application", []))
    chunks.append(start_el("activity", [
        (ANDROID_NS, "name", TYPE_STRING, idx[activity], idx[activity]),
        (ANDROID_NS, "exported", TYPE_INT_BOOLEAN, 1, 0xFFFFFFFF),
    ]))
    chunks.append(start_el("intent-filter", []))
    chunks.append(start_el("action", [(ANDROID_NS, "name", TYPE_STRING, idx["android.intent.action.MAIN"], idx["android.intent.action.MAIN"])]))
    chunks.append(end_el("action"))
    chunks.append(start_el("category", [(ANDROID_NS, "name", TYPE_STRING, idx["android.intent.category.LAUNCHER"], idx["android.intent.category.LAUNCHER"])]))
    chunks.append(end_el("category"))
    chunks.append(end_el("intent-filter"))
    chunks.append(end_el("activity"))
    chunks.append(end_el("application"))
    chunks.append(end_el("manifest"))

    body = b"".join(chunks)
    return struct.pack("<HHI", RES_XML_TYPE, 8, 8 + len(body)) + body


def _build_synthetic_dex(class_descriptors, extra_type_descriptors=()):
    """Build a minimal valid DEX v035 binary with string_ids, type_ids, and class_defs."""
    all_types = list(class_descriptors) + list(extra_type_descriptors)
    header_size = 112
    str_ids_off = header_size
    type_ids_off = str_ids_off + 4 * len(all_types)
    class_defs_off = type_ids_off + 4 * len(all_types)
    data_off = class_defs_off + 32 * len(class_descriptors)

    str_data = bytearray()
    str_offsets = []
    for s in all_types:
        raw = s.encode("utf-8")
        str_offsets.append(data_off + len(str_data))
        assert len(raw) < 128
        str_data.append(len(raw))
        str_data.extend(raw)
        str_data.append(0)

    file_size = data_off + len(str_data)
    header = bytearray(header_size)
    header[0:8] = b"dex\n035\x00"
    struct.pack_into("<I", header, 32, file_size)
    struct.pack_into("<I", header, 36, header_size)
    struct.pack_into("<I", header, 40, 0x12345678)
    struct.pack_into("<II", header, 56, len(all_types), str_ids_off)
    struct.pack_into("<II", header, 64, len(all_types), type_ids_off)
    struct.pack_into("<II", header, 96, len(class_descriptors), class_defs_off)

    str_ids = b"".join(struct.pack("<I", o) for o in str_offsets)
    type_ids = b"".join(struct.pack("<I", i) for i in range(len(all_types)))
    class_defs = b"".join(struct.pack("<IIIIIIII", i, 1, 0xFFFFFFFF, 0, 0xFFFFFFFF, 0, 0, 0) for i in range(len(class_descriptors)))
    return bytes(header) + str_ids + type_ids + class_defs + bytes(str_data)


def _build_synthetic_elf64(soname="libcocos2dcpp.so", needed=("liblog.so", "libGLESv2.so", "libfmod.so"),
                           symbols=("JNI_OnLoad", "Java_com_demo_game_GameActivity_nativeTick")):
    """Build a minimal spec-valid little-endian AArch64 ELF64 shared object."""
    dynstr = bytearray(b"\x00")
    offsets = {}
    for s in (soname, *needed, *symbols):
        offsets[s] = len(dynstr)
        dynstr.extend(s.encode("utf-8") + b"\x00")

    # .dynamic entries: DT_SONAME (14), DT_NEEDED (1)..., DT_NULL (0)
    dyn_entries = [struct.pack("<qQ", 14, offsets[soname])]
    for lib in needed:
        dyn_entries.append(struct.pack("<qQ", 1, offsets[lib]))
    dyn_entries.append(struct.pack("<qQ", 0, 0))
    dynamic_blob = b"".join(dyn_entries)

    # .dynsym: null sym + GLOBAL defined symbols (shndx=1)
    dynsym_entries = [b"\x00" * 24]
    for sym in symbols:
        # st_name, st_info (STB_GLOBAL=1 << 4 | STT_FUNC=2), st_other, st_shndx=1, st_value, st_size
        dynsym_entries.append(struct.pack("<IBBHQQ", offsets[sym], (1 << 4) | 2, 0, 1, 0x1000, 16))
    dynsym_blob = b"".join(dynsym_entries)

    # Layout: ELF64 header (64) + dynstr + dynamic + dynsym + 4 section headers (4*64)
    off_dynstr = 64
    off_dynamic = off_dynstr + len(dynstr)
    off_dynsym = off_dynamic + len(dynamic_blob)
    off_shdr = off_dynsym + len(dynsym_blob)

    ehdr = struct.pack(
        "<16sHHIQQQIHHHHHH",
        b"\x7fELF\x02\x01\x01" + b"\x00" * 9,  # ELF64, little-endian
        3,    # ET_DYN
        183,  # EM_AARCH64
        1,    # EV_CURRENT
        0, 0, off_shdr, 0, 64, 0, 0, 64, 4, 0,
    )
    # Section 0: NULL, 1: STRTAB (3), 2: DYNAMIC (6, link=1), 3: DYNSYM (11, link=1)
    sh0 = b"\x00" * 64
    sh1 = struct.pack("<IIQQQQIIQQ", 0, 3, 0, 0, off_dynstr, len(dynstr), 0, 0, 1, 0)
    sh2 = struct.pack("<IIQQQQIIQQ", 0, 6, 0, 0, off_dynamic, len(dynamic_blob), 1, 0, 8, 16)
    sh3 = struct.pack("<IIQQQQIIQQ", 0, 11, 0, 0, off_dynsym, len(dynsym_blob), 1, 0, 8, 24)
    return ehdr + bytes(dynstr) + dynamic_blob + dynsym_blob + sh0 + sh1 + sh2 + sh3


def _write_synthetic_hybrid_apk(path: Path):
    axml = _build_synthetic_axml(
        package="moe.demo.rhythm",
        activity="demo.moe.GameActivity",
        permissions=("android.permission.INTERNET", "android.permission.VIBRATE", "android.permission.CAMERA"),
    )
    dex1 = _build_synthetic_dex(
        ["Ldemo/moe/GameActivity;", "Landroidx/appcompat/app/AppCompatActivity;", "Lorg/cocos2dx/lib/Cocos2dxActivity;"],
        extra_type_descriptors=["Landroid/opengl/GLSurfaceView;", "Landroid/database/sqlite/SQLiteDatabase;"],
    )
    dex2 = _build_synthetic_dex(["Ldemo/moe/ScoreEngine;", "Lkotlin/Unit;", "Lcom/google/firebase/FirebaseApp;"])
    elf = _build_synthetic_elf64()
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AndroidManifest.xml", axml)
        zf.writestr("classes.dex", dex1)
        zf.writestr("classes2.dex", dex2)
        zf.writestr("lib/arm64-v8a/libcocos2dcpp.so", elf)
    return path


# ---------------------------------------------------------------------------
# 1. Pure-Python AXML, MultiDEX, ELF analyzers + Hybrid Layered Engine
# ---------------------------------------------------------------------------

def test_pure_python_axml_multidex_elf_analyzers():
    mf = parse_manifest_bytes(_build_synthetic_axml(package="moe.demo.rhythm", activity="demo.moe.GameActivity"))
    assert mf["package"] == "moe.demo.rhythm"
    assert mf["min_sdk"] == 24 and mf["target_sdk"] == 35
    assert mf["launcher_activities"] == ["demo.moe.GameActivity"]
    assert "android.permission.INTERNET" in mf["permissions"]

    prefixes = derive_app_prefixes("moe.demo.rhythm", ["demo.moe.GameActivity"])
    assert "moe.demo.rhythm" in prefixes and "demo.moe" in prefixes

    d1 = analyze_dex_bytes("classes.dex", _build_synthetic_dex(
        ["Ldemo/moe/GameActivity;", "Landroidx/appcompat/app/AppCompatActivity;"],
        extra_type_descriptors=["Landroid/opengl/GLSurfaceView;"],
    ), "moe.demo.rhythm", extra_app_prefixes=prefixes)
    d2 = analyze_dex_bytes("classes2.dex", _build_synthetic_dex(["Ldemo/moe/ScoreEngine;", "Lkotlin/Unit;"]),
                           "moe.demo.rhythm", extra_app_prefixes=prefixes)
    merged = merge_dex_analyses([d1, d2])
    assert merged["dex_count"] == 2
    assert merged["application_classes"] == 2
    assert merged["uses_androidx"] is True and merged["uses_kotlin"] is True
    assert any("OpenGL" in item["android_api"] for item in merged["api_surface"])

    elf_rep = analyze_elf_bytes("lib/arm64-v8a/libcocos2dcpp.so", _build_synthetic_elf64())
    assert elf_rep["abi"] == "arm64-v8a"
    assert elf_rep["has_jni_onload"] is True
    assert elf_rep["engine_hint"] == "Cocos2d-x C++ Game Engine"
    assert elf_rep["jni_export_total"] == 1
    assert elf_rep["jni_exports"][0]["java_class"] == "com.demo.game.GameActivity"
    assert elf_rep["jni_exports"][0]["java_method"] == "nativeTick"
    summary = summarize_elf_reports([elf_rep])
    assert summary["total_so_files"] == 1
    assert any(m["android_lib"] == "liblog.so" and "hilog" in m["harmony_ndk_target"] for m in summary["ndk_dependency_matrix"])


def test_deep_inspect_and_hybrid_convert_honesty(tmp_path):
    apk = _write_synthetic_hybrid_apk(tmp_path / "rhythm.apk")
    # Strict preflight still blocks MultiDEX + JNI
    strict_insp = inspect_apk(apk, deep=False)
    assert strict_insp["inspection_status"] == "blocked"
    assert {"MULTIDEX", "JNI_NATIVE_LIBS"} <= {d["code"] for d in strict_insp["diagnostics"]}

    # Deep preflight decodes Manifest + MultiDEX + ELF + porting_assessment
    deep_insp = inspect_apk(apk, deep=True, compute_hash=True)
    assert deep_insp["manifest"]["package"] == "moe.demo.rhythm"
    assert deep_insp["dex_analysis"]["dex_count"] == 2
    assert deep_insp["dex_analysis"]["application_classes"] == 2
    assert deep_insp["elf_analysis"]["total_so_files"] == 1
    assert deep_insp["porting_assessment"]["tier"] == "native_ndk_hybrid"

    # Hybrid conversion with compute_hash=True binds exact SHA-256
    out1 = tmp_path / "hybrid-full"
    rep = convert_hybrid(apk, out1, compute_hash=True)
    expected_sha = hashlib.sha256(apk.read_bytes()).hexdigest()
    assert rep["migration_mode"] == "hybrid_scaffold"
    assert rep["strict_equivalence_verified"] is False
    assert rep["source_apk_sha256"] == expected_sha
    assert rep["native_project_generated"] is True
    assert (out1 / "harmony/entry/src/main/cpp/CMakeLists.txt").is_file()
    assert (out1 / "harmony/entry/src/main/cpp/hq_ndk_bridge_stub.cpp").is_file()
    assert (out1 / "harmony/entry/src/main/cpp/NDK_PORTING_PLAN.md").is_file()
    mod = json.loads((out1 / "harmony/entry/src/main/module.json5").read_text(encoding="utf-8"))
    perms = [p["name"] for p in mod["module"].get("requestPermissions", [])]
    assert "ohos.permission.INTERNET" in perms
    assert "ohos.permission.VIBRATE" in perms
    assert "ohos.permission.CAMERA" not in perms  # user_grant excluded from auto module.json5

    # Fast-hash honesty: never fabricate a surrogate SHA-256
    out2 = tmp_path / "hybrid-fast"
    rep_fast = convert_hybrid(apk, out2, compute_hash=False)
    assert rep_fast["source_apk_sha256"] is None
    assert rep_fast["source_apk_sha256_status"] == "skipped_by_flag"


# ---------------------------------------------------------------------------
# 2. Bounded Local-Asset WebView -> @kit.ArkWeb + rawfile/ + screenOrientation
# ---------------------------------------------------------------------------

def _make_decoded_webview(
    root: Path,
    *,
    orientation="landscape",
    load_url="file:///android_asset/index.html",
    extra_oncreate="",
    extra_assets=None,
    client_java=None,
    use_client=True,
    on_back=True,
):
    res = root / "resources"
    (res / "res/layout").mkdir(parents=True, exist_ok=True)
    (res / "res/values").mkdir(parents=True, exist_ok=True)
    (res / "assets").mkdir(parents=True, exist_ok=True)
    src = root / "sources/com/example/game"
    src.mkdir(parents=True, exist_ok=True)

    orient_attr = f' android:screenOrientation="{orientation}"' if orientation else ""
    (res / "AndroidManifest.xml").write_text(
        f'<?xml version="1.0" encoding="utf-8"?>\n'
        f'<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.example.game">\n'
        f'  <application android:label="@string/app_name">\n'
        f'    <activity android:name=".MainActivity" android:exported="true"{orient_attr}>\n'
        f'      <intent-filter>\n'
        f'        <action android:name="android.intent.action.MAIN"/>\n'
        f'        <category android:name="android.intent.category.LAUNCHER"/>\n'
        f'      </intent-filter>\n'
        f'    </activity>\n'
        f'  </application>\n'
        f'</manifest>\n',
        encoding="utf-8",
    )
    (res / "res/values/strings.xml").write_text(
        '<resources><string name="app_name">Pixel Breaker</string></resources>\n',
        encoding="utf-8",
    )
    (res / "res/layout/activity_main.xml").write_text(
        '<RelativeLayout xmlns:android="http://schemas.android.com/apk/res/android"'
        ' android:layout_width="match_parent" android:layout_height="match_parent">\n'
        '  <WebView android:id="@+id/game_web" android:layout_width="match_parent" android:layout_height="match_parent"/>\n'
        '</RelativeLayout>\n',
        encoding="utf-8",
    )
    (res / "assets/index.html").write_text("<html><body><h1>Breaker</h1><script src='app.js'></script></body></html>", encoding="utf-8")
    (res / "assets/app.js").write_text("console.log('ready');", encoding="utf-8")
    for rel, content in (extra_assets or {}).items():
        p = res / "assets" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    if client_java is None:
        client_java = (
            "package com.example.game;\n"
            "import android.webkit.WebView;\n"
            "import android.webkit.WebViewClient;\n"
            "class LocalClient extends WebViewClient {\n"
            "  LocalClient() {}\n"
            "  public boolean shouldOverrideUrlLoading(WebView v, String u) {\n"
            "    v.loadUrl(u);\n"
            "    return true;\n"
            "  }\n"
            "}\n"
        )
    if client_java:
        (src / "LocalClient.java").write_text(client_java, encoding="utf-8")

    back_code = (
        "  public void onBackPressed() {\n"
        "    if (this.mWeb.canGoBack()) { this.mWeb.goBack(); } else { super.onBackPressed(); }\n"
        "  }\n"
    ) if on_back else ""
    client_line = "    this.mWeb.setWebViewClient(new LocalClient());\n" if use_client else ""
    load_line = f'    this.mWeb.loadUrl("{load_url}");\n' if load_url is not None else ""
    (src / "MainActivity.java").write_text(
        "package com.example.game;\n"
        "import android.app.Activity;\n"
        "import android.os.Bundle;\n"
        "import android.webkit.WebSettings;\n"
        "import android.webkit.WebView;\n"
        "public class MainActivity extends Activity {\n"
        "  private WebView mWeb;\n"
        f"{back_code}"
        "  protected void onCreate(Bundle b) {\n"
        "    super.onCreate(b);\n"
        "    setContentView(R.layout.activity_main);\n"
        "    WebView w = (WebView) findViewById(R.id.game_web);\n"
        "    this.mWeb = w;\n"
        "    WebSettings s = w.getSettings();\n"
        "    s.setJavaScriptEnabled(true);\n"
        "    s.setDomStorageEnabled(true);\n"
        f"{client_line}"
        f"{extra_oncreate}\n"
        f"{load_line}"
        "  }\n"
        "}\n",
        encoding="utf-8",
    )
    return root


def test_webview_local_asset_end_to_end_and_codegen(tmp_path):
    decoded = _make_decoded_webview(tmp_path / "decoded")
    ir = analyze_decoded(decoded, sha="a" * 64)
    assert ir["status"] == "supported", ir["diagnostics"]
    assert ir["orientation"] == "landscape"
    assert ir["source"]["app_label"] == "Pixel Breaker"
    assert {a["path"] for a in ir["rawfile_assets"]} == {"index.html", "app.js"}
    assert any(d["code"] == "WEBVIEW_EMBEDDED_RUNTIME" for d in ir["diagnostics"])

    # Host trace tracks webview entry_asset & back press
    tr = run_trace(ir, [{"back": True}])
    assert tr["snapshots"][0]["webview"]["game_web"]["current_asset"] == "index.html"
    assert tr["snapshots"][1]["webview"]["game_web"]["exited"] is True

    # Attach inline content_base64 so generate_project packages rawfile/ without a source APK
    for item in ir["rawfile_assets"]:
        raw = (decoded / "resources/assets" / item["path"]).read_bytes()
        item["content_base64"] = base64.b64encode(raw).decode("ascii")
    out_proj = tmp_path / "harmony"
    generate_project(ir, out_proj)
    ets = (out_proj / "entry/src/main/ets/pages/Index.ets").read_text(encoding="utf-8")
    assert "import { webview } from '@kit.ArkWeb';" in ets
    assert 'Web({ src: $rawfile("index.html"), controller: this.hqWeb_game_web })' in ets
    assert ".javaScriptAccess(true)" in ets and ".domStorageAccess(true)" in ets
    assert "accessBackward()" in ets and "return false;" in ets
    mod = json.loads((out_proj / "entry/src/main/module.json5").read_text(encoding="utf-8"))
    assert mod["module"]["abilities"][0]["orientation"] == "landscape"
    assert (out_proj / "entry/src/main/resources/rawfile/index.html").is_file()
    assert (out_proj / "entry/src/main/resources/rawfile/app.js").is_file()


@pytest.mark.parametrize(
    "label,kwargs",
    [
        ("remote_https_url", {"load_url": "https://example.com/app"}),
        ("js_interface", {"extra_oncreate": '    this.mWeb.addJavascriptInterface(this, "Android");'}),
        ("eval_js", {"extra_oncreate": '    this.mWeb.evaluateJavascript("1+1", null);'}),
        ("missing_asset", {"load_url": "file:///android_asset/missing.html"}),
        ("unloaded_webview", {"load_url": None}),
        ("unreferenced_client", {"use_client": False}),
        ("forbidden_so_in_assets", {"extra_assets": {"payload.so": b"\x7fELF"}}),
        ("unsupported_orientation", {"orientation": "behind"}),
        ("custom_should_intercept", {
            "client_java": (
                "package com.example.game;\n"
                "import android.webkit.WebView;\n"
                "import android.webkit.WebViewClient;\n"
                "class LocalClient extends WebViewClient {\n"
                "  public void onPageFinished(WebView v, String u) {}\n"
                "}\n"
            )
        }),
    ],
)
def test_webview_fail_closed_guards(tmp_path, label, kwargs):
    decoded = _make_decoded_webview(tmp_path / label, **kwargs)
    ir = analyze_decoded(decoded, sha="b" * 64)
    assert ir["status"] == "blocked", f"Expected {label} to fail closed"


def test_webview_validate_ir_rejects_undeclared_asset():
    bad_ir = {
        "schema_version": "0.1",
        "source": {"sha256": "c" * 64},
        "status": "supported",
        "ui": {"type": "column", "id": "root", "children": [
            {"type": "webview", "id": "wv", "entry_asset": "index.html", "js_enabled": True}
        ]},
        "state": [],
        "on_start": [],
        "handlers": [],
        "diagnostics": [],
    }
    with pytest.raises(Unsupported):
        validate_ir(bad_ir)


# ---------------------------------------------------------------------------
# 3. Workbench Dual-Mode & Local Large-APK Endpoint
# ---------------------------------------------------------------------------

def test_workbench_local_hybrid_run_and_http_boundary(tmp_path):
    apk = _write_synthetic_hybrid_apk(tmp_path / "big_rhythm.apk")
    ws = Workspace(tmp_path / "runs", "127.0.0.1:10001")
    try:
        with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, workspace=ws)) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def post_local(payload, headers=None):
                    body = json.dumps(payload).encode("utf-8")
                    hdrs = {"X-HongQian-Action": "local", "Content-Type": "application/json",
                            "Content-Length": str(len(body)), **(headers or {})}
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                    try:
                        conn.request("POST", "/api/runs/local", body=body, headers=hdrs)
                        rep = conn.getresponse()
                        return rep.status, json.loads(rep.read().decode("utf-8"))
                    finally:
                        conn.close()

                # Cross-origin rejected
                st, _ = post_local({"path": str(apk), "mode": "hybrid"}, headers={"Origin": "https://evil.local"})
                assert st == 403
                # Non-existent file rejected
                st, _ = post_local({"path": str(tmp_path / "nope.apk"), "mode": "hybrid"})
                assert st == 400
                # Valid local hybrid import accepted
                st, data = post_local({"path": str(apk), "mode": "hybrid"})
                assert st == 202 and "id" in data
                ident = data["id"]
            finally:
                server.shutdown()
                thread.join()
        ws.pool.shutdown(wait=True)
        detail = ws.view(ident)
        assert detail["mode"] == "hybrid"
        assert detail["migration_mode"] == "hybrid_scaffold"
        assert detail["stages"]["inspect"] == "passed"
        assert detail["stages"]["convert"] == "passed"
        assert detail["deep_summary"]["dex_files"] == 2
        assert detail["deep_summary"]["native_libraries"] == 1
        assert detail["deep_summary"]["jni_hooks"] == 1
        assert "project" in detail["files"] and "audit" in detail["files"] and "audit_md" in detail["files"]
        assert ws.artifact(ident, "audit").is_file()
    finally:
        ws.pool.shutdown(wait=True)


def test_verify_build_binding_supports_hybrid_audit_schema(tmp_path):
    from verify_apk_case import sha256, verify_build_binding

    apk = _write_synthetic_hybrid_apk(tmp_path / "hybrid_bind.apk")
    expected_sha = sha256(apk)
    out = tmp_path / "conv"
    convert_hybrid(apk, out, compute_hash=True)
    proj = out / "harmony"
    app_cfg = json.loads((proj / "AppScope/app.json5").read_text(encoding="utf-8"))
    bundle = app_cfg["app"]["bundleName"]

    # Create a minimal structural unsigned HAP (module.json + PANDA bytecode)
    hap = tmp_path / "entry-default-unsigned.hap"
    with zipfile.ZipFile(hap, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("module.json", json.dumps({"app": {"bundleName": bundle}, "module": {"name": "entry"}}))
        zf.writestr("ets/modules.abc", b"PANDA\x00\x00\x00" + b"\x00" * 32)

    build_rec = {
        "harmony_build": "passed_unsigned",
        "project": str(proj),
        "source_snapshot": {
            "files": {
                "AppScope/app.json5": sha256(proj / "AppScope/app.json5"),
                "migration-audit.json": sha256(proj / "migration-audit.json"),
            }
        },
        "artifacts": [{"path": str(hap), "sha256": sha256(hap), "signed": False}],
    }
    bound_bundle, bound_hap = verify_build_binding(proj, build_rec, expected_sha)
    assert bound_bundle == bundle
    assert bound_hap["sha256"] == sha256(hap)
    with pytest.raises(ValueError, match="different source APK"):
        verify_build_binding(proj, build_rec, "0" * 64)
