"""Layered hybrid migration and NDK/ArkUI scaffolding engine for arbitrary APKs.

When an APK exceeds HongQian's strict deterministic subset (e.g., >100 MiB,
MultiDEX, AndroidX/Kotlin, background components, or JNI/C++ native libraries),
`convert_hybrid` runs streaming deep binary inspection (AXML Manifest, MultiDEX
class/API surface, ELF32/ELF64 .so analysis) and emits:
1. A compilable HarmonyOS Stage-Model ArkTS multi-page route & permission
   scaffold (`harmony/`) with an interactive on-device migration audit dashboard.
2. HarmonyOS NDK CMake + C++ bridge stubs (`entry/src/main/cpp/`) whenever ELF
   native libraries are detected.
3. Explicit, honest audit reports (`migration-audit.json`, `MIGRATION_AUDIT.md`,
   `report.json`) clearly stating `migration_mode: "hybrid_scaffold"` and
   `strict_equivalence_verified: false`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import zipfile
from typing import Any

from .codegen import generate_project
from .frontend import analyze_apk
from .inspection import inspect_apk, render_inspection
from .ndk_bridge import (
    render_bionic_shim_cpp,
    render_bionic_shim_h,
    render_cmake_lists,
    render_entry_build_profile,
    render_entry_oh_package,
    render_napi_types_dts,
    render_napi_types_oh_package,
    render_native_bridge_cpp,
    render_ohaudio_engine_cpp,
    render_ohaudio_engine_h,
)
from .runtime_contracts import (
    analyze_runtime_contracts,
    render_background_contract_ets,
    render_ipc_contract_ets,
    render_runtime_contracts_markdown,
)

# Android permission -> (HarmonyOS permission or None, grant_type, note)
# Only normal system_grant permissions are emitted into module.json5 by default
# so unsigned debug HAP compilation never fails on ACL/user_grant schema rules;
# user_grant and Android-only permissions are recorded transparently in the audit.
PERMISSION_MAP: dict[str, tuple[str | None, str, str]] = {
    "android.permission.INTERNET": ("ohos.permission.INTERNET", "system_grant", "Direct network permission mapping"),
    "android.permission.ACCESS_NETWORK_STATE": ("ohos.permission.GET_NETWORK_INFO", "system_grant", "Network state query"),
    "android.permission.ACCESS_WIFI_STATE": ("ohos.permission.GET_WIFI_INFO", "system_grant", "Wi-Fi state query"),
    "android.permission.VIBRATE": ("ohos.permission.VIBRATE", "system_grant", "Haptic feedback"),
    "android.permission.WAKE_LOCK": ("ohos.permission.RUNNING_LOCK", "system_grant", "Keep screen/CPU awake"),
    "android.permission.FOREGROUND_SERVICE": ("ohos.permission.KEEP_BACKGROUND_RUNNING", "system_grant", "Continuous background task"),
    "android.permission.BLUETOOTH": ("ohos.permission.ACCESS_BLUETOOTH", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.BLUETOOTH_CONNECT": ("ohos.permission.ACCESS_BLUETOOTH", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.CAMERA": ("ohos.permission.CAMERA", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.RECORD_AUDIO": ("ohos.permission.MICROPHONE", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.ACCESS_FINE_LOCATION": ("ohos.permission.LOCATION", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.ACCESS_COARSE_LOCATION": ("ohos.permission.APPROXIMATELY_LOCATION", "user_grant", "Requires user_grant reason & usedScene"),
    "android.permission.USE_BIOMETRIC": ("ohos.permission.ACCESS_BIOMETRIC", "system_grant", "Biometric authentication"),
    "android.permission.USE_FINGERPRINT": ("ohos.permission.ACCESS_BIOMETRIC", "system_grant", "Biometric authentication"),
    "android.permission.POST_NOTIFICATIONS": (None, "api_managed", "Use @kit.NotificationKit requestEnableNotification()"),
    "android.permission.RECEIVE_BOOT_COMPLETED": (None, "restricted_os_contract", "No direct third-party boot receiver in HarmonyOS"),
    "com.android.vending.BILLING": (None, "gms_replacement", "Migrate to @kit.IAPKit (Huawei IAP)"),
    "com.android.vending.CHECK_LICENSE": (None, "gms_replacement", "Replace Google Play Licensing with AGC / server check"),
    "com.google.android.c2dm.permission.RECEIVE": (None, "gms_replacement", "Migrate FCM push to @kit.PushKit"),
}

# Android DT_NEEDED -> HarmonyOS NDK CMake library link name (when direct/builtin)
CMAKE_NDK_LINKS: dict[str, str] = {
    "liblog.so": "hilog_ndk.z",
    "libz.so": "z",
    "libEGL.so": "EGL",
    "libGLESv2.so": "GLESv3",
    "libGLESv3.so": "GLESv3",
    "libvulkan.so": "vulkan",
    "libandroid.so": "ace_ndk.z rawfile.z native_window",
    "libOpenSLES.so": "ohaudio",
    "libaaudio.so": "ohaudio",
    "libjnigraphics.so": "image_ndk.z",
    "libmediandk.so": "native_media_codecbase",
}

DEFAULT_ICON_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">'
    '<rect width="256" height="256" rx="48" fill="#1d4ed8"/>'
    '<path d="M56 64h28v48h88V64h28v128h-28v-52H84v52H56z" fill="white"/></svg>'
)


def _ts_str(val: Any) -> str:
    return json.dumps(str(val or ""), ensure_ascii=False)


def _sanitize_page_id(name: str, used: set[str]) -> str:
    short = name.rsplit(".", 1)[-1] if "." in name else name
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", short).strip("_") or "Activity"
    if not cleaned[0].isalpha():
        cleaned = "A_" + cleaned
    base = cleaned[:40]
    cand = base
    n = 2
    while cand in used:
        cand = f"{base}_{n}"
        n += 1
    used.add(cand)
    return cand


def _extract_best_png_icon(apk_path: Path) -> tuple[bytes | None, str | None]:
    """Safely extract the highest-resolution non-9patch PNG icon (<= 2 MiB) if present."""
    try:
        with zipfile.ZipFile(apk_path) as zf:
            candidates = []
            for info in zf.infolist():
                low = info.filename.lower().replace("\\", "/")
                if info.is_dir() or info.file_size <= 0 or info.file_size > 2 * 1024 * 1024:
                    continue
                if not low.startswith("res/") or not low.endswith(".png") or low.endswith(".9.png"):
                    continue
                if any(tok in low for tok in ("ic_launcher", "app_icon", "/icon.png")):
                    score = (10 if "ic_launcher" in low else 5) + (3 if "xxxhdpi" in low or "xxhdpi" in low else 0)
                    candidates.append((score, info.file_size, info))
            candidates.sort(key=lambda x: (-x[0], -x[1]))
            for _, _, info in candidates[:5]:
                raw = zf.read(info)
                if raw[:8] == b"\x89PNG\r\n\x1a\n":
                    return raw, info.filename
    except (OSError, zipfile.BadZipFile, ValueError):
        pass
    return None, None


def _map_permissions(raw_perms: list[str]) -> tuple[list[dict[str, str]], list[dict[str, Any]]]:
    module_perms: list[dict[str, str]] = []
    seen_oh: set[str] = set()
    audit_perms: list[dict[str, Any]] = []
    for perm in raw_perms:
        if perm in PERMISSION_MAP:
            oh_perm, grant_type, note = PERMISSION_MAP[perm]
        else:
            oh_perm, grant_type, note = None, "unmapped_review_required", "Review manually against HarmonyOS permission catalog"
        emitted = False
        if oh_perm and grant_type == "system_grant" and oh_perm not in seen_oh:
            seen_oh.add(oh_perm)
            module_perms.append({"name": oh_perm})
            emitted = True
        audit_perms.append(
            {
                "android_permission": perm,
                "harmony_permission": oh_perm,
                "grant_type": grant_type,
                "emitted_in_module_json5": emitted,
                "note": note,
            }
        )
    return module_perms, audit_perms


def _render_cmake(package: str, elf_summary: dict[str, Any]) -> str:
    libs_to_link: list[str] = []
    for dep in elf_summary.get("ndk_dependency_matrix", []):
        mapped = CMAKE_NDK_LINKS.get(dep["android_lib"])
        if mapped:
            for token in mapped.split():
                if token not in libs_to_link:
                    libs_to_link.append(token)
    if "hilog_ndk.z" not in libs_to_link:
        libs_to_link.insert(0, "hilog_ndk.z")
    links_str = "\n    ".join(libs_to_link)
    return (
        "# Auto-generated HarmonyOS NDK CMake porting scaffold (HongQian Hybrid Engine)\n"
        f"# Source Android package: {package}\n"
        "# Note: Upstream C/C++ source files are NOT contained in the input APK and must\n"
        "# be supplied by the application owner to replace binary .so libraries.\n\n"
        "cmake_minimum_required(VERSION 3.16)\n"
        "project(hq_ndk_port_scaffold)\n\n"
        "set(CMAKE_CXX_STANDARD 17)\n"
        "add_library(hq_ndk_bridge SHARED hq_ndk_bridge_stub.cpp)\n\n"
        "target_link_libraries(hq_ndk_bridge PUBLIC\n"
        f"    {links_str}\n"
        ")\n"
    )


def _render_cpp_stub(package: str, elf_summary: dict[str, Any]) -> str:
    lines = [
        "// Auto-generated HarmonyOS NDK / NAPI bridge stub (HongQian Hybrid Engine).",
        f"// Source Android package: {package}",
        "// Detected native engines: " + (", ".join(elf_summary.get("detected_native_engines", [])) or "none"),
        "// This stub enumerates JNI exports discovered from the APK's ELF .so binaries.",
        "// Actual C/C++ implementation requires upstream source code.",
        "",
        "#include <stdint.h>",
        "",
        "extern \"C\" {",
        "",
        "int32_t hq_ndk_scaffold_status() {",
        "  return 0; // Stub placeholder; native engine not ported from binary .so",
        "}",
        "",
    ]
    for item in elf_summary.get("jni_exports_sample", [])[:30]:
        lines.append(
            f"// Android JNI: {item['java_class']}.{item['java_method']} (symbol: {item['symbol']})"
        )
    lines += ["", '} // extern "C"', ""]
    return "\n".join(lines)


def _render_ndk_plan(package: str, elf_summary: dict[str, Any]) -> str:
    lines = [
        f"# HarmonyOS NDK Porting Plan for `{package}`",
        "",
        "> Generated from ELF32/ELF64 binary inspection of APK `lib/*/*.so`. Binary `.so` files cannot be automatically recompiled without upstream C/C++ source.",
        "",
        f"- Total `.so` files: **{elf_summary['total_so_files']}** (`{elf_summary['abi_counts']}`)",
        f"- Detected native engines: {', '.join('`' + e + '`' for e in elf_summary['detected_native_engines']) or 'none'}",
        f"- Exported `Java_*` JNI hooks discovered: **{elf_summary['total_jni_exports']}**",
        "",
        "## Android `DT_NEEDED` -> HarmonyOS NDK Counterparts",
        "",
        "| Android Library | HarmonyOS NDK Target | Porting Level | Guidance |",
        "|---|---|---|---|",
    ]
    for dep in elf_summary.get("ndk_dependency_matrix", []):
        lines.append(
            f"| `{dep['android_lib']}` | {dep['harmony_ndk_target']} | `{dep['porting_level']}` | {dep['guidance']} |"
        )
    lines += [
        "",
        "## Sample Discovered `Java_*` JNI Hooks",
        "",
        "| Java Class | Native Method | ELF Symbol |",
        "|---|---|---|",
    ]
    for jni in elf_summary.get("jni_exports_sample", [])[:30]:
        lines.append(f"| `{jni['java_class']}` | `{jni['java_method']}` | `{jni['symbol']}` |")
    abi_hits = elf_summary.get("abi_symbol_hits", [])
    if abi_hits:
        lines += [
            "",
            f"## ELF `.dynsym` Undefined ABI Symbols (`{elf_summary.get('abi_symbol_hits_total', len(abi_hits))}` unique)",
            "",
            "| Category | Imported Symbol | HarmonyOS Target | Shim Status | Libraries |",
            "|---|---|---|---|---|",
        ]
        for hit in abi_hits[:45]:
            libs = ", ".join(hit.get("libraries", [])[:3])
            lines.append(
                f"| `{hit['category']}` | `{hit['symbol']}` | {hit['harmony_target']} | "
                f"`{hit['shim_capability']}` | {libs} |"
            )
    lines.append("")
    return "\n".join(lines)


def _render_audit_data_ets(
    manifest: dict[str, Any],
    dex_summary: dict[str, Any],
    elf_summary: dict[str, Any],
    contracts_report: dict[str, Any],
    routes: list[dict[str, Any]],
    audit_perms: list[dict[str, Any]],
    *,
    has_native_bridge: bool,
) -> str:
    lines = [
        "// Auto-generated Hybrid Scaffold & OS Runtime Contract audit data (strict ArkTS, no any/unknown).",
        "export interface HqRouteItem {",
        "  id: string;",
        "  url: string;",
        "  androidClass: string;",
        "  launchMode: string;",
        "  isLauncher: boolean;",
        "}",
        "",
        "export interface HqPairItem {",
        "  title: string;",
        "  detail: string;",
        "  level: string;",
        "}",
        "",
        f"export const HQ_HAS_NATIVE_BRIDGE: boolean = {'true' if has_native_bridge else 'false'};",
        f"export const HQ_APP_PKG: string = {_ts_str(manifest.get('package', 'unknown'))};",
        f"export const HQ_APP_VER: string = {_ts_str(str(manifest.get('version_name') or '') + ' (' + str(manifest.get('version_code') or '') + ')')};",
        f"export const HQ_SDK_INFO: string = {_ts_str('minSdk=' + str(manifest.get('min_sdk')) + ' targetSdk=' + str(manifest.get('target_sdk')) + ' GLES=' + str(manifest.get('gl_es_version') or 'none'))};",
        f"export const HQ_DEX_INFO: string = {_ts_str(str(dex_summary.get('dex_count', 0)) + ' DEX / ' + str(dex_summary.get('total_defined_classes', 0)) + ' classes (app ' + str(dex_summary.get('application_classes', 0)) + ', libs ' + str(dex_summary.get('library_classes', 0)) + ')')};",
        f"export const HQ_NATIVE_INFO: string = {_ts_str(str(elf_summary.get('total_so_files', 0)) + ' .so / ' + str(elf_summary.get('total_jni_exports', 0)) + ' JNI / ' + str(elf_summary.get('abi_symbol_hits_total', 0)) + ' ABI symbols / ' + (', '.join(elf_summary.get('detected_native_engines', [])) or 'none'))};",
        f"export const HQ_COMP_INFO: string = {_ts_str(str(len(manifest.get('activities', []))) + ' Activities, ' + str(len(manifest.get('services', []))) + ' Services, ' + str(len(manifest.get('receivers', []))) + ' Receivers, ' + str(len(manifest.get('providers', []))) + ' Providers')};",
        "",
        "export const HQ_ROUTES: HqRouteItem[] = [",
    ]
    for r in routes:
        lines.append(
            "  { id: " + _ts_str(r["id"])
            + ", url: " + _ts_str(r["url"])
            + ", androidClass: " + _ts_str(r["android_class"])
            + ", launchMode: " + _ts_str(r["launch_mode"])
            + ", isLauncher: " + ("true" if r["is_launcher"] else "false")
            + " },"
        )
    lines += ["];", "", "export const HQ_PERMS: HqPairItem[] = ["]
    for p in audit_perms[:40]:
        target = p["harmony_permission"] or "Manual/Kit replacement"
        lines.append(
            "  { title: " + _ts_str(p["android_permission"])
            + ", detail: " + _ts_str(f"{target} — {p['note']}")
            + ", level: " + _ts_str(p["grant_type"])
            + " },"
        )
    lines += ["];", "", "export const HQ_CONTRACTS: HqPairItem[] = ["]
    for c in contracts_report.get("contracts", []):
        sigs = "; ".join(c.get("detected_signals", [])[:2])
        lines.append(
            "  { title: " + _ts_str(f"{c['title_zh']} ({c['title']})")
            + ", detail: " + _ts_str(f"{sigs} | -> {c['harmony_replacement']}")
            + ", level: " + _ts_str(c["severity"])
            + " },"
        )
    lines += ["];", "", "export const HQ_APIS: HqPairItem[] = ["]
    for api in dex_summary.get("api_surface", [])[:30]:
        lines.append(
            "  { title: " + _ts_str(f"{api['android_api']} ({api['referenced_types']} types)")
            + ", detail: " + _ts_str(api["harmony_counterpart"])
            + ", level: " + _ts_str(api["porting_level"])
            + " },"
        )
    lines += ["];", "", "export const HQ_NDK: HqPairItem[] = ["]
    for dep in elf_summary.get("ndk_dependency_matrix", [])[:30]:
        lines.append(
            "  { title: " + _ts_str(dep["android_lib"])
            + ", detail: " + _ts_str(f"{dep['harmony_ndk_target']} — {dep['guidance']}")
            + ", level: " + _ts_str(dep["porting_level"])
            + " },"
        )
    lines += ["];", "", "export const HQ_ABI_SYMBOLS: HqPairItem[] = ["]
    for hit in elf_summary.get("abi_symbol_hits", [])[:35]:
        libs = ", ".join(hit.get("libraries", [])[:2])
        lines.append(
            "  { title: " + _ts_str(f"{hit['symbol']} ({libs})")
            + ", detail: " + _ts_str(f"{hit['harmony_target']} — {hit['note']}")
            + ", level: " + _ts_str(f"{hit['category']} / {hit['shim_capability']}")
            + " },"
        )
    lines += ["];", ""]
    return "\n".join(lines)


def _render_native_bridge_page_ets() -> str:
    return """// Auto-generated HarmonyOS Native Zero-IPC Bridge & Latency Probe Page.
