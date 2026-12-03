"""Pure-Python Android Binary XML (AXML) parser for AndroidManifest.xml.

Decodes compiled AXML chunks directly from an APK without requiring JADX or
aapt2, enabling fast, bounded manifest analysis even for multi-gigabyte APKs.
"""
from __future__ import annotations

import struct
from typing import Any

RES_STRING_POOL_TYPE = 0x0001
RES_XML_TYPE = 0x0003
RES_XML_START_NAMESPACE_TYPE = 0x0100
RES_XML_END_NAMESPACE_TYPE = 0x0101
RES_XML_START_ELEMENT_TYPE = 0x0102
RES_XML_END_ELEMENT_TYPE = 0x0103
RES_XML_CDATA_TYPE = 0x0104
RES_XML_RESOURCE_MAP_TYPE = 0x0180

TYPE_NULL = 0x00
TYPE_REFERENCE = 0x01
TYPE_ATTRIBUTE = 0x02
TYPE_STRING = 0x03
TYPE_FLOAT = 0x04
TYPE_DIMENSION = 0x05
TYPE_FRACTION = 0x06
TYPE_INT_DEC = 0x10
TYPE_INT_HEX = 0x11
TYPE_INT_BOOLEAN = 0x12

ANDROID_NS = "http://schemas.android.com/apk/res/android"

# Common Android framework attribute resource IDs for fallback resolution when
# obfuscators strip attribute names from the string pool.
ANDROID_ATTR_IDS = {
    0x01010001: "label",
    0x01010002: "icon",
    0x01010003: "name",
    0x0101000F: "enabled",
    0x01010010: "exported",
    0x0101001D: "launchMode",
    0x0101001E: "screenOrientation",
    0x0101001F: "configChanges",
    0x01010024: "value",
    0x01010025: "resource",
    0x0101020C: "minSdkVersion",
    0x0101021B: "versionCode",
    0x0101021C: "versionName",
    0x01010270: "targetSdkVersion",
    0x01010281: "glEsVersion",
    0x0101028E: "required",
    0x01010572: "compileSdkVersion",
}

LAUNCH_MODES = {
    0: "standard",
    1: "singleTop",
    2: "singleTask",
    3: "singleInstance",
    4: "singleInstancePerTask",
}


def _read_utf8_len(data: bytes, offset: int) -> tuple[int, int]:
    first = data[offset]
    if first & 0x80:
        return ((first & 0x7F) << 8) | data[offset + 1], offset + 2
    return first, offset + 1


def _read_utf16_len(data: bytes, offset: int) -> tuple[int, int]:
    first = struct.unpack_from("<H", data, offset)[0]
    if first & 0x8000:
        second = struct.unpack_from("<H", data, offset + 2)[0]
        return ((first & 0x7FFF) << 16) | second, offset + 4
    return first, offset + 2


def _parse_string_pool(data: bytes, start: int, chunk_size: int, header_size: int) -> list[str]:
    if header_size < 28 or start + 28 > len(data):
        raise ValueError("Truncated AXML string pool header")
    string_count, _style_count, flags, strings_start, _styles_start = struct.unpack_from(
        "<IIIII", data, start + 8
    )
    is_utf8 = bool(flags & (1 << 8))
    offsets_base = start + header_size
    pool_base = start + strings_start
    end_limit = min(len(data), start + chunk_size)
    strings: list[str] = []
    for idx in range(string_count):
        off_pos = offsets_base + idx * 4
        if off_pos + 4 > end_limit:
            break
        rel = struct.unpack_from("<I", data, off_pos)[0]
        pos = pool_base + rel
        if pos >= end_limit:
            strings.append("")
            continue
        if is_utf8:
            _char_len, pos = _read_utf8_len(data, pos)
            byte_len, pos = _read_utf8_len(data, pos)
            raw = data[pos : min(end_limit, pos + byte_len)]
            strings.append(raw.decode("utf-8", errors="replace"))
        else:
            char_len, pos = _read_utf16_len(data, pos)
            raw = data[pos : min(end_limit, pos + char_len * 2)]
            strings.append(raw.decode("utf-16-le", errors="replace"))
    return strings


