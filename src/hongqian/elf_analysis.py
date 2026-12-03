"""Pure-Python ELF32/ELF64 binary analyzer for Android JNI native libraries (.so).

Parses ELF headers, section tables, .dynamic (DT_NEEDED / DT_SONAME), and
.dynsym/.dynstr directly from bytes so HongQian can produce deep ABI, JNI, and
HarmonyOS NDK porting diagnostics without external native tools.
"""
from __future__ import annotations

import struct
from typing import Any

ELF_MAGIC = b"\x7fELF"
SHT_STRTAB = 3
SHT_DYNAMIC = 6
SHT_DYNSYM = 11

DT_NULL = 0
DT_NEEDED = 1
DT_SONAME = 14
DT_RPATH = 15
DT_RUNPATH = 29

ELF_MACHINES = {
    3: "x86",
    40: "ARM (32-bit)",
    62: "x86_64",
    183: "AArch64 (ARM64)",
    243: "RISC-V",
}

# Android NDK shared library -> HarmonyOS NDK counterpart mapping.
NDK_MAPPING: dict[str, tuple[str, str, str]] = {
    "libc.so": ("musl libc (HarmonyOS NDK sysroot)", "system_abi_builtin", "Bionic -> musl libc; recompile C/C++ with HarmonyOS LLVM/NDK"),
    "libm.so": ("libm (HarmonyOS NDK sysroot)", "system_abi_builtin", "Standard math library; source-compatible"),
    "libdl.so": ("libdl (HarmonyOS NDK sysroot)", "system_abi_builtin", "Dynamic loader API; source-compatible"),
    "libz.so": ("libz.so (HarmonyOS NDK)", "direct_ndk_equivalent", "zlib available in HarmonyOS NDK"),
    "liblog.so": ("libhilog_ndk.z.so (HiLog)", "direct_ndk_equivalent", "Replace __android_log_print with OH_LOG_Print"),
    "libEGL.so": ("libEGL.so + XComponent", "direct_ndk_equivalent", "Use OH_NativeXComponent surface with EGL"),
    "libGLESv1_CM.so": ("libGLESv3.so + XComponent", "api_rewrite_required", "Upgrade legacy GLES 1.x calls to GLES 3.0"),
    "libGLESv2.so": ("libGLESv3.so + XComponent", "direct_ndk_equivalent", "Bind GLES context to ArkUI XComponent native window"),
    "libGLESv3.so": ("libGLESv3.so + XComponent", "direct_ndk_equivalent", "Direct OpenGL ES 3.x support via XComponent"),
    "libvulkan.so": ("libvulkan.so + XComponent", "direct_ndk_equivalent", "Use VK_OHOS_surface extension on XComponent"),
    "libOpenSLES.so": ("libohaudio.so (OHAudio) / OpenSL ES compat", "api_rewrite_required", "Migrate low-latency audio stream to OHAudio (OH_AudioStreamBuilder)"),
    "libaaudio.so": ("libohaudio.so (OHAudio)", "api_rewrite_required", "Replace AAudio streams with OHAudio"),
    "libandroid.so": ("libace_ndk.z.so + librawfile.z.so + libnative_window.so", "api_rewrite_required", "Replace AAssetManager/ANativeWindow/AInputEvent with RawFile & XComponent NDK"),
    "libjnigraphics.so": ("libimage_ndk.z.so (ImageKit NDK)", "api_rewrite_required", "Replace AndroidBitmap_* with OH_PixelmapNative_*"),
    "libmediandk.so": ("libnative_media_codecbase.so (AVCodec NDK)", "api_rewrite_required", "Replace AMediaCodec/Extractor with OH_VideoDecoder/AudioDecoder"),
    "libcamera2ndk.so": ("libohcamera.so (Camera NDK)", "api_rewrite_required", "Replace ACameraManager with OH_Camera_*"),
    "libc++_shared.so": ("libc++_shared.so (HarmonyOS NDK LLVM)", "system_abi_builtin", "Rebuild against HarmonyOS NDK libc++ ABI"),
    "libstdc++.so": ("libc++_shared.so (HarmonyOS NDK LLVM)", "system_abi_builtin", "Rebuild against HarmonyOS NDK libc++ ABI"),
    "libfmod.so": ("FMOD HarmonyOS SDK or OHAudio", "proprietary_third_party_sdk", "Obtain official HarmonyOS build of FMOD or migrate audio engine to OHAudio"),
    "libfmodL.so": ("FMOD HarmonyOS SDK or OHAudio", "proprietary_third_party_sdk", "Obtain official HarmonyOS build of FMOD or migrate audio engine to OHAudio"),
}