// Executes real compiled C++17 NDK (libhq_native_bridge.so):
//   - OH_NativeXComponent + EGL 1.4 + OpenGL ES 3.0 direct surface rendering
//   - Direct C++ native touch/mouse dispatch (zero container IPC)
//   - OHAudio AUDIOSTREAM_LATENCY_MODE_FAST lock-free PCM ping
//   - Compiled Bionic -> musl / HarmonyOS NDK ABI shim telemetry
import hqNative, { NativeMetricsSnapshot } from 'libhq_native_bridge.so';

@Entry
@Component
struct NativeBridge {
  @State private metrics: NativeMetricsSnapshot = hqNative.getNativeMetrics();
  @State private statusMsg: string = 'Tap or drag the GLES 3.0 XComponent surface below to measure direct C++ latency';
  private timerId: number = -1;

  private refresh(): void {
    this.metrics = hqNative.getNativeMetrics();
  }

  aboutToAppear(): void {
    this.refresh();
    this.timerId = setInterval(() => {
      this.refresh();
    }, 350);
  }

  aboutToDisappear(): void {
    if (this.timerId !== -1) {
      clearInterval(this.timerId);
      this.timerId = -1;
    }
  }

  private fmtMs(us: number): string {
    return (us / 1000).toFixed(2) + ' ms (' + String(us) + ' us)';
  }

