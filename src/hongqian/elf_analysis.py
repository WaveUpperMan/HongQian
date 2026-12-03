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

    # Parse .dynsym for JNI_OnLoad, android_main, and Java_* exports
    jni_raw: list[str] = []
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
    """Aggregate all ELF .so analyses into an APK-wide NDK porting matrix."""
    abis: dict[str, int] = {}
    engines: list[str] = []
    unique_needed: dict[str, dict[str, str]] = {}
    jni_total = 0
    jni_sample: list[dict[str, str]] = []
    for rep in reports:
        abi = rep["abi"]
        abis[abi] = abis.get(abi, 0) + 1
        if rep["engine_hint"] and rep["engine_hint"] not in engines:
            engines.append(rep["engine_hint"])
        for m in rep["ndk_mappings"]:
            unique_needed.setdefault(m["android_lib"], m)
        jni_total += rep["jni_export_total"]
        for entry in rep["jni_exports"]:
            if len(jni_sample) < 40 and entry["symbol"] not in {x["symbol"] for x in jni_sample}:
                jni_sample.append(entry)
    return {
        "total_so_files": len(reports),
        "abi_counts": abis,
        "detected_native_engines": engines,
        "total_jni_exports": jni_total,
        "jni_exports_sample": jni_sample,
        "ndk_dependency_matrix": sorted(unique_needed.values(), key=lambda x: (x["porting_level"], x["android_lib"])),
        "libraries": reports,
    }
