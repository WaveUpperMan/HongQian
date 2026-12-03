"""Pure-Python DEX binary header, class-package, and Android API surface analyzer.

Parses classes*.dex string/type/class tables directly in milliseconds without
launching JADX, enabling MultiDEX library separation and Android-to-HarmonyOS
API gap mapping on arbitrary APKs.
"""
from __future__ import annotations

from collections import Counter
import struct
from typing import Any

# Framework / third-party package prefixes used to separate application business
# classes from bundled runtime libraries in MultiDEX APKs.
KNOWN_LIBRARY_PREFIXES: tuple[tuple[str, str], ...] = (
    ("androidx.", "AndroidX / Jetpack"),
    ("android.support.", "Android Support Library"),
    ("kotlin.", "Kotlin Standard Library"),
    ("kotlinx.", "Kotlin Coroutines / Extensions"),
    ("com.google.android.material.", "Material Components"),
    ("com.google.android.gms.", "Google Play Services (GMS)"),
    ("com.google.firebase.", "Firebase SDK"),
    ("com.google.android.play.", "Google Play Core"),
    ("com.google.gson.", "Gson"),
    ("com.google.protobuf.", "Protobuf"),
    ("com.google.common.", "Guava"),
    ("com.android.billingclient.", "Google Play Billing"),
    ("org.cocos2dx.", "Cocos2d-x Engine Bridge"),
    ("org.fmod.", "FMOD Audio Bridge"),
    ("com.unity3d.", "Unity Engine Bridge"),
    ("io.flutter.", "Flutter Engine Bridge"),
    ("com.facebook.", "Facebook / React Native SDK"),
    ("okhttp3.", "OkHttp"),
    ("okio.", "Okio"),
    ("retrofit2.", "Retrofit"),
    ("com.squareup.", "Square SDK"),
    ("com.bumptech.glide.", "Glide Image Loader"),
    ("org.jetbrains.", "JetBrains Annotations"),
    ("org.intellij.", "IntelliJ Annotations"),
    ("org.apache.", "Apache Commons/HTTP"),
    ("org.json.", "org.json"),
    ("io.reactivex.", "RxJava"),
)