  build() {
    Column({ space: 10 }) {
      Row({ space: 8 }) {
        Button('< Back')
          .id('btn_back_native')
          .height(34)
          .fontSize(12)
          .onClick(() => {
            this.getUIContext().getRouter().back();
          })
        Text('Native Zero-IPC NDK Bridge')
          .id('native_bridge_title')
          .fontSize(17)
          .fontWeight(FontWeight.Bold)
          .layoutWeight(1)
      }.width('100%')

      Text('Compiled C++17 libhq_native_bridge.so | OH_NativeXComponent + GLES3 + OHAudio FAST')
        .id('native_bridge_subtitle')
        .fontSize(11)
        .fontColor('#0f766e')
        .width('100%')

      XComponent({
        id: 'hq_native_xcomponent',
        type: XComponentType.SURFACE,
        libraryname: 'hq_native_bridge'
      })
        .id('native_xcomponent_surface')
        .width('100%')
        .height(185)
        .borderRadius(12)

      Row({ space: 8 }) {
        Button('OHAudio FAST Ping')
          .id('btn_audio_ping')
          .layoutWeight(1)
          .height(38)
          .fontSize(12)
          .backgroundColor('#0f766e')
          .onClick(() => {
            hqNative.triggerAudioPing(880);
            this.statusMsg = 'Dispatched lock-free 880 Hz OHAudio FAST ping via NAPI';
            this.refresh();
          })
        Button('Refresh')
          .id('btn_refresh_metrics')
          .height(38)
          .fontSize(12)
          .onClick(() => {
            this.refresh();
          })
        Button('Reset')
          .id('btn_reset_metrics')
          .height(38)
          .fontSize(12)
          .backgroundColor('#475569')
          .onClick(() => {
            hqNative.resetNativeMetrics();
            this.statusMsg = 'Latency histogram reset';
            this.refresh();
          })
      }.width('100%')

      Text(this.statusMsg)
        .id('native_status_msg')
        .fontSize(11)
        .fontColor('#334155')
        .width('100%')

      Scroll() {
        Column({ space: 8 }) {
          Column({ space: 4 }) {
            Text('Runtime ABI & Compiled Shim Proof').fontSize(13).fontWeight(FontWeight.Medium).width('100%')
            Text('ABI Arch: ' + this.metrics.abiArch + ' | Native TID: ' + String(this.metrics.nativeTid))
              .id('metric_abi')
              .fontSize(12)
              .width('100%')
            Text('GLES Renderer: ' + this.metrics.glRenderer)
              .id('metric_gl_renderer')
              .fontSize(12)
              .fontColor('#0f766e')
              .width('100%')
            Text('Surface: ' + (this.metrics.surfaceReady ? 'READY' : 'INIT') + ' (' + String(this.metrics.surfaceWidth) + 'x' + String(this.metrics.surfaceHeight) + ') | EGL: ' + (this.metrics.eglReady ? 'ACTIVE' : 'FALLBACK') + ' | Frames: ' + String(this.metrics.frameCount))
              .id('metric_surface')
              .fontSize(12)
              .width('100%')
            Text('Bionic/NDK Shim: ' + String(this.metrics.compiledShimAdapters) + ' compiled C++ adapters | ' + String(this.metrics.detectedAbiSymbols) + ' ELF .dynsym ABI symbols audited')
              .id('metric_shim')
              .fontSize(12)
              .width('100%')
          }.width('100%').padding(10).backgroundColor('#f0fdf4').borderRadius(8)

          Column({ space: 4 }) {
            Text('Zero-IPC Touch -> GLES 3.0 Render Latency').fontSize(13).fontWeight(FontWeight.Medium).width('100%')
            Text('Direct Native Touches: ' + String(this.metrics.touchCount))
              .id('metric_touch_count')
              .fontSize(12)
              .fontWeight(FontWeight.Bold)
              .width('100%')
            Text('Last: ' + this.fmtMs(this.metrics.lastTouchToRenderUs) + ' | P50: ' + this.fmtMs(this.metrics.p50TouchToRenderUs))
              .id('metric_touch_p50')
              .fontSize(12)
              .width('100%')
            Text('P95: ' + this.fmtMs(this.metrics.p95TouchToRenderUs) + ' | Max: ' + this.fmtMs(this.metrics.maxTouchToRenderUs))
              .id('metric_touch_p95')
              .fontSize(12)
              .width('100%')
          }.width('100%').padding(10).backgroundColor('#eff6ff').borderRadius(8)

          Column({ space: 4 }) {
            Text('OHAudio Low-Latency Engine (libohaudio.so)').fontSize(13).fontWeight(FontWeight.Medium).width('100%')
            Text('Stream: ' + (this.metrics.audioActive ? 'RUNNING (48kHz S16LE)' : 'IDLE') + ' | Mode: ' + (this.metrics.audioFastPath ? 'FAST' : 'NORMAL (requested FAST)'))
              .id('metric_audio_state')
              .fontSize(12)
              .width('100%')
            Text('PCM Callbacks: ' + String(this.metrics.audioCallbackCount) + ' | Last Ping Dispatch: ' + this.fmtMs(this.metrics.audioLatencyUs))
              .id('metric_audio_latency')
              .fontSize(12)
              .width('100%')
          }.width('100%').padding(10).backgroundColor('#fefce8').borderRadius(8)
        }.width('100%')
      }.layoutWeight(1).width('100%')
    }.padding(16).width('100%').height('100%')
  }
}
"""


def _render_index_ets() -> str:
    return """// Generated by HongQian Hybrid Scaffold & OS Runtime Contract Engine.