def _decode_value(vtype: int, vdata: int, raw_str_idx: int, strings: list[str]) -> Any:
    if vtype == TYPE_STRING:
        idx = raw_str_idx if 0 <= raw_str_idx < len(strings) else vdata
        return strings[idx] if 0 <= idx < len(strings) else ""
    if vtype == TYPE_INT_BOOLEAN:
        return vdata != 0
    if vtype == TYPE_INT_DEC:
        return struct.unpack("<i", struct.pack("<I", vdata))[0]
    if vtype == TYPE_INT_HEX:
        return f"0x{vdata:x}"
    if vtype == TYPE_REFERENCE:
        return f"@0x{vdata:08x}"
    if vtype == TYPE_ATTRIBUTE:
        return f"?0x{vdata:08x}"
    if vtype == TYPE_FLOAT:
        return struct.unpack("<f", struct.pack("<I", vdata))[0]
    if vtype == TYPE_NULL:
        return None
    if 0 <= raw_str_idx < len(strings):
        return strings[raw_str_idx]
    return vdata


def parse_axml_tree(data: bytes) -> dict[str, Any]:
    """Decode an Android binary XML payload into a nested element dict."""
    if len(data) < 8:
        raise ValueError("AXML payload too short")
    chunk_type, header_size, file_size = struct.unpack_from("<HHI", data, 0)
    if chunk_type != RES_XML_TYPE:
        raise ValueError(f"Expected RES_XML_TYPE (0x0003), got 0x{chunk_type:04x}")
    limit = min(len(data), file_size)
    pos = header_size
    strings: list[str] = []
    res_map: list[int] = []
    stack: list[dict[str, Any]] = []
    root: dict[str, Any] | None = None

    while pos + 8 <= limit:
        ctype, chdr, csize = struct.unpack_from("<HHI", data, pos)
        if csize < 8 or pos + csize > limit:
            break
        if ctype == RES_STRING_POOL_TYPE:
            strings = _parse_string_pool(data, pos, csize, chdr)
        elif ctype == RES_XML_RESOURCE_MAP_TYPE:
            count = (csize - chdr) // 4
            res_map = list(struct.unpack_from(f"<{count}I", data, pos + chdr))
        elif ctype == RES_XML_START_ELEMENT_TYPE:
            if pos + chdr + 20 <= pos + csize:
                ext = pos + chdr
                _ns_idx, name_idx, attr_start, attr_size, attr_count = struct.unpack_from(
                    "<iiHHH", data, ext
                )
                tag_name = strings[name_idx] if 0 <= name_idx < len(strings) else f"tag_{name_idx}"
                attrs: dict[str, Any] = {}
                attr_pos = ext + attr_start
                step = max(20, attr_size)
                for _ in range(attr_count):
                    if attr_pos + 20 > pos + csize:
                        break
                    a_ns, a_name, a_raw, _vsize, _vzero, a_vtype, a_vdata = struct.unpack_from(
                        "<iiiHBBI", data, attr_pos
                    )
                    attr_pos += step
                    key = strings[a_name] if 0 <= a_name < len(strings) else ""
                    if not key and 0 <= a_name < len(res_map):
                        key = ANDROID_ATTR_IDS.get(res_map[a_name], f"attr_0x{res_map[a_name]:08x}")
                    ns_str = strings[a_ns] if 0 <= a_ns < len(strings) else ""
                    val = _decode_value(a_vtype, a_vdata, a_raw, strings)
                    if ns_str == ANDROID_NS:
                        attrs[f"android:{key}"] = val
                    elif key:
                        attrs[key] = val
                node = {"tag": tag_name, "attrs": attrs, "children": []}
                if stack:
                    stack[-1]["children"].append(node)
                else:
                    root = node
                stack.append(node)
        elif ctype == RES_XML_END_ELEMENT_TYPE:
            if stack:
                stack.pop()
        pos += csize

    if root is None:
        raise ValueError("No root XML element found in AXML payload")
    return root


def _resolve_component_name(package: str, raw_name: Any) -> str:
    name = str(raw_name or "")
    if not name:
        return ""
    if name.startswith(".") and package:
        return package + name
    if "." not in name and package:
        return f"{package}.{name}"
    return name