# Android API type descriptors -> HarmonyOS subsystem counterpart mapping.
ANDROID_API_MAP: list[tuple[str, str, str, str]] = [
    ("Landroid/database/sqlite/", "SQLite Database", "@kit.ArkData (relationalStore)", "bounded_migratable"),
    ("Landroidx/room/", "Jetpack Room ORM", "@kit.ArkData (relationalStore) + ArkTS DAO", "manual_rewrite"),
    ("Landroid/content/SharedPreferences;", "SharedPreferences", "@kit.ArkData (preferences)", "strict_supported"),
    ("Landroidx/datastore/", "Jetpack DataStore", "@kit.ArkData (preferences / relationalStore)", "manual_rewrite"),
    ("Landroid/webkit/WebView;", "Android WebView", "@kit.ArkWeb (Web component)", "api_rewrite"),
    ("Landroid/opengl/", "OpenGL ES (Java)", "HarmonyOS NDK OpenGL ES + XComponent", "ndk_rewrite"),
    ("Landroid/view/SurfaceView;", "SurfaceView / Custom Rendering", "ArkUI XComponent (SURFACE)", "ndk_rewrite"),
    ("Landroid/media/", "Android Media / Audio", "@kit.MediaKit / @kit.AudioKit / OHAudio", "api_rewrite"),
    ("Landroid/hardware/camera2/", "Camera2 API", "@kit.CameraKit", "api_rewrite"),
    ("Landroid/location/", "Location Services", "@kit.LocationKit", "api_rewrite"),
    ("Landroid/bluetooth/", "Bluetooth API", "@kit.ConnectivityKit (ble / access)", "api_rewrite"),
    ("Landroid/nfc/", "NFC API", "@kit.ConnectivityKit (nfc)", "api_rewrite"),
    ("Ljava/net/HttpURLConnection;", "HTTP Networking", "@kit.NetworkKit (http)", "api_rewrite"),
    ("Lokhttp3/", "OkHttp Networking", "@kit.NetworkKit (http / rcp)", "api_rewrite"),
    ("Landroidx/appcompat/app/AppCompatActivity;", "AndroidX AppCompatActivity", "ArkUI @Entry Page / Navigation", "partial_migratable"),
    ("Landroidx/fragment/app/Fragment;", "AndroidX Fragment", "ArkUI NavDestination / @Component", "architecture_rewrite"),
    ("Landroidx/recyclerview/widget/RecyclerView;", "RecyclerView", "ArkUI List / LazyForEach", "partial_migratable"),
    ("Landroidx/constraintlayout/", "ConstraintLayout", "ArkUI RelativeContainer / Column / Row", "partial_migratable"),
    ("Landroidx/compose/", "Jetpack Compose", "ArkUI Declarative State / @Component", "architecture_rewrite"),
    ("Landroidx/work/", "WorkManager Background Jobs", "@kit.BackgroundTasksKit", "os_contract_rewrite"),
    ("Landroid/app/Service;", "Android Background Service", "HarmonyOS ExtensionAbility / BackgroundTasksKit", "os_contract_rewrite"),
    ("Landroid/app/AlarmManager;", "Android AlarmManager Wakeup", "@kit.BackgroundTasksKit (reminderAgentManager / workScheduler)", "os_contract_rewrite"),
    ("Landroid/app/job/JobScheduler;", "Android JobScheduler", "@kit.BackgroundTasksKit (workScheduler)", "os_contract_rewrite"),
    ("Landroid/os/PowerManager$WakeLock;", "Android CPU/Screen WakeLock", "@kit.BasicServicesKit (runningLock) + BackgroundTasksKit", "os_contract_rewrite"),
    ("Landroid/os/IBinder;", "Android Binder IPC", "HarmonyOS Stage Want / RPC (@kit.IPCKit)", "os_contract_rewrite"),
    ("Landroid/os/Binder;", "Android Binder Service Stub", "HarmonyOS RemoteObject (@kit.IPCKit)", "os_contract_rewrite"),
    ("Landroid/content/BroadcastReceiver;", "BroadcastReceiver", "@kit.BasicServicesKit (commonEventManager)", "os_contract_rewrite"),
    ("Landroid/content/ContentProvider;", "ContentProvider", "DataShareExtensionAbility", "os_contract_rewrite"),
    ("Lcom/google/firebase/messaging/", "Firebase Cloud Messaging (FCM Push)", "@kit.PushKit (HarmonyOS Unified Push)", "gms_replacement_required"),
    ("Lcom/google/firebase/", "Firebase Cloud / Analytics / Crashlytics", "AppGallery Connect / HiAppEvent / Custom Backend", "gms_replacement_required"),
    ("Lcom/google/android/gms/", "Google Mobile Services (GMS)", "HarmonyOS HMS / Kit Equivalents", "gms_replacement_required"),
    ("Lcom/android/billingclient/", "Google Play In-App Billing", "@kit.IAPKit (Huawei IAP)", "gms_replacement_required"),
    ("Lorg/cocos2dx/", "Cocos2d-x Native Game Engine", "Cocos Creator HarmonyOS NEXT Export / NDK XComponent", "native_engine_retarget"),
    ("Lorg/fmod/", "FMOD Native Audio SDK", "FMOD HarmonyOS SDK or OHAudio Rewrite", "native_engine_retarget"),
]


def _read_uleb128(data: bytes, offset: int) -> tuple[int, int]:
    result = 0
    shift = 0
    pos = offset
    limit = len(data)
    while pos < limit and shift < 35:
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
    return result, pos


