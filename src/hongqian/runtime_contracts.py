"""OS Runtime Contract Analyzer & HarmonyOS Contract Bridge Generator.

Bridges the gap beyond surface-level API renaming by explicitly diagnosing the
six OS runtime contracts that diverge between Android (AOSP/ART/Bionic/Binder)
and native HarmonyOS (Stage/ArkTS/musl/Want/XComponent/OHAudio):
1. Background process freezing vs Android keep-alive Services & unified push
2. Binder/Zygote IPC & component lifecycle vs Stage Want / CommonEvent / DataShare
3. Permission & sandbox contract (system_grant / user_grant / restricted contracts)
4. Bionic vs musl C library & ELF .dynsym symbol-level ABI contract
5. Low-latency graphics & input dispatch (container IPC vs zero-IPC XComponent)
6. Low-latency audio path (container AudioFlinger vs OHAudio FAST mode)
"""
from __future__ import annotations

import json
from typing import Any


def _api_labels(dex_summary: dict[str, Any]) -> dict[str, int]:
    return {
        item["android_api"]: int(item.get("referenced_types", 0))
        for item in dex_summary.get("api_surface", [])
    }


def analyze_runtime_contracts(
    manifest: dict[str, Any],
    dex_summary: dict[str, Any],
    elf_summary: dict[str, Any],
    audit_permissions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Diagnose OS-level runtime contract gaps from binary Manifest, DEX, and ELF facts."""
    apis = _api_labels(dex_summary)
    services = list(manifest.get("services", []))
    receivers = list(manifest.get("receivers", []))
    providers = list(manifest.get("providers", []))
    activities = list(manifest.get("activities", []))
    perms = set(manifest.get("permissions", []))
    needed = {m["android_lib"] for m in elf_summary.get("ndk_dependency_matrix", [])}
    abi_summary = elf_summary.get("abi_contract_summary", {})
    abi_symbols = elf_summary.get("abi_symbol_hits", [])
    bionic_syms = elf_summary.get("bionic_vs_musl_symbols", [])

    contracts: list[dict[str, Any]] = []

    # 1. Background Freeze vs Android Keep-Alive & Unified Push
    bg_signals: list[str] = []
    if services:
        bg_signals.append(f"{len(services)} Android Service(s) declared in Manifest")
    if "android.permission.FOREGROUND_SERVICE" in perms:
        bg_signals.append("FOREGROUND_SERVICE permission")
    if "android.permission.WAKE_LOCK" in perms or apis.get("Android CPU/Screen WakeLock"):
        bg_signals.append("WakeLock CPU/screen keep-awake contract")
    if "android.permission.RECEIVE_BOOT_COMPLETED" in perms:
        bg_signals.append("RECEIVE_BOOT_COMPLETED auto-start contract")
    if apis.get("WorkManager Background Jobs"):
        bg_signals.append(f"WorkManager ({apis['WorkManager Background Jobs']} types)")
    if apis.get("Android AlarmManager Wakeup"):
        bg_signals.append("AlarmManager periodic/exact wakeup")
    if apis.get("Android JobScheduler"):
        bg_signals.append("JobScheduler background jobs")
    if apis.get("Firebase Cloud Messaging (FCM Push)") or "com.google.android.c2dm.permission.RECEIVE" in perms:
        bg_signals.append("FCM/C2DM push receiver")

    bg_sev = "critical" if (len(services) >= 3 or "android.permission.RECEIVE_BOOT_COMPLETED" in perms) else (
        "high" if bg_signals else "low"
    )
    contracts.append(
        {
            "id": "background_freeze_vs_keepalive",
            "title": "Background Freeze & Unified Push Contract",
            "title_zh": "后台冻结与统一推送契约",
            "severity": bg_sev,
            "detected_count": len(bg_signals),
            "detected_signals": bg_signals or ["No persistent Android background services detected"],
            "android_runtime_assumption": (
                "Android allows background Services, WakeLocks, AlarmManager, and app-owned "
                "long-lived sockets/threads to keep running in the background."
            ),
            "harmony_runtime_contract": (
                "HarmonyOS aggressively freezes background app processes (similar to iOS). "
                "Persistent message reception must move to @kit.PushKit unified push; explicit "
                "user-visible tasks use @kit.BackgroundTasksKit continuous/deferred tasks."
            ),
            "why_api_translation_fails": (
                "Renaming Service or Thread APIs alone still leaves background message threads "
                "frozen by HarmonyOS resource scheduling, causing missed pushes or dropped jobs."
            ),
            "harmony_replacement": "@kit.BackgroundTasksKit + @kit.PushKit (Unified Push)",
            "generated_artifact": "entry/src/main/ets/contracts/BackgroundContractBridge.ets",
        }
    )

    # 2. IPC & Process Model Contract (Binder/Zygote -> Stage/Want/CommonEvent/DataShare)
    ipc_signals: list[str] = []
    if apis.get("Android Binder IPC") or apis.get("Android Binder Service Stub"):
        ipc_signals.append(
            f"Binder IPC ({apis.get('Android Binder IPC', 0) + apis.get('Android Binder Service Stub', 0)} types)"
        )
    if receivers:
        ipc_signals.append(f"{len(receivers)} BroadcastReceiver(s)")
    if providers:
        ipc_signals.append(f"{len(providers)} ContentProvider(s)")
    special_modes = [a for a in activities if a.get("launch_mode") not in (None, "", "standard")]
    if special_modes:
        ipc_signals.append(f"{len(special_modes)} non-standard Activity launchMode(s)")
    ipc_sev = "high" if (len(ipc_signals) >= 2 or providers) else ("medium" if ipc_signals else "low")
    contracts.append(
        {
            "id": "ipc_and_process_model",
            "title": "Binder / Zygote Process & IPC Contract",
            "title_zh": "Binder 进程模型与跨组件 IPC 契约",
            "severity": ipc_sev,
            "detected_count": len(ipc_signals),
            "detected_signals": ipc_signals or ["Single-process standard UIActivity launch model"],
            "android_runtime_assumption": (
                "Android forks app processes from Zygote and relies on kernel Binder transactions, "
                "global BroadcastReceivers, and URI-routed ContentProviders."
            ),
            "harmony_runtime_contract": (
                "HarmonyOS Stage model isolates abilities in AppSpawn processes using Want routing, "
                "CommonEventManager for system broadcasts, DataShareExtensionAbility for data sharing, "
                "and @kit.IPCKit RemoteObject for explicit RPC."
            ),
            "why_api_translation_fails": (
                "Android Binder descriptors, implicit system broadcasts, and ContentProvider authorities "
                "have no kernel-level AOSP counterpart on pure HarmonyOS."
            ),
            "harmony_replacement": "Stage UIAbility + Want + @kit.BasicServicesKit (commonEventManager) + DataShare",
            "generated_artifact": "entry/src/main/ets/contracts/IpcWantContractBridge.ets",
        }
    )

    # 3. Permission & Security Sandbox Contract
    perm_audit = audit_permissions or []
    user_grants = [p["android_permission"] for p in perm_audit if p.get("grant_type") == "user_grant"]
    restricted = [p["android_permission"] for p in perm_audit if p.get("grant_type") == "restricted_os_contract"]
    gms_perms = [p["android_permission"] for p in perm_audit if p.get("grant_type") == "gms_replacement"]
    perm_signals: list[str] = []
    if user_grants:
        perm_signals.append(f"{len(user_grants)} user_grant runtime permission(s)")
    if restricted:
        perm_signals.append(f"{len(restricted)} OS-restricted Android permission(s)")
    if gms_perms:
        perm_signals.append(f"{len(gms_perms)} GMS/Play permission(s)")
    if elf_summary.get("total_so_files", 0) > 0:
        perm_signals.append("HarmonyOS code-signing & W^X blocks loading unsigned foreign .so binaries")
    perm_sev = "high" if (restricted or gms_perms or elf_summary.get("total_so_files", 0) > 0) else (
        "medium" if user_grants else "low"
    )
    contracts.append(
        {
            "id": "permission_and_sandbox_contract",
            "title": "Permission, SELinux & Code-Signing Sandbox",
            "title_zh": "权限、安全沙盒与代码签名契约",
            "severity": perm_sev,
            "detected_count": len(perm_signals),
            "detected_signals": perm_signals or ["Minimal system_grant permission footprint"],
            "android_runtime_assumption": (
                "Android SELinux/permission model allows manifest-declared permissions, boot receivers, "
                "and dynamic dlopen of APK-bundled Bionic .so binaries."
            ),
            "harmony_runtime_contract": (
                "HarmonyOS enforces strict APL/ACL permission checks, mandatory reason/usedScene on "
                "user_grant permissions, and signed-only native ELF code execution."
            ),
            "why_api_translation_fails": (
                "Unmapped Android permissions fail HAP verification, and unsigned foreign .so binaries "
                "cannot be dynamically mapped executable under HarmonyOS security policy."
            ),
            "harmony_replacement": "module.json5 requestPermissions + abilityAccessCtrl + signed HarmonyOS NDK .so",
            "generated_artifact": "entry/src/main/module.json5",
        }
    )

    # 4. Bionic vs musl C Library & ELF Symbol-Level ABI Contract
    bionic_count = abi_summary.get("bionic_libc_abi", 0)
    asset_count = abi_summary.get("android_ndk_asset_io", 0)
    so_count = elf_summary.get("total_so_files", 0)
    abi_signals: list[str] = []
    if so_count:
        abi_signals.append(f"{so_count} ELF .so file(s) ({elf_summary.get('abi_counts', {})})")
    if bionic_count:
        sample_names = ", ".join(s["symbol"] for s in bionic_syms[:6])
        abi_signals.append(f"{bionic_count} Bionic libc ABI symbol ref(s): {sample_names}")
    if asset_count:
        abi_signals.append(f"{asset_count} AAssetManager/AAsset NDK ref(s) -> librawfile.z.so")
    if elf_summary.get("total_jni_exports", 0):
        abi_signals.append(f"{elf_summary['total_jni_exports']} exported Java_* JNI entry point(s)")
    abi_sev = "critical" if (so_count > 0 and (bionic_count > 0 or asset_count > 0)) else (
        "high" if so_count > 0 else "low"
    )
    contracts.append(
        {
            "id": "bionic_musl_abi_contract",
            "title": "Bionic libc vs musl & ELF Symbol ABI Contract",
            "title_zh": "Bionic 与 musl C 库符号级 ABI 契约",
            "severity": abi_sev,
            "detected_count": len(abi_signals),
            "detected_signals": abi_signals or ["No native ELF .so libraries; pure managed bytecode"],
            "android_runtime_assumption": (
                "Android NDK binaries link against Bionic libc (__errno, __sF, __system_property_get, "
                "android_set_abort_message) and libandroid.so (AAssetManager/ANativeWindow)."
            ),
            "harmony_runtime_contract": (
                "HarmonyOS NDK targets musl libc (__errno_location) + libhilog_ndk.z.so + "
                "librawfile.z.so + libace_ndk.z.so. Upstream C/C++ must be recompiled with "
                "HarmonyOS LLVM against musl + shim adapters."
            ),
            "why_api_translation_fails": (
                "Bionic and musl are binary-ABI incompatible (errno, FILE, pthread, TLS, dynamic linker); "
                "a foreign Android .so cannot link cleanly against HarmonyOS musl libc."
            ),
            "harmony_replacement": "Compiled libhq_native_bridge.so (hq_bionic_shim.cpp + HarmonyOS LLVM/CMake)",
            "generated_artifact": "entry/src/main/cpp/hq_bionic_shim.cpp",
        }
    )

    # 5. Low-Latency Graphics & Touch Input Path Contract
    gfx_count = abi_summary.get("android_ndk_graphics", 0)
    win_count = abi_summary.get("android_ndk_window_input", 0)
    gfx_signals: list[str] = []
    if gfx_count:
        gfx_signals.append(f"{gfx_count} EGL/GLES/Vulkan symbol ref(s)")
    if win_count:
        gfx_signals.append(f"{win_count} ANativeWindow/AInputEvent symbol ref(s)")
    if apis.get("OpenGL ES (Java)") or apis.get("SurfaceView / Custom Rendering"):
        gfx_signals.append("Android GLSurfaceView/SurfaceView rendering loop")
    if needed & {"libEGL.so", "libGLESv2.so", "libGLESv3.so", "libvulkan.so"}:
        gfx_signals.append("Linked native graphics libs: " + ", ".join(sorted(needed & {"libEGL.so", "libGLESv2.so", "libGLESv3.so", "libvulkan.so"})))
    gfx_sev = "critical" if (gfx_count > 0 or win_count > 0) else ("medium" if gfx_signals else "low")
    contracts.append(
        {
            "id": "graphics_input_latency_contract",
            "title": "Zero-IPC Graphics & Touch Latency Contract",
            "title_zh": "零容器 IPC 图形与触控低延迟通路契约",
            "severity": gfx_sev,
            "detected_count": len(gfx_signals),
            "detected_signals": gfx_signals or ["Standard declarative UI rendering"],
            "android_runtime_assumption": (
                "Containerized Android compatibility layers route touch through HarmonyOS Input -> "
                "container IPC -> Android InputDispatcher -> SurfaceFlinger -> HarmonyOS compositor, "
                "adding tens of milliseconds of input/frame latency."
            ),
            "harmony_runtime_contract": (
                "Native HarmonyOS HAP binds EGL/OpenGL ES 3.0 directly to OH_NativeXComponent "
                "(OHNativeWindow) and receives native touch callbacks directly in C++ with zero "
                "container IPC hop."
            ),
            "why_api_translation_fails": (
                "Container wrappers preserve Android APIs at the cost of double compositing and "
                "cross-container input scheduling jitter — fatal for rhythm games and interactive apps."
            ),
            "harmony_replacement": "OH_NativeXComponent + EGL 1.4 + OpenGL ES 3.0 + Direct Native Touch Callback",
            "generated_artifact": "entry/src/main/cpp/hq_native_bridge.cpp",
        }
    )

    # 6. Low-Latency Audio Path Contract
    aud_count = abi_summary.get("android_ndk_audio_lowlatency", 0)
    aud_signals: list[str] = []
    if aud_count:
        aud_signals.append(f"{aud_count} native audio engine symbol ref(s) (OpenSL/AAudio/FMOD)")
    audio_libs = sorted(lib for lib in needed if any(k in lib.lower() for k in ("opensl", "aaudio", "fmod")))
    if audio_libs:
        aud_signals.append("Linked audio libs: " + ", ".join(audio_libs))
    if apis.get("FMOD Native Audio SDK"):
        aud_signals.append("FMOD JNI bridge detected")
    if apis.get("Android Media / Audio"):
        aud_signals.append(f"Android Media/Audio API ({apis['Android Media / Audio']} types)")
    aud_sev = "critical" if (audio_libs or aud_count) else ("medium" if aud_signals else "low")
    contracts.append(
        {
            "id": "audio_lowlatency_contract",
            "title": "Low-Latency Audio Pipeline Contract (OHAudio FAST)",
            "title_zh": "低延迟原生音频通路契约（OHAudio FAST）",
            "severity": aud_sev,
            "detected_count": len(aud_signals),
            "detected_signals": aud_signals or ["No dedicated low-latency native audio library detected"],
            "android_runtime_assumption": (
                "Android games rely on OpenSL ES, AAudio, or FMOD feeding AudioFlinger. Inside "
                "compatibility containers, double buffering and virtual audio devices introduce "
                "severe audio lag and audio dropouts."
            ),
            "harmony_runtime_contract": (
                "Native HarmonyOS uses OHAudio (libohaudio.so) with AUDIOSTREAM_USAGE_GAME and "
                "AUDIOSTREAM_LATENCY_MODE_FAST, lock-free real-time PCM write callbacks, and "
                "runtime fast-path verification via OH_AudioRenderer_GetFastStatus."
            ),
            "why_api_translation_fails": (
                "Even with functional emulation, container audio latency destroys rhythm-game "
                "audio-visual sync; eliminating it requires direct OHAudio FAST stream integration."
            ),
            "harmony_replacement": "libohaudio.so (AUDIOSTREAM_LATENCY_MODE_FAST, 48kHz S16LE lock-free callback)",
            "generated_artifact": "entry/src/main/cpp/hq_ohaudio_engine.cpp",
        }
    )

    severity_counts: dict[str, int] = {}
    for c in contracts:
        sev = c["severity"]
        severity_counts[sev] = severity_counts.get(sev, 0) + 1

    return {
        "schema": "hongqian.runtime_contracts.v1",
        "package": manifest.get("package", ""),
        "total_domains": len(contracts),
        "severity_counts": severity_counts,
        "requires_native_lowlatency_bridge": bool(so_count > 0 or gfx_count > 0 or aud_count > 0),
        "abi_symbol_hits_total": len(abi_symbols),
        "bionic_symbol_hits_total": len(bionic_syms),
        "contracts": contracts,
    }


def render_runtime_contracts_markdown(contracts_report: dict[str, Any]) -> str:
    """Render a structured Markdown OS Runtime Contract report."""
    lines = [
        f"# OS Runtime Contract Audit — `{contracts_report.get('package') or 'unknown'}`",
        "",
        "> Pure API renaming cannot bridge OS runtime contract divergence (process freezing, Binder IPC, "
        "Bionic vs musl ABI, container input/render/audio latency). This report records the exact "
        "contracts detected from the APK binary and the native HarmonyOS replacements generated by HongQian.",
        "",
        f"- Total OS contract domains audited: **{contracts_report['total_domains']}**",
        f"- Severity breakdown: `{contracts_report['severity_counts']}`",
        f"- Classified ELF `.dynsym` ABI symbols: **{contracts_report['abi_symbol_hits_total']}** "
        f"(Bionic libc specific: **{contracts_report['bionic_symbol_hits_total']}**)",
        f"- Native low-latency XComponent + OHAudio bridge compiled: "
        f"**{'yes' if contracts_report['requires_native_lowlatency_bridge'] else 'optional'}**",
        "",
        "## Contract Summary Matrix",
        "",
        "| Domain | Severity | Detected Signals | HarmonyOS Replacement | Generated Artifact |",
        "|---|---|---|---|---|",
    ]
    for c in contracts_report["contracts"]:
        sigs = "; ".join(c["detected_signals"][:3])
        lines.append(
            f"| **{c['title_zh']}** (`{c['id']}`) | `{c['severity']}` | {sigs} | "
            f"{c['harmony_replacement']} | `{c['generated_artifact']}` |"
        )
    lines.append("")
    for c in contracts_report["contracts"]:
        lines += [
            f"### {c['title_zh']} — {c['title']} (`{c['severity']}`)",
            "",
            "- **Detected binary signals**:",
        ]
        for s in c["detected_signals"]:
            lines.append(f"  - {s}")
        lines += [
            f"- **Android runtime assumption**: {c['android_runtime_assumption']}",
            f"- **HarmonyOS runtime contract**: {c['harmony_runtime_contract']}",
            f"- **Why surface API translation fails**: {c['why_api_translation_fails']}",
            f"- **HarmonyOS replacement**: `{c['harmony_replacement']}`",
            f"- **Generated artifact**: `{c['generated_artifact']}`",
            "",
        ]
    return "\n".join(lines)


def _ts_str(val: Any) -> str:
    return json.dumps(str(val or ""), ensure_ascii=False)


def render_background_contract_ets(
    manifest: dict[str, Any],
    contracts_report: dict[str, Any],
) -> str:
    """Emit a strict ArkTS BackgroundTasksKit + PushKit contract migration module."""
    services = [s.get("name", "") for s in manifest.get("services", [])[:20]]
    bg_item = next(
        (c for c in contracts_report["contracts"] if c["id"] == "background_freeze_vs_keepalive"),
        None,
    )
    severity = bg_item["severity"] if bg_item else "low"
    lines = [
        "// Auto-generated HarmonyOS OS Runtime Contract Bridge (Background Freeze -> BackgroundTasksKit + PushKit).",
        "// Strict ArkTS (no any/unknown). Compiles cleanly with HarmonyOS API 20+ Stage Model.",
        "",
        "export interface HqBackgroundServiceMigration {",
        "  androidService: string;",
        "  harmonyStrategy: string;",
        "  freezeRisk: string;",
        "}",
        "",
        f"export const HQ_BG_CONTRACT_SEVERITY: string = {_ts_str(severity)};",
        "export const HQ_BG_CONTRACT_SUMMARY: string =",
        "  'HarmonyOS freezes background threads; migrate Android keep-alive Services to @kit.PushKit unified push or @kit.BackgroundTasksKit tasks.';",
        "",
        "export const HQ_BACKGROUND_SERVICES: HqBackgroundServiceMigration[] = [",
    ]
    for svc in services:
        low = svc.lower()
        if any(k in low for k in ("firebase", "messaging", "push", "gcm", "fcm")):
            strat = "@kit.PushKit (pushService.getToken + RemoteNotificationExtensionAbility)"
            risk = "critical_freeze_if_socket_kept_alive"
        elif any(k in low for k in ("job", "work", "scheduler", "alarm", "sync")):
            strat = "@kit.BackgroundTasksKit (workScheduler deferred work)"
            risk = "high_background_throttling"
        elif any(k in low for k in ("audio", "media", "music", "play", "fmod")):
            strat = "@kit.BackgroundTasksKit (AUDIO_PLAYBACK continuous task + AVSession)"
            risk = "high_suspend_without_avsession"
        else:
            strat = "@kit.BackgroundTasksKit (transient task / explicit UIAbility trigger)"
            risk = "frozen_on_background_transition"
        lines.append(
            f"  {{ androidService: {_ts_str(svc)}, harmonyStrategy: {_ts_str(strat)}, freezeRisk: {_ts_str(risk)} }},"
        )
    lines += [
        "];",
        "",
        "export function describeBackgroundMigrationCount(): string {",
        "  if (HQ_BACKGROUND_SERVICES.length === 0) {",
        "    return 'No Android Services declared; standard Stage UIAbility lifecycle applies.';",
        "  }",
        "  return `${HQ_BACKGROUND_SERVICES.length} Android Service(s) mapped from keep-alive to HarmonyOS BackgroundTasksKit/PushKit`;",
        "}",
        "",
    ]
    return "\n".join(lines)


def render_ipc_contract_ets(
    manifest: dict[str, Any],
    contracts_report: dict[str, Any],
) -> str:
    """Emit a strict ArkTS Want / CommonEvent / DataShare IPC contract bridge module."""
    receivers = [r.get("name", "") for r in manifest.get("receivers", [])[:20]]
    providers = [p.get("name", "") for p in manifest.get("providers", [])[:20]]
    ipc_item = next(
        (c for c in contracts_report["contracts"] if c["id"] == "ipc_and_process_model"),
        None,
    )
    severity = ipc_item["severity"] if ipc_item else "low"
    lines = [
        "// Auto-generated HarmonyOS OS Runtime Contract Bridge (Binder/Broadcast/Provider -> Want/CommonEvent/DataShare).",
        "// Strict ArkTS (no any/unknown).",
        "import { Want } from '@kit.AbilityKit';",
        "",
        "export interface HqIpcComponentMapping {",
        "  androidKind: string;",
        "  androidComponent: string;",
        "  harmonyContract: string;",
        "}",
        "",
        f"export const HQ_IPC_CONTRACT_SEVERITY: string = {_ts_str(severity)};",
        "",
        "export const HQ_IPC_MAPPINGS: HqIpcComponentMapping[] = [",
    ]
    for rcv in receivers:
        lines.append(
            f"  {{ androidKind: 'BroadcastReceiver', androidComponent: {_ts_str(rcv)}, "
            "harmonyContract: '@kit.BasicServicesKit commonEventManager.subscribe()' },"
        )
    for prv in providers:
        lines.append(
            f"  {{ androidKind: 'ContentProvider', androidComponent: {_ts_str(prv)}, "
            "harmonyContract: 'DataShareExtensionAbility / @kit.ArkData relationalStore' },"
        )
    lines += [
        "];",
        "",
        "export function buildStageWant(bundleName: string, abilityName: string, routeAction: string): Want {",
        "  const want: Want = {",
        "    bundleName: bundleName,",
        "    abilityName: abilityName,",
        "    action: routeAction,",
        "  };",
        "  return want;",
        "}",
        "",
    ]
    return "\n".join(lines)
