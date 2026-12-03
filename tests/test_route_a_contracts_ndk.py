"""Unit tests for Route A: ELF symbol-level ABI analysis, OS runtime contracts,
real HarmonyOS CMake/NAPI/XComponent/OHAudio/Bionic-shim generation, and HAP native lib validation.
"""
from __future__ import annotations

import json
from pathlib import Path
import struct
import zipfile

import pytest

from hongqian.elf_analysis import analyze_elf_bytes, summarize_elf_reports
from hongqian.hybrid import convert_hybrid
from hongqian.runtime_contracts import (
    analyze_runtime_contracts,
    render_background_contract_ets,
    render_ipc_contract_ets,
    render_runtime_contracts_markdown,
)
from hongqian.toolchain import _validate_hap

from tests.test_comprehensive_engine import _build_synthetic_axml, _build_synthetic_dex


def _build_elf64_with_undefs(
    soname: str = "libgame.so",
    needed: tuple[str, ...] = ("libc.so", "liblog.so", "libandroid.so", "libOpenSLES.so", "libGLESv3.so"),
    defined_syms: tuple[str, ...] = ("JNI_OnLoad", "Java_com_demo_rhythm_Main_nativeHit"),
    undef_syms: tuple[str, ...] = (
        "__errno@LIBC",
        "__android_log_print",
        "__system_property_get",
        "android_set_abort_message",
        "AAssetManager_open",
        "ANativeWindow_getWidth",
        "slCreateEngine",
        "eglSwapBuffers",
        "glDrawArrays",
        "global_counter_not_gles",
    ),
) -> bytes:
    dynstr = bytearray(b"\x00")
    offsets: dict[str, int] = {}
    for s in (soname, *needed, *defined_syms, *undef_syms):
        if s not in offsets:
            offsets[s] = len(dynstr)
            dynstr.extend(s.encode("utf-8") + b"\x00")

    dyn_entries = [struct.pack("<qQ", 14, offsets[soname])]
    for lib in needed:
        dyn_entries.append(struct.pack("<qQ", 1, offsets[lib]))
    dyn_entries.append(struct.pack("<qQ", 0, 0))
    dynamic_blob = b"".join(dyn_entries)

    dynsym_entries = [b"\x00" * 24]
    for sym in defined_syms:
        dynsym_entries.append(struct.pack("<IBBHQQ", offsets[sym], (1 << 4) | 2, 0, 1, 0x1000, 16))
    for sym in undef_syms:
        # st_shndx == 0 (SHN_UNDEF)
        dynsym_entries.append(struct.pack("<IBBHQQ", offsets[sym], (1 << 4) | 2, 0, 0, 0, 0))
    dynsym_blob = b"".join(dynsym_entries)

    off_dynstr = 64
    off_dynamic = off_dynstr + len(dynstr)
    off_dynsym = off_dynamic + len(dynamic_blob)
    off_shdr = off_dynsym + len(dynsym_blob)

    ehdr = struct.pack(
        "<16sHHIQQQIHHHHHH",
        b"\x7fELF\x02\x01\x01" + b"\x00" * 9,
        3,
        183,
        1,
        0, 0, off_shdr, 0, 64, 0, 0, 64, 4, 0,
    )
    sh0 = b"\x00" * 64
    sh1 = struct.pack("<IIQQQQIIQQ", 0, 3, 0, 0, off_dynstr, len(dynstr), 0, 0, 1, 0)
    sh2 = struct.pack("<IIQQQQIIQQ", 0, 6, 0, 0, off_dynamic, len(dynamic_blob), 1, 0, 8, 16)
    sh3 = struct.pack("<IIQQQQIIQQ", 0, 11, 0, 0, off_dynsym, len(dynsym_blob), 1, 0, 8, 24)
    return ehdr + bytes(dynstr) + dynamic_blob + dynsym_blob + sh0 + sh1 + sh2 + sh3