def _read_dex_string(data: bytes, string_data_off: int) -> str:
    if string_data_off <= 0 or string_data_off >= len(data):
        return ""
    _utf16_len, pos = _read_uleb128(data, string_data_off)
    nul = data.find(b"\x00", pos)
    if nul == -1:
        nul = len(data)
    return data[pos:nul].decode("utf-8", errors="replace")


def _descriptor_to_dotted(desc: str) -> str:
    if desc.startswith("L") and desc.endswith(";"):
        return desc[1:-1].replace("/", ".")
    return desc


def _classify_class(dotted: str, app_prefixes: tuple[str, ...]) -> tuple[str, str]:
    for prefix in app_prefixes:
        if prefix and (dotted == prefix or dotted.startswith(prefix + ".")):
            return "application", prefix
    for prefix, label in KNOWN_LIBRARY_PREFIXES:
        if dotted.startswith(prefix):
            return "library", label
    if dotted.startswith(("android.", "java.", "javax.", "dalvik.")):
        return "platform_stub", "Android/Java Platform"
    # Bucket remaining third-party packages by top 2 segments
    parts = dotted.split(".")
    bucket = ".".join(parts[:2]) if len(parts) >= 2 else dotted
    return "other_or_app", bucket


def derive_app_prefixes(app_package: str, activity_names: list[str] | None = None) -> tuple[str, ...]:
    """Collect application package prefixes including launcher namespaces when applicationId differs."""
    prefixes: list[str] = []
    lib_heads = tuple(p for p, _ in KNOWN_LIBRARY_PREFIXES) + ("android.", "java.", "javax.", "dalvik.")
    if app_package:
        prefixes.append(app_package)
    for act in activity_names or ():
        if "." not in act:
            continue
        pkg = act.rsplit(".", 1)[0]
        if pkg.startswith(lib_heads):
            continue
        parts = pkg.split(".")
        cand = ".".join(parts[:2]) if len(parts) >= 2 else pkg
        if cand and not (cand + ".").startswith(lib_heads) and cand not in prefixes:
            prefixes.append(cand)
    return tuple(prefixes)