ENGINE_PATTERNS: list[tuple[str, str]] = [
    ("libcocos2dcpp.so", "Cocos2d-x C++ Game Engine"),
    ("libcocos2djs.so", "Cocos2d-x JS Game Engine"),
    ("libcocos2dlua.so", "Cocos2d-x Lua Game Engine"),
    ("libil2cpp.so", "Unity IL2CPP Engine"),
    ("libunity.so", "Unity Engine"),
    ("libUE4.so", "Unreal Engine 4"),
    ("libUnreal.so", "Unreal Engine 5"),
    ("libflutter.so", "Flutter Engine"),
    ("libreactnativejni.so", "React Native Engine"),
    ("libfmod", "FMOD Proprietary Audio Engine"),
    ("libcrashlytics", "Firebase Crashlytics Native"),
    ("libdatastore_shared_counter", "AndroidX Jetpack DataStore"),
    ("libopencv", "OpenCV Native Vision"),
    ("libavcodec", "FFmpeg Media Library"),
    ("libsqlcipher", "SQLCipher Encrypted SQLite"),
]

# Symbol-level Android Bionic / NDK undefined import rules:
# (match_type: "exact"|"prefix", pattern, category, harmony_target, shim_capability, note)
ABI_SYMBOL_RULES: tuple[tuple[str, str, str, str, str, str], ...] = (
    # Bionic C library / Android logging / system properties
    ("exact", "__errno", "bionic_libc_abi", "__errno_location (musl libc)", "shim_provided",
     "Bionic exposes __errno(); musl uses __errno_location() — binary ABI incompatible without recompilation or shim"),
    ("prefix", "__android_log_", "bionic_libc_abi", "OH_LOG_Print (libhilog_ndk.z.so)", "shim_provided",
     "Android logd logging bridged to HarmonyOS HiLog NDK in hq_bionic_shim.cpp"),
    ("prefix", "__system_property_", "bionic_libc_abi", "OH_Get* / deviceInfo (HarmonyOS NDK)", "shim_provided",
     "Bionic system property area does not exist in HarmonyOS; map to deviceInfo / stub query"),
    ("exact", "android_set_abort_message", "bionic_libc_abi", "OH_LOG_Print + abort()", "shim_provided",
     "Bionic crash-tombstone message API; mapped to HiLog fatal record in shim"),
    ("prefix", "android_fdsan_", "bionic_libc_abi", "musl FD lifecycle (no fdsan ABI)", "shim_provided",
     "Bionic file-descriptor sanitizer symbol absent in musl libc"),
    ("exact", "__sF", "bionic_libc_abi", "stdin/stdout/stderr (musl FILE*)", "recompile_required",
     "Legacy Bionic FILE table ABI; incompatible with musl stdio layout"),
    ("exact", "pthread_gettid_np", "bionic_libc_abi", "gettid() / syscall(SYS_gettid)", "shim_provided",
     "Bionic pthread thread-id helper; implement via Linux gettid syscall on musl"),
    ("exact", "pthread_setname_np", "bionic_libc_abi", "pthread_setname_np (musl)", "musl_source_compat",
     "Source-compatible after HarmonyOS NDK recompilation"),
    ("exact", "bsd_signal", "bionic_libc_abi", "sigaction() (musl POSIX)", "shim_provided",
     "Bionic BSD signal wrapper replaced by POSIX sigaction"),
    ("exact", "arc4random", "bionic_libc_abi", "getrandom() / arc4random (musl)", "shim_provided",
     "Bionic CSPRNG helper; map to Linux getrandom(2) in shim"),
    ("exact", "arc4random_buf", "bionic_libc_abi", "getrandom() (musl)", "shim_provided",
     "Bionic CSPRNG buffer helper; map to getrandom(2) in shim"),
    ("exact", "strlcpy", "bionic_libc_abi", "strlcpy (musl)", "musl_source_compat",
     "Available in musl on source recompile; check header visibility"),
    ("exact", "strlcat", "bionic_libc_abi", "strlcat (musl)", "musl_source_compat",
     "Available in musl on source recompile; check header visibility"),
    ("exact", "mallopt", "bionic_libc_abi", "musl allocator (no glibc/scudo mallopt)", "os_contract_rewrite",
     "Bionic Scudo/jemalloc tuning hook unavailable on musl allocator"),
    # Android NDK NativeWindow / Input / Looper / Sensor (zero-IPC XComponent target)
    ("prefix", "ANativeWindow_", "android_ndk_window_input", "OHNativeWindow / OH_NativeXComponent", "direct_bridge_ready",
     "Replace ANativeWindow surface calls with OH_NativeXComponent native window"),
    ("prefix", "AInputEvent_", "android_ndk_window_input", "OH_NativeXComponent_GetTouchEvent", "direct_bridge_ready",
     "Eliminate container InputDispatcher IPC via direct XComponent native touch callback"),
    ("prefix", "AMotionEvent_", "android_ndk_window_input", "OH_NativeXComponent_TouchEvent", "direct_bridge_ready",
     "Direct multi-touch coordinate & nanosecond timestamp callback in XComponent"),
    ("prefix", "AKeyEvent_", "android_ndk_window_input", "OH_NativeXComponent_KeyEvent", "direct_bridge_ready",
     "Direct hardware key callback in XComponent"),
    ("prefix", "AInputQueue_", "android_ndk_window_input", "OH_NativeXComponent_Callback", "direct_bridge_ready",
     "Replace Android NativeActivity input queue with XComponent callbacks"),
    ("prefix", "ALooper_", "android_ndk_window_input", "epoll / ArkUI VSync + Native EventLoop", "os_contract_rewrite",
     "Replace Android ALooper with standard Linux epoll or OH_NativeVSync"),
    ("prefix", "ASensor", "android_ndk_window_input", "OH_Sensor (SensorServiceKit NDK)", "api_rewrite_required",
     "Migrate Android NDK sensors to HarmonyOS Sensor NDK"),
    ("prefix", "AConfiguration_", "android_ndk_window_input", "ResourceManager / Configuration NDK", "api_rewrite_required",
     "Replace Android AConfiguration with HarmonyOS ResourceManager configuration"),
    # Android NDK AssetManager -> HarmonyOS RawFile NDK
    ("prefix", "AAssetManager_", "android_ndk_asset_io", "OH_ResourceManager_InitNativeResourceManager (librawfile.z.so)", "shim_provided",
     "Map APK assets/ access to HarmonyOS resources/rawfile/ via RawFile NDK"),
    ("prefix", "AAsset_", "android_ndk_asset_io", "OH_ResourceManager_OpenRawFile / ReadRawFile", "shim_provided",
     "Map AAsset read/seek/length to HarmonyOS RawFile NDK"),
    ("prefix", "AAssetDir_", "android_ndk_asset_io", "OH_ResourceManager_OpenRawDir", "shim_provided",
     "Map AAssetDir enumeration to HarmonyOS RawDir NDK"),
    # Low-latency Audio -> OHAudio FAST mode
    ("exact", "slCreateEngine", "android_ndk_audio_lowlatency", "OH_AudioStreamBuilder_Create (libohaudio.so FAST)", "direct_bridge_ready",
     "Replace OpenSL ES engine with OHAudio AUDIOSTREAM_LATENCY_MODE_FAST"),
    ("prefix", "SL_IID_", "android_ndk_audio_lowlatency", "OHAudio Builder/Renderer API", "direct_bridge_ready",
     "Replace OpenSL ES interface IIDs with OHAudio stream builder"),
    ("prefix", "AAudio", "android_ndk_audio_lowlatency", "OHAudio (AUDIOSTREAM_LATENCY_MODE_FAST)", "direct_bridge_ready",
     "Direct 1:1 architectural counterpart: AAudio -> OHAudio Fast Mode"),
    ("prefix", "FMOD_", "android_ndk_audio_lowlatency", "FMOD HarmonyOS SDK or OHAudio Engine", "proprietary_sdk",
     "Proprietary FMOD native symbols; requires HarmonyOS FMOD build or OHAudio replacement"),
    # Graphics EGL / GLES / Vulkan
    ("prefix", "egl", "android_ndk_graphics", "libEGL.so + OH_NativeXComponent", "direct_bridge_ready",
     "Direct HarmonyOS EGL 1.4 surface bound to XComponent native window"),
    ("prefix", "gl", "android_ndk_graphics", "libGLESv3.so (HarmonyOS NDK)", "direct_bridge_ready",
     "Direct OpenGL ES 3.x GPU rendering without container compositor copy"),
    ("prefix", "vk", "android_ndk_graphics", "libvulkan.so + VK_OHOS_surface", "direct_bridge_ready",
     "Direct Vulkan rendering using VK_OHOS_surface"),
    # Media / Bitmap / Camera NDK
    ("prefix", "AMedia", "android_ndk_media_bitmap", "AVCodec NDK (libnative_media_codecbase.so)", "api_rewrite_required",
     "Replace AMediaCodec/Extractor with HarmonyOS AVCodec NDK"),
    ("prefix", "AndroidBitmap_", "android_ndk_media_bitmap", "OH_PixelmapNative_* (ImageKit NDK)", "api_rewrite_required",
     "Replace jnigraphics bitmap lock/unlock with HarmonyOS ImageKit NDK"),
    ("prefix", "ACamera", "android_ndk_media_bitmap", "OH_Camera_* (CameraKit NDK)", "api_rewrite_required",
     "Replace Camera2 NDK with HarmonyOS Camera NDK"),
)