def test_elf_symbol_level_abi_classification():
    blob = _build_elf64_with_undefs()
    rep = analyze_elf_bytes("lib/arm64-v8a/libgame.so", blob)
    assert rep["undefined_count"] == 10
    hit_map = {h["symbol"]: h for h in rep["abi_symbol_hits"]}
    # @LIBC version suffix must be stripped cleanly
    assert "__errno" in hit_map and hit_map["__errno"]["category"] == "bionic_libc_abi"
    assert "__android_log_print" in hit_map and hit_map["__android_log_print"]["shim_capability"] == "shim_provided"
    assert "AAssetManager_open" in hit_map and hit_map["AAssetManager_open"]["category"] == "android_ndk_asset_io"
    assert "ANativeWindow_getWidth" in hit_map and hit_map["ANativeWindow_getWidth"]["category"] == "android_ndk_window_input"
    assert "slCreateEngine" in hit_map and hit_map["slCreateEngine"]["category"] == "android_ndk_audio_lowlatency"
    assert "eglSwapBuffers" in hit_map and hit_map["eglSwapBuffers"]["category"] == "android_ndk_graphics"
    assert "glDrawArrays" in hit_map and hit_map["glDrawArrays"]["category"] == "android_ndk_graphics"
    # Non-GLES lowercase symbol must NOT match "gl" prefix
    assert "global_counter_not_gles" not in hit_map

    summary = summarize_elf_reports([rep])
    assert summary["total_undefined_symbols"] == 10
    assert summary["abi_contract_summary"]["bionic_libc_abi"] == 4
    assert summary["abi_contract_summary"]["android_ndk_graphics"] == 2
    assert {s["symbol"] for s in summary["bionic_vs_musl_symbols"]} == {
        "__errno",
        "__android_log_print",
        "__system_property_get",
        "android_set_abort_message",
    }


def test_os_runtime_contracts_analysis_and_arkts_bridges():
    manifest = {
        "package": "com.example.chatrhythm",
        "activities": [{"name": "com.example.chatrhythm.MainActivity", "launch_mode": "singleTask"}],
        "services": [
            {"name": "com.example.chatrhythm.MsgKeepAliveService"},
            {"name": "com.google.firebase.messaging.FirebaseMessagingService"},
            {"name": "com.example.chatrhythm.AudioPlaybackService"},
        ],
        "receivers": [{"name": "com.example.chatrhythm.BootReceiver"}],
        "providers": [{"name": "com.example.chatrhythm.MsgProvider"}],
        "permissions": [
            "android.permission.INTERNET",
            "android.permission.FOREGROUND_SERVICE",
            "android.permission.WAKE_LOCK",
            "android.permission.RECEIVE_BOOT_COMPLETED",
            "com.google.android.c2dm.permission.RECEIVE",
        ],
    }
    dex_summary = {
        "api_surface": [
            {"android_api": "Android Binder IPC", "referenced_types": 3},
            {"android_api": "Firebase Cloud Messaging (FCM Push)", "referenced_types": 2},
            {"android_api": "Android AlarmManager Wakeup", "referenced_types": 1},
        ]
    }
    elf_rep = analyze_elf_bytes("lib/arm64-v8a/libgame.so", _build_elf64_with_undefs())
    elf_summary = summarize_elf_reports([elf_rep])

    contracts = analyze_runtime_contracts(manifest, dex_summary, elf_summary)
    assert contracts["total_domains"] == 6
    assert contracts["requires_native_lowlatency_bridge"] is True
    by_id = {c["id"]: c for c in contracts["contracts"]}
    assert by_id["background_freeze_vs_keepalive"]["severity"] == "critical"
    assert by_id["ipc_and_process_model"]["severity"] == "high"
    assert by_id["bionic_musl_abi_contract"]["severity"] == "critical"
    assert by_id["graphics_input_latency_contract"]["severity"] == "critical"
    assert by_id["audio_lowlatency_contract"]["severity"] == "critical"

    md = render_runtime_contracts_markdown(contracts)
    assert "后台冻结与统一推送契约" in md
    assert "Bionic 与 musl C 库符号级 ABI 契约" in md
    assert "OHAudio" in md

    bg_ets = render_background_contract_ets(manifest, contracts)
    assert "@kit.PushKit" in bg_ets
    assert "AUDIO_PLAYBACK" in bg_ets
    assert ": any" not in bg_ets and ": unknown" not in bg_ets

    ipc_ets = render_ipc_contract_ets(manifest, contracts)
    assert "import { Want } from '@kit.AbilityKit';" in ipc_ets
    assert "DataShareExtensionAbility" in ipc_ets