def analyze_dex_bytes(
    dex_name: str,
    data: bytes,
    app_package: str = "",
    *,
    extra_app_prefixes: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Parse one DEX file's header, defined classes, and referenced API types."""
    app_prefixes = tuple(dict.fromkeys(([app_package] if app_package else []) + list(extra_app_prefixes)))
    if len(data) < 112:
        raise ValueError(f"{dex_name}: DEX payload smaller than 112-byte header")
    magic = data[:8]
    if not (magic[:4] == b"dex\n" and magic[7:8] == b"\x00" and magic[4:7].isdigit()):
        raise ValueError(f"{dex_name}: invalid DEX magic {magic!r}")
    version = magic[4:7].decode("ascii")
    (
        file_size,
        header_size,
        _endian_tag,
        _link_size,
        _link_off,
        _map_off,
        string_ids_size,
        string_ids_off,
        type_ids_size,
        type_ids_off,
        _proto_ids_size,
        _proto_ids_off,
        field_ids_size,
        _field_ids_off,
        method_ids_size,
        _method_ids_off,
        class_defs_size,
        class_defs_off,
    ) = struct.unpack_from("<18I", data, 32)

    if header_size < 112 or len(data) < min(file_size, 112):
        raise ValueError(f"{dex_name}: malformed DEX header size {header_size}")

    string_cache: dict[int, str] = {}

    def get_string(idx: int) -> str:
        if idx in string_cache:
            return string_cache[idx]
        if idx < 0 or idx >= string_ids_size:
            return ""
        pos = string_ids_off + idx * 4
        if pos + 4 > len(data):
            return ""
        s_off = struct.unpack_from("<I", data, pos)[0]
        val = _read_dex_string(data, s_off)
        string_cache[idx] = val
        return val

    type_descriptors: list[str] = []
    for tid in range(type_ids_size):
        pos = type_ids_off + tid * 4
        if pos + 4 > len(data):
            break
        desc_idx = struct.unpack_from("<I", data, pos)[0]
        type_descriptors.append(get_string(desc_idx))

    app_classes: list[str] = []
    library_counts: Counter[str] = Counter()
    other_buckets: Counter[str] = Counter()
    category_counts: Counter[str] = Counter()
    defined_count = 0

    for cid in range(class_defs_size):
        pos = class_defs_off + cid * 32
        if pos + 32 > len(data):
            break
        class_idx = struct.unpack_from("<I", data, pos)[0]
        if class_idx >= len(type_descriptors):
            continue
        defined_count += 1
        dotted = _descriptor_to_dotted(type_descriptors[class_idx])
        cat, bucket = _classify_class(dotted, app_prefixes)
        category_counts[cat] += 1
        if cat == "application":
            app_classes.append(dotted)
        elif cat == "library":
            library_counts[bucket] += 1
        elif cat == "other_or_app":
            other_buckets[bucket] += 1

    # Detect Android/SDK API surfaces referenced across all type_ids in this DEX
    api_hits: dict[str, dict[str, Any]] = {}
    for desc in type_descriptors:
        for prefix, label, harmony_target, difficulty in ANDROID_API_MAP:
            if desc.startswith(prefix):
                hit = api_hits.setdefault(
                    label,
                    {
                        "android_api": label,
                        "harmony_counterpart": harmony_target,
                        "porting_level": difficulty,
                        "referenced_types": 0,
                    },
                )
                hit["referenced_types"] += 1

    return {
        "path": dex_name,
        "version": version,
        "bytes": len(data),
        "string_ids": string_ids_size,
        "type_ids": type_ids_size,
        "field_ids": field_ids_size,
        "method_ids": method_ids_size,
        "defined_classes": defined_count,
        "application_class_count": len(app_classes),
        "application_classes_sample": sorted(app_classes)[:40],
        "category_counts": dict(category_counts),
        "library_clusters": dict(library_counts.most_common(20)),
        "other_package_clusters": dict(other_buckets.most_common(15)),
        "api_surface": sorted(api_hits.values(), key=lambda x: (-x["referenced_types"], x["android_api"])),
    }


def merge_dex_analyses(dex_reports: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-DEX inventory into a whole-APK MultiDEX summary."""
    total_classes = sum(d["defined_classes"] for d in dex_reports)
    total_methods = sum(d["method_ids"] for d in dex_reports)
    app_classes_total = sum(d["application_class_count"] for d in dex_reports)
    libs: Counter[str] = Counter()
    others: Counter[str] = Counter()
    apis: dict[str, dict[str, Any]] = {}
    sample_app: list[str] = []

    for rep in dex_reports:
        libs.update(rep["library_clusters"])
        others.update(rep["other_package_clusters"])
        for cls in rep["application_classes_sample"]:
            if cls not in sample_app and len(sample_app) < 60:
                sample_app.append(cls)
        for item in rep["api_surface"]:
            key = item["android_api"]
            if key not in apis:
                apis[key] = dict(item)
            else:
                apis[key]["referenced_types"] += item["referenced_types"]

    return {
        "dex_count": len(dex_reports),
        "total_defined_classes": total_classes,
        "total_method_refs": total_methods,
        "application_classes": app_classes_total,
        "library_classes": sum(libs.values()),
        "application_ratio_percent": round((app_classes_total / total_classes) * 100.0, 2) if total_classes else 0.0,
        "uses_kotlin": "Kotlin Standard Library" in libs or "Kotlin Coroutines / Extensions" in libs,
        "uses_androidx": "AndroidX / Jetpack" in libs,
        "uses_gms_or_firebase": "Google Play Services (GMS)" in libs or "Firebase SDK" in libs,
        "library_clusters": dict(libs.most_common(25)),
        "other_package_clusters": dict(others.most_common(15)),
        "application_classes_sample": sample_app,
        "api_surface": sorted(apis.values(), key=lambda x: (-x["referenced_types"], x["android_api"])),
        "per_dex": dex_reports,
    }