def _extract_intent_filters(node: dict[str, Any]) -> tuple[list[str], list[str]]:
    actions: list[str] = []
    categories: list[str] = []
    for child in node.get("children", []):
        if child["tag"] != "intent-filter":
            continue
        for sub in child.get("children", []):
            sname = sub["attrs"].get("android:name")
            if sub["tag"] == "action" and isinstance(sname, str):
                actions.append(sname)
            elif sub["tag"] == "category" and isinstance(sname, str):
                categories.append(sname)
    return actions, categories


def parse_manifest_bytes(data: bytes) -> dict[str, Any]:
    """Parse binary AndroidManifest.xml bytes into a structured inventory."""
    root = parse_axml_tree(data)
    if root["tag"] != "manifest":
        raise ValueError(f"Expected <manifest> root element, got <{root['tag']}>")
    attrs = root["attrs"]
    package = str(attrs.get("package") or "")
    summary: dict[str, Any] = {
        "package": package,
        "version_code": attrs.get("android:versionCode"),
        "version_name": str(attrs.get("android:versionName") or ""),
        "compile_sdk": attrs.get("android:compileSdkVersion"),
        "min_sdk": None,
        "target_sdk": None,
        "permissions": [],
        "features": [],
        "gl_es_version": None,
        "application": {
            "name": None,
            "label": None,
            "icon": None,
            "uses_cleartext_traffic": None,
            "debuggable": None,
        },
        "activities": [],
        "launcher_activities": [],
        "services": [],
        "receivers": [],
        "providers": [],
        "meta_data_keys": [],
    }

    for child in root["children"]:
        tag = child["tag"]
        ca = child["attrs"]
        if tag == "uses-sdk":
            summary["min_sdk"] = ca.get("android:minSdkVersion")
            summary["target_sdk"] = ca.get("android:targetSdkVersion")
        elif tag == "uses-permission" or tag == "uses-permission-sdk-23":
            perm = ca.get("android:name")
            if isinstance(perm, str) and perm not in summary["permissions"]:
                summary["permissions"].append(perm)
        elif tag == "uses-feature":
            gles = ca.get("android:glEsVersion")
            if gles is not None:
                summary["gl_es_version"] = str(gles)
            fname = ca.get("android:name")
            if isinstance(fname, str):
                summary["features"].append(
                    {"name": fname, "required": ca.get("android:required", True)}
                )
        elif tag == "application":
            summary["application"]["name"] = _resolve_component_name(package, ca.get("android:name")) or None
            summary["application"]["label"] = ca.get("android:label")
            summary["application"]["icon"] = ca.get("android:icon")
            summary["application"]["uses_cleartext_traffic"] = ca.get("android:usesCleartextTraffic")
            summary["application"]["debuggable"] = ca.get("android:debuggable")
            for comp in child["children"]:
                ctag = comp["tag"]
                comp_a = comp["attrs"]
                cname = _resolve_component_name(package, comp_a.get("android:name"))
                actions, categories = _extract_intent_filters(comp)
                if ctag in {"activity", "activity-alias"}:
                    lm_raw = comp_a.get("android:launchMode")
                    lm = LAUNCH_MODES.get(lm_raw, str(lm_raw)) if lm_raw is not None else "standard"
                    is_launcher = (
                        "android.intent.action.MAIN" in actions
                        and "android.intent.category.LAUNCHER" in categories
                    )
                    entry = {
                        "name": cname,
                        "kind": ctag,
                        "exported": comp_a.get("android:exported"),
                        "launch_mode": lm,
                        "is_launcher": is_launcher,
                        "actions": actions,
                        "categories": categories,
                    }
                    summary["activities"].append(entry)
                    if is_launcher:
                        summary["launcher_activities"].append(cname)
                elif ctag == "service":
                    summary["services"].append(
                        {"name": cname, "exported": comp_a.get("android:exported"), "actions": actions}
                    )
                elif ctag == "receiver":
                    summary["receivers"].append(
                        {"name": cname, "exported": comp_a.get("android:exported"), "actions": actions}
                    )
                elif ctag == "provider":
                    summary["providers"].append(
                        {
                            "name": cname,
                            "authorities": comp_a.get("android:authorities"),
                            "exported": comp_a.get("android:exported"),
                        }
                    )
                elif ctag == "meta-data":
                    mkey = comp_a.get("android:name")
                    if isinstance(mkey, str) and mkey not in summary["meta_data_keys"]:
                        summary["meta_data_keys"].append(mkey)
    return summary