def test_hybrid_convert_emits_real_ndk_bridge_and_contracts(tmp_path: Path):
    apk = tmp_path / "native_rhythm.apk"
    axml = _build_synthetic_axml(
        package="com.demo.lowlatency",
        activity="com.demo.lowlatency.MainActivity",
        permissions=("android.permission.INTERNET", "android.permission.WAKE_LOCK"),
    )
    dex1 = _build_synthetic_dex(
        ["Lcom/demo/lowlatency/MainActivity;", "Landroidx/appcompat/app/AppCompatActivity;"],
        extra_type_descriptors=["Landroid/os/IBinder;", "Landroid/app/AlarmManager;"],
    )
    dex2 = _build_synthetic_dex(["Lcom/demo/lowlatency/AudioLoop;"])
    elf = _build_elf64_with_undefs()
    with zipfile.ZipFile(apk, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AndroidManifest.xml", axml)
        zf.writestr("classes.dex", dex1)
        zf.writestr("classes2.dex", dex2)
        zf.writestr("lib/arm64-v8a/libgame.so", elf)

    out = tmp_path / "out-native"
    rep = convert_hybrid(apk, out, compute_hash=True)
    assert rep["native_lowlatency_bridge_enabled"] is True
    assert rep["runtime_contract_domains"] == 6
    assert rep["abi_symbol_hits_total"] == 9
    assert rep["bionic_symbol_hits_total"] == 4

    harmony = out / "harmony"
    bp = json.loads((harmony / "entry/build-profile.json5").read_text(encoding="utf-8"))
    ext = bp["buildOption"]["externalNativeOptions"]
    assert ext["path"] == "./src/main/cpp/CMakeLists.txt"
    assert set(ext["abiFilters"]) == {"arm64-v8a", "x86_64"}

    oh_pkg = json.loads((harmony / "entry/oh-package.json5").read_text(encoding="utf-8"))
    assert oh_pkg["dependencies"]["libhq_native_bridge.so"] == "file:./src/main/cpp/types/libhq_native_bridge"

    pages = json.loads((harmony / "entry/src/main/resources/base/profile/main_pages.json").read_text(encoding="utf-8"))
    assert "pages/NativeBridge" in pages["src"]

    for rel in (
        "runtime-contracts.json",
        "RUNTIME_CONTRACTS.md",
        "entry/src/main/ets/contracts/BackgroundContractBridge.ets",
        "entry/src/main/ets/contracts/IpcWantContractBridge.ets",
        "entry/src/main/ets/pages/NativeBridge.ets",
        "entry/src/main/cpp/CMakeLists.txt",
        "entry/src/main/cpp/hq_native_bridge.cpp",
        "entry/src/main/cpp/hq_ohaudio_engine.h",
        "entry/src/main/cpp/hq_ohaudio_engine.cpp",
        "entry/src/main/cpp/hq_bionic_shim.h",
        "entry/src/main/cpp/hq_bionic_shim.cpp",
        "entry/src/main/cpp/hq_ndk_bridge_stub.cpp",
        "entry/src/main/cpp/types/libhq_native_bridge/index.d.ts",
        "entry/src/main/cpp/types/libhq_native_bridge/oh-package.json5",
    ):
        assert (harmony / rel).is_file(), f"missing {rel}"

    cmake = (harmony / "entry/src/main/cpp/CMakeLists.txt").read_text(encoding="utf-8")
    assert "ohaudio" in cmake and "GLESv3" in cmake and "ace_ndk.z" in cmake

    # Verify non-native hybrid APK does NOT enable externalNativeOptions
    apk_java = tmp_path / "java_only.apk"
    with zipfile.ZipFile(apk_java, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("AndroidManifest.xml", axml)
        zf.writestr("classes.dex", dex1)
        zf.writestr("classes2.dex", dex2)
    out_java = tmp_path / "out-java"
    rep_java = convert_hybrid(apk_java, out_java, compute_hash=True)
    assert rep_java["native_lowlatency_bridge_enabled"] is False
    bp_java = json.loads((out_java / "harmony/entry/build-profile.json5").read_text(encoding="utf-8"))
    assert "externalNativeOptions" not in bp_java["buildOption"]
    assert not (out_java / "harmony/entry/src/main/ets/pages/NativeBridge.ets").exists()


def test_validate_hap_verifies_compiled_native_so_magic(tmp_path: Path):
    good_hap = tmp_path / "good.hap"
    with zipfile.ZipFile(good_hap, "w") as zf:
        zf.writestr("module.json", json.dumps({"app": {"bundleName": "org.hongqian.test"}}))
        zf.writestr("ets/modules.abc", b"PANDA\x00\x00\x00" + b"\x00" * 32)
        zf.writestr("libs/x86_64/libhq_native_bridge.so", b"\x7fELF" + b"\x00" * 64)
    meta = _validate_hap(good_hap, "org.hongqian.test")
    assert len(meta["compiled_native_libs"]) == 1
    assert meta["compiled_native_libs"][0]["abi"] == "x86_64"

    bad_hap = tmp_path / "bad.hap"
    with zipfile.ZipFile(bad_hap, "w") as zf:
        zf.writestr("module.json", json.dumps({"app": {"bundleName": "org.hongqian.test"}}))
        zf.writestr("ets/modules.abc", b"PANDA\x00\x00\x00" + b"\x00" * 32)
        zf.writestr("libs/x86_64/libhq_native_bridge.so", b"NOT_AN_ELF_FILE" * 8)
    with pytest.raises(ValueError, match="invalid ELF magic"):
        _validate_hap(bad_hap, "org.hongqian.test")