def _classify_undefined_symbol(sym: str) -> dict[str, str] | None:
    """Classify an ELF undefined imported symbol against Android Bionic/NDK ABI rules."""
    for match_type, pat, category, target, cap, note in ABI_SYMBOL_RULES:
        if match_type == "exact":
            matched = sym == pat
        else:
            matched = sym.startswith(pat)
            # Avoid false positives on short "gl"/"vk"/"egl" prefixes (require uppercase next char for GL/VK/EGL C APIs)
            if matched and pat in ("gl", "vk", "egl"):
                if len(sym) <= len(pat) or not sym[len(pat)].isupper():
                    matched = False
        if matched:
            return {
                "symbol": sym,
                "category": category,
                "harmony_target": target,
                "shim_capability": cap,
                "note": note,
            }
    return None


def _read_cstr(blob: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(blob):
        return ""
    end = blob.find(b"\x00", offset)
    if end == -1:
        end = len(blob)
    return blob[offset:end].decode("utf-8", errors="replace")


def _demangle_jni_symbol(sym: str) -> dict[str, str]:
    """Decode JNI Java_pkg_Class_method symbol into class and method names."""
    body = sym[5:]  # strip "Java_"
    overload = ""
    if "__" in body:
        body, overload = body.split("__", 1)
    # Restore JNI escapes _1 -> _, _2 -> ;, _3 -> [
    parts = body.split("_")
    # Rejoin escaped underscores conservatively
    rebuilt: list[str] = []
    i = 0
    while i < len(parts):
        cur = parts[i]
        while i + 1 < len(parts) and parts[i + 1].startswith("1"):
            cur += "_" + parts[i + 1][1:]
            i += 1
        rebuilt.append(cur)
        i += 1
    if len(rebuilt) >= 2:
        java_class = ".".join(rebuilt[:-1])
        java_method = rebuilt[-1]
    else:
        java_class, java_method = body, ""
    out = {"symbol": sym, "java_class": java_class, "java_method": java_method}
    if overload:
        out["signature_hint"] = overload
    return out


def _detect_engine(path: str, soname: str, needed: list[str], jni_syms: list[str]) -> str | None:
    base = path.rsplit("/", 1)[-1]
    for pat, label in ENGINE_PATTERNS:
        if pat.lower() in base.lower() or (soname and pat.lower() in soname.lower()):
            return label
    for sym in jni_syms[:40]:
        if "org_cocos2dx" in sym:
            return "Cocos2d-x C++ Game Engine"
        if "org_fmod" in sym:
            return "FMOD Proprietary Audio Engine"
    if any("libfmod" in n.lower() for n in needed):
        return "FMOD-linked Native Module"
    return None


def analyze_elf_bytes(path: str, data: bytes) -> dict[str, Any]:
    """Parse an ELF32/ELF64 shared library from raw bytes."""
    abi = path.split("/")[1] if path.startswith("lib/") and len(path.split("/")) >= 3 else "unknown"
    result: dict[str, Any] = {
        "path": path,
        "abi": abi,
        "bytes": len(data),
        "valid_elf": False,
        "elf_class": None,
        "endian": None,
        "machine": None,
        "soname": None,
        "needed": [],
        "runpath": [],
        "export_count": 0,
        "undefined_count": 0,
        "has_jni_onload": False,
        "has_native_activity": False,
        "jni_exports": [],
        "jni_export_total": 0,
        "engine_hint": None,
        "ndk_mappings": [],
        "abi_symbol_counts": {},
        "abi_symbol_hits": [],
        "abi_symbol_hits_total": 0,
    }
    if len(data) < 52 or data[:4] != ELF_MAGIC:
        return result
    ei_class = data[4]
    ei_data = data[5]
    if ei_class not in (1, 2) or ei_data not in (1, 2):
        return result

    is64 = ei_class == 2
    endian = "<" if ei_data == 1 else ">"
    result["valid_elf"] = True
    result["elf_class"] = "ELF64" if is64 else "ELF32"
    result["endian"] = "little" if ei_data == 1 else "big"

    if is64:
        if len(data) < 64:
            return result
        _e_type, e_machine = struct.unpack_from(endian + "HH", data, 16)
        e_shoff = struct.unpack_from(endian + "Q", data, 40)[0]
        e_shentsize, e_shnum, _e_shstrndx = struct.unpack_from(endian + "HHH", data, 58)
    else:
        _e_type, e_machine = struct.unpack_from(endian + "HH", data, 16)
        e_shoff = struct.unpack_from(endian + "I", data, 32)[0]
        e_shentsize, e_shnum, _e_shstrndx = struct.unpack_from(endian + "HHH", data, 46)

    result["machine"] = ELF_MACHINES.get(e_machine, f"machine_{e_machine}")

    sections: list[dict[str, int]] = []
    if e_shoff > 0 and e_shnum > 0 and e_shentsize >= (64 if is64 else 40):
        for idx in range(min(e_shnum, 2048)):
            off = e_shoff + idx * e_shentsize
            if off + (64 if is64 else 40) > len(data):
                break
            if is64:
                sh_name, sh_type, _flags, _addr, sh_offset, sh_size, sh_link, _info, _align, sh_entsize = struct.unpack_from(
                    endian + "IIQQQQIIQQ", data, off
                )
            else:
                sh_name, sh_type, _flags, _addr, sh_offset, sh_size, sh_link, _info, _align, sh_entsize = struct.unpack_from(
                    endian + "10I", data, off
                )
            sections.append(
                {
                    "type": sh_type,
                    "offset": sh_offset,
                    "size": sh_size,
                    "link": sh_link,
                    "entsize": sh_entsize,
                }
            )

    def section_bytes(sec_idx: int) -> bytes:
        if 0 <= sec_idx < len(sections):
            s = sections[sec_idx]
            if 0 <= s["offset"] <= len(data):
                return data[s["offset"] : min(len(data), s["offset"] + s["size"])]
        return b""

    # Parse .dynamic for DT_NEEDED, DT_SONAME, DT_RUNPATH
    for sec in sections:
        if sec["type"] != SHT_DYNAMIC:
            continue
        dyn_str = section_bytes(sec["link"])
        dyn_blob = data[sec["offset"] : min(len(data), sec["offset"] + sec["size"])]
        entsize = sec["entsize"] or (16 if is64 else 8)
        fmt = endian + ("qQ" if is64 else "iI")
        for pos in range(0, len(dyn_blob) - entsize + 1, entsize):
            d_tag, d_val = struct.unpack_from(fmt, dyn_blob, pos)
            if d_tag == DT_NULL:
                break
            if d_tag == DT_NEEDED:
                lib = _read_cstr(dyn_str, d_val)
                if lib and lib not in result["needed"]:
                    result["needed"].append(lib)
            elif d_tag == DT_SONAME:
                result["soname"] = _read_cstr(dyn_str, d_val) or None
            elif d_tag in (DT_RPATH, DT_RUNPATH):
                rp = _read_cstr(dyn_str, d_val)
                if rp and rp not in result["runpath"]:
                    result["runpath"].append(rp)

    # Parse .dynsym for JNI_OnLoad, android_main, Java_* exports, and undefined ABI imports
    jni_raw: list[str] = []
    abi_hits: dict[str, dict[str, str]] = {}
    abi_counts: dict[str, int] = {}
    for sec in sections:
        if sec["type"] != SHT_DYNSYM:
            continue
        sym_str = section_bytes(sec["link"])
        sym_blob = data[sec["offset"] : min(len(data), sec["offset"] + sec["size"])]
        entsize = sec["entsize"] or (24 if is64 else 16)
        for pos in range(0, len(sym_blob) - entsize + 1, entsize):
            if is64:
                st_name, st_info, _st_other, st_shndx, _st_val, _st_size = struct.unpack_from(
                    endian + "IBBHQQ", sym_blob, pos
                )
            else:
                st_name, _st_val, _st_size, st_info, _st_other, st_shndx = struct.unpack_from(
                    endian + "IIIBBH", sym_blob, pos
                )
            if st_name == 0:
                continue
            bind = st_info >> 4
            if st_shndx == 0:
                result["undefined_count"] += 1
                sym_name = _read_cstr(sym_str, st_name)
                if sym_name:
                    # Strip ELF symbol version suffix if present (e.g. __errno@LIBC)
                    clean_name = sym_name.split("@", 1)[0]
                    hit = _classify_undefined_symbol(clean_name)
                    if hit is not None:
                        cat = hit["category"]
                        abi_counts[cat] = abi_counts.get(cat, 0) + 1
                        abi_hits.setdefault(clean_name, hit)
                continue
            if bind in (1, 2):  # STB_GLOBAL / STB_WEAK
                result["export_count"] += 1
                name = _read_cstr(sym_str, st_name)
                if name == "JNI_OnLoad":
                    result["has_jni_onload"] = True
                elif name in ("android_main", "ANativeActivity_onCreate"):
                    result["has_native_activity"] = True
                elif name.startswith("Java_"):
                    jni_raw.append(name)

    result["jni_export_total"] = len(jni_raw)
    result["jni_exports"] = [_demangle_jni_symbol(s) for s in sorted(jni_raw)[:40]]
    result["abi_symbol_counts"] = dict(sorted(abi_counts.items()))
    result["abi_symbol_hits_total"] = len(abi_hits)
    result["abi_symbol_hits"] = sorted(abi_hits.values(), key=lambda x: (x["category"], x["symbol"]))[:80]
    result["engine_hint"] = _detect_engine(path, result["soname"] or "", result["needed"], jni_raw)

    mappings: list[dict[str, str]] = []
    for dep in result["needed"]:
        if dep in NDK_MAPPING:
            target, level, note = NDK_MAPPING[dep]
        else:
            target = "App-bundled / third-party shared library (recompile for HarmonyOS ABI)"
            level = "app_or_third_party_lib"
            note = f"Requires source or HarmonyOS-compiled counterpart for {dep}"
        mappings.append(
            {
                "android_lib": dep,
                "harmony_ndk_target": target,
                "porting_level": level,
                "guidance": note,
            }
        )
    result["ndk_mappings"] = mappings
    return result


def summarize_elf_reports(reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate all ELF .so analyses into an APK-wide NDK & ABI porting matrix."""
    abis: dict[str, int] = {}
    engines: list[str] = []
    unique_needed: dict[str, dict[str, str]] = {}
    abi_category_counts: dict[str, int] = {}
    unique_abi_symbols: dict[str, dict[str, Any]] = {}
    jni_total = 0
    undefined_total = 0
    jni_sample: list[dict[str, str]] = []
    for rep in reports:
        abi = rep["abi"]
        abis[abi] = abis.get(abi, 0) + 1
        undefined_total += rep.get("undefined_count", 0)
        if rep["engine_hint"] and rep["engine_hint"] not in engines:
            engines.append(rep["engine_hint"])
        for m in rep["ndk_mappings"]:
            unique_needed.setdefault(m["android_lib"], m)
        for cat, cnt in rep.get("abi_symbol_counts", {}).items():
            abi_category_counts[cat] = abi_category_counts.get(cat, 0) + cnt
        for hit in rep.get("abi_symbol_hits", []):
            sym = hit["symbol"]
            entry = unique_abi_symbols.setdefault(
                sym,
                {**hit, "libraries": []},
            )
            lib_name = rep["path"].rsplit("/", 1)[-1]
            if lib_name not in entry["libraries"]:
                entry["libraries"].append(lib_name)
        jni_total += rep["jni_export_total"]
        for entry in rep["jni_exports"]:
            if len(jni_sample) < 40 and entry["symbol"] not in {x["symbol"] for x in jni_sample}:
                jni_sample.append(entry)

    sorted_abi_symbols = sorted(
        unique_abi_symbols.values(),
        key=lambda x: (x["category"], x["shim_capability"], x["symbol"]),
    )
    bionic_symbols = [s for s in sorted_abi_symbols if s["category"] == "bionic_libc_abi"]
    return {
        "total_so_files": len(reports),
        "abi_counts": abis,
        "detected_native_engines": engines,
        "total_jni_exports": jni_total,
        "total_undefined_symbols": undefined_total,
        "jni_exports_sample": jni_sample,
        "ndk_dependency_matrix": sorted(unique_needed.values(), key=lambda x: (x["porting_level"], x["android_lib"])),
        "abi_contract_summary": dict(sorted(abi_category_counts.items())),
        "abi_symbol_hits_total": len(sorted_abi_symbols),
        "abi_symbol_hits": sorted_abi_symbols[:100],
        "bionic_vs_musl_symbols": bionic_symbols[:40],
        "libraries": reports,
    }