// Explicitly a layered scaffold + real compiled NDK low-latency bridge; NOT functional equivalence.
import {
  HQ_HAS_NATIVE_BRIDGE,
  HQ_APP_PKG,
  HQ_APP_VER,
  HQ_SDK_INFO,
  HQ_DEX_INFO,
  HQ_NATIVE_INFO,
  HQ_COMP_INFO,
  HQ_ROUTES,
  HQ_PERMS,
  HQ_CONTRACTS,
  HQ_APIS,
  HQ_NDK,
  HQ_ABI_SYMBOLS,
  HqRouteItem,
  HqPairItem,
} from './HqAuditData';
import { describeBackgroundMigrationCount, HQ_BG_CONTRACT_SUMMARY } from '../contracts/BackgroundContractBridge';
import { HQ_IPC_MAPPINGS } from '../contracts/IpcWantContractBridge';

@Entry
@Component
struct Index {
  @State private tab: number = 0;

  build() {
    Column({ space: 8 }) {
      Text('HongQian OS Contract & NDK Bridge').id('hq_title').fontSize(19).fontWeight(FontWeight.Bold)
      Text(HQ_APP_PKG + ' ' + HQ_APP_VER).id('hq_pkg').fontSize(13).fontColor('#334155')
      Text('Mode: hybrid_scaffold (strict equivalence NOT verified)').id('hq_scope').fontSize(11).fontColor('#b45309')

      if (HQ_HAS_NATIVE_BRIDGE) {
        Button('Open Native C++ XComponent + OHAudio Probe')
          .id('btn_open_native')
          .width('100%')
          .height(40)
          .fontSize(13)
          .backgroundColor('#0f766e')
          .onClick(() => {
            this.getUIContext().getRouter().pushUrl({ url: 'pages/NativeBridge' });
          })
      }

      Row({ space: 4 }) {
        Button('Overview').id('tab_overview').layoutWeight(1).height(34).fontSize(11).padding(2).onClick(() => { this.tab = 0; })
        Button('Contracts').id('tab_contracts').layoutWeight(1).height(34).fontSize(11).padding(2).onClick(() => { this.tab = 4; })
        Button('Routes').id('tab_routes').layoutWeight(1).height(34).fontSize(11).padding(2).onClick(() => { this.tab = 1; })
        Button('APIs').id('tab_apis').layoutWeight(1).height(34).fontSize(11).padding(2).onClick(() => { this.tab = 2; })
        Button('NDK').id('tab_ndk').layoutWeight(1).height(34).fontSize(11).padding(2).onClick(() => { this.tab = 3; })
      }.width('100%')

      Scroll() {
        Column({ space: 8 }) {
          if (this.tab === 0) {
            Text('SDK: ' + HQ_SDK_INFO).id('info_sdk').fontSize(12).width('100%')
            Text('Components: ' + HQ_COMP_INFO).id('info_comp').fontSize(12).width('100%')
            Text('DEX: ' + HQ_DEX_INFO).id('info_dex').fontSize(12).width('100%')
            Text('Native ELF: ' + HQ_NATIVE_INFO).id('info_ndk').fontSize(12).width('100%')
            Text('OS Contracts: ' + describeBackgroundMigrationCount() + ' | IPC mappings: ' + String(HQ_IPC_MAPPINGS.length))
              .id('info_contracts')
              .fontSize(12)
              .fontColor('#0f766e')
              .width('100%')
            Text('Mapped Permissions (' + String(HQ_PERMS.length) + ')').fontSize(14).fontWeight(FontWeight.Medium).width('100%')
            ForEach(HQ_PERMS, (item: HqPairItem, idx: number) => {
              Column({ space: 2 }) {
                Text(item.title + ' [' + item.level + ']').fontSize(12).fontWeight(FontWeight.Medium).width('100%')
                Text(item.detail).fontSize(11).fontColor('#475569').width('100%')
              }.width('100%').padding(8).backgroundColor('#f1f5f9').borderRadius(8)
            }, (item: HqPairItem, idx: number) => 'p_' + String(idx) + '_' + item.title)
          } else if (this.tab === 4) {
            Text('OS Runtime Contract Divergences (' + String(HQ_CONTRACTS.length) + ')').id('contracts_header').fontSize(14).fontWeight(FontWeight.Medium).width('100%')
            Text(HQ_BG_CONTRACT_SUMMARY).fontSize(11).fontColor('#b45309').width('100%')
            ForEach(HQ_CONTRACTS, (item: HqPairItem, idx: number) => {
              Column({ space: 2 }) {
                Text(item.title + ' [' + item.level + ']').fontSize(12).fontWeight(FontWeight.Medium).width('100%')
                Text(item.detail).fontSize(11).fontColor('#334155').width('100%')
              }.width('100%').padding(8).backgroundColor('#fff7ed').borderRadius(8)
            }, (item: HqPairItem, idx: number) => 'c_' + String(idx) + '_' + item.title)
          } else if (this.tab === 1) {
            Text('Migrated Activity Routes (' + String(HQ_ROUTES.length) + ')').fontSize(14).fontWeight(FontWeight.Medium).width('100%')
            ForEach(HQ_ROUTES, (item: HqRouteItem, idx: number) => {
              Button((item.isLauncher ? '[Entry] ' : '') + item.id + ' (' + item.launchMode + ')')
                .id('route_' + item.id)
                .width('100%')
                .height(40)
                .onClick(() => {
                  if (!item.isLauncher) {
                    this.getUIContext().getRouter().pushUrl({ url: item.url });
                  }
                })
            }, (item: HqRouteItem, idx: number) => 'r_' + String(idx) + '_' + item.id)
          } else if (this.tab === 2) {
            Text('Android -> HarmonyOS Kit API Surface').fontSize(14).fontWeight(FontWeight.Medium).width('100%')
            ForEach(HQ_APIS, (item: HqPairItem, idx: number) => {
              Column({ space: 2 }) {
                Text(item.title + ' [' + item.level + ']').fontSize(12).fontWeight(FontWeight.Medium).width('100%')
                Text('-> ' + item.detail).fontSize(11).fontColor('#0f766e').width('100%')
              }.width('100%').padding(8).backgroundColor('#f8fafc').borderRadius(8)
            }, (item: HqPairItem, idx: number) => 'a_' + String(idx) + '_' + item.title)
          } else {
            Text('ELF DT_NEEDED -> HarmonyOS NDK Matrix').fontSize(14).fontWeight(FontWeight.Medium).width('100%')
            ForEach(HQ_NDK, (item: HqPairItem, idx: number) => {
              Column({ space: 2 }) {
                Text(item.title + ' [' + item.level + ']').fontSize(12).fontWeight(FontWeight.Medium).width('100%')
                Text('-> ' + item.detail).fontSize(11).fontColor('#1d4ed8').width('100%')
              }.width('100%').padding(8).backgroundColor('#eff6ff').borderRadius(8)
            }, (item: HqPairItem, idx: number) => 'n_' + String(idx) + '_' + item.title)

            if (HQ_ABI_SYMBOLS.length > 0) {
              Text('ELF .dynsym Undefined Bionic/NDK Symbols (' + String(HQ_ABI_SYMBOLS.length) + ' shown)')
                .id('abi_symbols_header')
                .fontSize(14)
                .fontWeight(FontWeight.Medium)
                .width('100%')
              ForEach(HQ_ABI_SYMBOLS, (item: HqPairItem, idx: number) => {
                Column({ space: 2 }) {
                  Text(item.title + ' [' + item.level + ']').fontSize(11).fontWeight(FontWeight.Medium).width('100%')
                  Text('-> ' + item.detail).fontSize(10).fontColor('#0f766e').width('100%')
                }.width('100%').padding(8).backgroundColor('#f0fdf4').borderRadius(8)
              }, (item: HqPairItem, idx: number) => 's_' + String(idx) + '_' + item.title)
            }
          }
        }.width('100%')
      }.layoutWeight(1).width('100%')
    }.padding(16).width('100%').height('100%')
  }
}
"""


def _render_secondary_page_ets(route: dict[str, Any]) -> str:
    struct_name = "Page_" + route["id"]
    actions = ", ".join(route.get("actions", [])) or "none"
    return (
        "// Auto-generated Activity route stub (HongQian Hybrid Scaffold Engine).\n"
        "@Entry\n"
        "@Component\n"
        f"struct {struct_name} {{\n"
        "  build() {\n"
        "    Column({ space: 12 }) {\n"
        f"      Text({_ts_str(route['id'])}).id('activity_title').fontSize(20).fontWeight(FontWeight.Bold)\n"
        f"      Text({_ts_str('Android Activity: ' + route['android_class'])}).id('android_class').fontSize(13).width('100%')\n"
        f"      Text({_ts_str('launchMode: ' + route['launch_mode'] + ' | exported: ' + str(route.get('exported')))}).id('activity_meta').fontSize(13).width('100%')\n"
        f"      Text({_ts_str('Intent actions: ' + actions)}).id('activity_actions').fontSize(12).fontColor('#475569').width('100%')\n"
        "      Text('Status: Activity route stub generated; original UI/business logic requires migration.').id('stub_notice').fontSize(12).fontColor('#b45309').width('100%')\n"
        "      Button('Back to Overview').id('btn_back').width('100%').onClick(() => { this.getUIContext().getRouter().back(); })\n"
        "    }.padding(24).width('100%').height('100%')\n"
        "  }\n"
        "}\n"
    )


def convert_hybrid(
    apk_path: str | Path,
    output_dir: str | Path,
    *,
    sdk_version: str = "6.0.0(20)",
    jadx: str | None = None,
    compute_hash: bool = True,
) -> dict[str, Any]:
    """Run comprehensive layered migration: strict when possible, hybrid scaffold otherwise."""
    apk = Path(apk_path).resolve()
    dest = Path(output_dir)
    if dest.exists() and any(dest.iterdir()):
        raise FileExistsError("Output directory is not empty; choose a new directory")
    if not isinstance(sdk_version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:\([0-9]+\))?", sdk_version):
        raise ValueError("Expected minimum SDK version such as 6.0.0(20) or 26.0.0")

    deep = inspect_apk(apk, deep=True, compute_hash=compute_hash)
    assessment = deep.get("porting_assessment") or {}
    # If eligible for strict verified mode and <= 100 MiB, attempt strict first!
    if assessment.get("recommended_mode") == "strict" and apk.stat().st_size <= 100 * 1024 * 1024:
        ir = analyze_apk(apk, jadx)
        if ir.get("status") == "supported":
            dest.mkdir(parents=True, exist_ok=True)
            generate_project(ir, dest / "harmony", sdk_version)
            report = {
                "input_apk": str(apk),
                "source_apk_sha256": ir["source"]["sha256"],
                "migration_mode": "strict_verified",
                "apk_analysis": "supported",
                "strict_equivalence_verified": False,
                "native_project_generated": True,
                "harmony_build": "not_run",
                "signing": "not_run",
                "installation": "not_run",
                "android_device_behavior": "not_run",
                "harmony_device_behavior": "not_run",
                "harmony_emulator_behavior": "not_run",
                "device_behavior_comparison": "not_run",
                "diagnostics": ir["diagnostics"],
            }
            (dest / "migration-ir.json").write_text(json.dumps(ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            (dest / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return report

    # Otherwise generate a comprehensive, compilable Hybrid Stage-Model scaffold!
    if any(
        d["code"] in {"INVALID_APK_ARCHIVE", "UNSAFE_APK_PATH", "DUPLICATE_ZIP_PATH", "ENCRYPTED_ZIP_ENTRY", "MISSING_MANIFEST"}
        for d in deep["diagnostics"]
    ):
        raise ValueError("APK failed structural integrity checks; cannot generate hybrid scaffold")

    dest.mkdir(parents=True, exist_ok=True)
    harmony = dest / "harmony"
    harmony.mkdir(parents=True, exist_ok=True)

    manifest = deep.get("manifest") if isinstance(deep.get("manifest"), dict) else {}
    dex_summary = deep.get("dex_analysis") if isinstance(deep.get("dex_analysis"), dict) else {}
    elf_summary = deep.get("elf_analysis") if isinstance(deep.get("elf_analysis"), dict) else {
        "total_so_files": 0,
        "abi_counts": {},
        "detected_native_engines": [],
        "total_jni_exports": 0,
        "jni_exports_sample": [],
        "ndk_dependency_matrix": [],
        "libraries": [],
    }

    real_sha = deep["source"].get("sha256")
    bundle_seed = real_sha or hashlib.sha256(
        f"{apk.name}:{apk.stat().st_size}:{manifest.get('package', '')}".encode("utf-8")
    ).hexdigest()
    bundle = "org.hongqian.hybrid.p" + bundle_seed[:12].lower()

    # Build routes (launcher first as Index, then up to 15 secondary Activities)
    activities = manifest.get("activities", [])
    launchers = [a for a in activities if a.get("is_launcher")]
    others = [a for a in activities if not a.get("is_launcher")]
    ordered = (launchers[:1] + [a for a in launchers[1:]] + others)[:16]

    used_ids: set[str] = set()
    routes: list[dict[str, Any]] = []
    main_pages: list[str] = ["pages/Index"]
    secondary_files: dict[str, str] = {}

    if not ordered:
        routes.append(
            {
                "id": "MainEntry",
                "url": "pages/Index",
                "android_class": manifest.get("package", "unknown") + ".MainActivity",
                "launch_mode": "standard",
                "exported": True,
                "is_launcher": True,
                "actions": [],
            }
        )
    else:
        for idx, act in enumerate(ordered):
            rid = _sanitize_page_id(act.get("name", f"Activity{idx}"), used_ids)
            is_entry = idx == 0
            url = "pages/Index" if is_entry else f"pages/Page_{rid}"
            entry = {
                "id": rid,
                "url": url,
                "android_class": act.get("name", ""),
                "launch_mode": act.get("launch_mode", "standard"),
                "exported": act.get("exported"),
                "is_launcher": is_entry,
                "actions": act.get("actions", []),
            }
            routes.append(entry)
            if not is_entry:
                main_pages.append(url)
                secondary_files[f"entry/src/main/ets/{url}.ets"] = _render_secondary_page_ets(entry)

    module_perms, audit_perms = _map_permissions(manifest.get("permissions", []))
    contracts_report = analyze_runtime_contracts(manifest, dex_summary, elf_summary, audit_perms)
    enable_native = elf_summary.get("total_so_files", 0) > 0
    if enable_native:
        main_pages.append("pages/NativeBridge")

    def write(path: str, data: Any) -> None:
        p = harmony / path
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        elif isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    icon_png, icon_source = _extract_best_png_icon(apk)
    icon_rel = "resources/base/media/app_icon.png" if icon_png else "resources/base/media/app_icon.svg"
    icon_payload: Any = icon_png if icon_png else DEFAULT_ICON_SVG

    pkg_label = (manifest.get("package") or apk.stem)[:48]
    write(
        "AppScope/app.json5",
        {
            "app": {
                "bundleName": bundle,
                "vendor": "HongQian",
                "versionCode": 1000000,
                "versionName": "0.1.0",
                "icon": "$media:app_icon",
                "label": "$string:app_name",
            }
        },
    )
    write("AppScope/" + icon_rel, icon_payload)
    write("AppScope/resources/base/element/string.json", {"string": [{"name": "app_name", "value": f"HQ:{pkg_label}"}]})
    write(
        "build-profile.json5",
        {
            "app": {
                "signingConfigs": [],
                "products": [{"name": "default", "compatibleSdkVersion": sdk_version, "runtimeOS": "HarmonyOS"}],
                "buildModeSet": [{"name": "debug"}, {"name": "release"}],
            },
            "modules": [{"name": "entry", "srcPath": "./entry", "targets": [{"name": "default", "applyToProducts": ["default"]}]}],
        },
    )
    write(
        "oh-package.json5",
        {
            "modelVersion": "6.0.0",
            "name": "hongqian-hybrid-scaffold",
            "version": "0.1.0",
            "description": "HongQian hybrid migration scaffold (manifest, routes, permissions, NDK porting stubs); NOT functional equivalence",
            "dependencies": {},
            "devDependencies": {},
        },
    )
    write(
        "hvigor/hvigor-config.json5",
        {
            "modelVersion": "6.0.0",
            "dependencies": {},
            "execution": {"analyze": "normal", "daemon": True, "incremental": True, "parallel": True, "typeCheck": False},
            "logging": {"level": "info"},
        },
    )
    write("hvigorfile.ts", "import { appTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: appTasks, plugins: [] };\n")
    write("entry/hvigorfile.ts", "import { hapTasks } from '@ohos/hvigor-ohos-plugin';\nexport default { system: hapTasks, plugins: [] };\n")
    write("entry/build-profile.json5", render_entry_build_profile(enable_native=enable_native))
    write("entry/oh-package.json5", render_entry_oh_package(enable_native=enable_native))

    module_obj: dict[str, Any] = {
        "name": "entry",
        "type": "entry",
        "description": "$string:module_desc",
        "mainElement": "EntryAbility",
        "deviceTypes": ["phone", "tablet"],
        "deliveryWithInstall": True,
        "installationFree": False,
        "pages": "$profile:main_pages",
        "abilities": [
            {
                "name": "EntryAbility",
                "srcEntry": "./ets/entryability/EntryAbility.ets",
                "description": "$string:module_desc",
                "icon": "$media:app_icon",
                "label": "$string:app_name",
                "startWindowIcon": "$media:app_icon",
                "startWindowBackground": "$color:start_window_background",
                "exported": True,
                "skills": [{"entities": ["entity.system.home"], "actions": ["ohos.want.action.home"]}],
            }
        ],
    }
    if module_perms:
        module_obj["requestPermissions"] = module_perms
    write("entry/src/main/module.json5", {"module": module_obj})
    write("entry/src/main/" + icon_rel, icon_payload)
    write(
        "entry/src/main/resources/base/element/string.json",
        {
            "string": [
                {"name": "app_name", "value": f"HQ:{pkg_label}"},
                {"name": "module_desc", "value": "HongQian hybrid migration scaffold (unverified)"},
            ]
        },
    )
    write("entry/src/main/resources/base/element/color.json", {"color": [{"name": "start_window_background", "value": "#FFFFFF"}]})
    write("entry/src/main/resources/base/profile/main_pages.json", {"src": main_pages})
    write(
        "entry/src/main/ets/entryability/EntryAbility.ets",
        (
            "import { UIAbility } from '@kit.AbilityKit';\n"
            "import { window } from '@kit.ArkUI';\n\n"
            "export default class EntryAbility extends UIAbility {\n"
            "  onWindowStageCreate(windowStage: window.WindowStage): void {\n"
            "    windowStage.loadContent('pages/Index');\n"
            "  }\n"
            "}\n"
        ),
    )
    write(
        "entry/src/main/ets/contracts/BackgroundContractBridge.ets",
        render_background_contract_ets(manifest, contracts_report),
    )
    write(
        "entry/src/main/ets/contracts/IpcWantContractBridge.ets",
        render_ipc_contract_ets(manifest, contracts_report),
    )
    write(
        "entry/src/main/ets/pages/HqAuditData.ets",
        _render_audit_data_ets(
            manifest,
            dex_summary,
            elf_summary,
            contracts_report,
            routes,
            audit_perms,
            has_native_bridge=enable_native,
        ),
    )
    write("entry/src/main/ets/pages/Index.ets", _render_index_ets())
    if enable_native:
        write("entry/src/main/ets/pages/NativeBridge.ets", _render_native_bridge_page_ets())
    for rel, code in secondary_files.items():
        write(rel, code)

    ndk_files_generated: list[str] = []
    if enable_native:
        pkg_name = manifest.get("package", "unknown")
        write("entry/src/main/cpp/CMakeLists.txt", render_cmake_lists(pkg_name, elf_summary))
        write("entry/src/main/cpp/hq_native_bridge.cpp", render_native_bridge_cpp(pkg_name))
        write("entry/src/main/cpp/hq_ohaudio_engine.h", render_ohaudio_engine_h())
        write("entry/src/main/cpp/hq_ohaudio_engine.cpp", render_ohaudio_engine_cpp())
        write("entry/src/main/cpp/hq_bionic_shim.h", render_bionic_shim_h())
        write("entry/src/main/cpp/hq_bionic_shim.cpp", render_bionic_shim_cpp(pkg_name, elf_summary))
        write("entry/src/main/cpp/hq_ndk_bridge_stub.cpp", _render_cpp_stub(pkg_name, elf_summary))
        write("entry/src/main/cpp/types/libhq_native_bridge/index.d.ts", render_napi_types_dts())
        write("entry/src/main/cpp/types/libhq_native_bridge/oh-package.json5", render_napi_types_oh_package())
        write("entry/src/main/cpp/NDK_PORTING_PLAN.md", _render_ndk_plan(pkg_name, elf_summary))
        ndk_files_generated = [
            "entry/src/main/cpp/CMakeLists.txt",
            "entry/src/main/cpp/hq_native_bridge.cpp",
            "entry/src/main/cpp/hq_ohaudio_engine.h",
            "entry/src/main/cpp/hq_ohaudio_engine.cpp",
            "entry/src/main/cpp/hq_bionic_shim.h",
            "entry/src/main/cpp/hq_bionic_shim.cpp",
            "entry/src/main/cpp/hq_ndk_bridge_stub.cpp",
            "entry/src/main/cpp/types/libhq_native_bridge/index.d.ts",
            "entry/src/main/cpp/types/libhq_native_bridge/oh-package.json5",
            "entry/src/main/cpp/NDK_PORTING_PLAN.md",
        ]

    contracts_md = render_runtime_contracts_markdown(contracts_report)
    write("runtime-contracts.json", contracts_report)
    write("RUNTIME_CONTRACTS.md", contracts_md)

    audit_payload = {
        "schema_version": "0.3",
        "migration_mode": "hybrid_scaffold",
        "strict_equivalence_verified": False,
        "native_code_ported": False if enable_native else None,
        "native_lowlatency_bridge_enabled": enable_native,
        "bundle_name": bundle,
        "icon_extracted_from": icon_source,
        "routes_generated": routes,
        "permissions_mapping": audit_perms,
        "runtime_contracts": contracts_report,
        "ndk_scaffold_files": ndk_files_generated,
        "deep_inspection": deep,
    }
    write("migration-audit.json", audit_payload)
    audit_md = render_inspection(deep)
    write("MIGRATION_AUDIT.md", audit_md)
    write(
        "MIGRATION_STATUS.json",
        {
            "source_apk_sha256": real_sha,
            "source_apk_sha256_status": "computed" if real_sha else deep["source"].get("sha256_status", "skipped"),
            "migration_mode": "hybrid_scaffold",
            "strict_equivalence_verified": False,
            "native_project_generated": True,
            "native_lowlatency_bridge_enabled": enable_native,
            "harmony_build": "not_run",
            "signing": "not_run",
            "installation": "not_run",
            "harmony_emulator_behavior": "not_run",
            "harmony_device_behavior": "not_run",
            "device_behavior_comparison": "not_run",
            "sdk_version_requested": sdk_version,
        },
    )

    diagnostics = list(deep["diagnostics"]) + [
        {
            "severity": "warning",
            "code": "HYBRID_SCAFFOLD_NOT_EQUIVALENT",
            "message": (
                f"Generated compilable HarmonyOS hybrid scaffold ({len(routes)} Activity routes, "
                f"{len(module_perms)} auto-mapped system permissions, {len(contracts_report['contracts'])} OS runtime contract audits, "
                f"{len(ndk_files_generated)} NDK bridge files). "
                "Original complex UI, background services, and binary .so engines are NOT functionally migrated."
            ),
        }
    ]
    report = {
        "input_apk": str(apk),
        "source_apk_sha256": real_sha,
        "source_apk_sha256_status": "computed" if real_sha else deep["source"].get("sha256_status", "skipped"),
        "migration_mode": "hybrid_scaffold",
        "apk_analysis": "hybrid_scaffold",
        "strict_equivalence_verified": False,
        "native_project_generated": True,
        "native_lowlatency_bridge_enabled": enable_native,
        "bundle_name": bundle,
        "routes_generated": len(routes),
        "permissions_mapped": len(module_perms),
        "runtime_contract_domains": len(contracts_report["contracts"]),
        "runtime_contract_severity": contracts_report["severity_counts"],
        "abi_symbol_hits_total": elf_summary.get("abi_symbol_hits_total", 0),
        "bionic_symbol_hits_total": len(elf_summary.get("bionic_vs_musl_symbols", [])),
        "ndk_scaffold_generated": bool(ndk_files_generated),
        "harmony_build": "not_run",
        "signing": "not_run",
        "installation": "not_run",
        "android_device_behavior": "not_run",
        "harmony_device_behavior": "not_run",
        "harmony_emulator_behavior": "not_run",
        "device_behavior_comparison": "not_run",
        "porting_assessment": assessment,
        "diagnostics": diagnostics,
    }
    (dest / "runtime-contracts.json").write_text(json.dumps(contracts_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / "RUNTIME_CONTRACTS.md").write_text(contracts_md, encoding="utf-8")
    (dest / "migration-audit.json").write_text(json.dumps(audit_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / "MIGRATION_AUDIT.md").write_text(audit_md, encoding="utf-8")
    (dest / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rep_lines = [
        "# APK Hybrid Migration Report",
        "",
        f"APK: `{apk}`",
        f"Mode: **`hybrid_scaffold`** (`strict_equivalence_verified: false`)",
        f"Bundle: `{bundle}`",
        f"Generated Routes: `{len(routes)}` | Auto-Mapped Permissions: `{len(module_perms)}` | NDK Stub: `{bool(ndk_files_generated)}`",
        "",
        "## Diagnostics",
        "",
    ] + [f"- **{d['severity']} / {d['code']}**: {d['message']}" for d in diagnostics] + [""]
    (dest / "report.md").write_text("\n".join(rep_lines), encoding="utf-8")
    return report
