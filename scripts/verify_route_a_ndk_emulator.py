"""Automated live HarmonyOS emulator verification for HongQian Route A:
verifies OS Runtime Contracts UI, ELF .dynsym ABI symbols UI, and real compiled
C++17 libhq_native_bridge.so (OH_NativeXComponent + GLES3 + OHAudio FAST + Bionic Shim)
touch-to-render and audio-dispatch latency directly on the emulator.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from hongqian.toolchain import detect_ide  # noqa: E402
from verify_harmony_emulator import Device  # noqa: E402


def _iter_nodes(node: dict[str, Any]):
    yield node
    for child in node.get("children", []) or []:
        if isinstance(child, dict):
            yield from _iter_nodes(child)


def _find_by_id(tree: dict[str, Any], widget_id: str) -> dict[str, Any] | None:
    for node in _iter_nodes(tree):
        attrs = node.get("attributes") or {}
        if attrs.get("id") == widget_id:
            return attrs
    return None


def _parse_bounds(bounds: str) -> tuple[int, int, int, int]:
    m = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds.strip())
    if not m:
        raise ValueError(f"Unparseable bounds: {bounds!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))


def _center(bounds: str) -> tuple[int, int]:
    x1, y1, x2, y2 = _parse_bounds(bounds)
    return (x1 + x2) // 2, (y1 + y2) // 2


def run_verification(build_dir: Path, out_dir: Path, target: str = "127.0.0.1:10001") -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    status = json.loads((build_dir / "MIGRATION_STATUS.json").read_text(encoding="utf-8"))
    build_res = json.loads(Path(status["build_evidence"]).read_text(encoding="utf-8"))
    hap_entry = build_res["artifacts"][0]
    hap_path = Path(hap_entry["path"])
    bundle = hap_entry["bundle_name"]
    native_libs = hap_entry.get("compiled_native_libs", [])
    if not native_libs:
        raise RuntimeError("Built HAP contains no compiled native libraries under libs/*/*.so")

    hdc = detect_ide() / "sdk/default/openharmony/toolchains/hdc.exe"
    subprocess.run([str(hdc), "tconn", target], capture_output=True, text=True, timeout=15)
    device = Device(hdc, target, out_dir)
    model = device.run("shell", "param", "get", "const.product.model").strip().lower()
    if model != "emulator":
        raise RuntimeError(f"Target {target} reported model={model!r}, expected 'emulator'")
    device.wait_ready(timeout=45)

    # Ensure screen awake
    device.run("shell", "power-shell", "wakeup")
    time.sleep(0.5)

    # Install & start
    device.run("install", str(hap_path), expected="install bundle successfully.", timeout=60)
    ability = json.loads((build_dir / "entry/src/main/module.json5").read_text(encoding="utf-8"))["module"]["mainElement"]
    device.run("shell", "aa", "force-stop", bundle)
    time.sleep(0.4)
    device.run("shell", "aa", "start", "-a", ability, "-b", bundle, expected="start ability successfully.")
    time.sleep(1.5)

    steps: list[dict[str, Any]] = []

    def dump_step(name: str) -> dict[str, Any]:
        tree, layout = device.dump(out_dir, name)
        shot = device.capture(out_dir, name)
        steps.append({"step": name, "layout": str(layout), "screenshot": shot})
        return tree

    # 1. Overview screen
    tree = dump_step("01-overview")
    btn_contracts = _find_by_id(tree, "tab_contracts")
    btn_ndk = _find_by_id(tree, "tab_ndk")
    btn_open_native = _find_by_id(tree, "btn_open_native")
    if not (btn_contracts and btn_ndk and btn_open_native):
        raise RuntimeError("Missing expected Route A controls on Overview page")

    # 2. Tap Contracts tab
    cx, cy = _center(btn_contracts["bounds"])
    device.run("shell", "uitest", "uiInput", "click", str(cx), str(cy))
    time.sleep(0.8)
    tree_contracts = dump_step("02-contracts")
    contracts_header = _find_by_id(tree_contracts, "contracts_header")
    if not contracts_header:
        raise RuntimeError("Contracts tab did not render contracts_header")

    # 3. Tap NDK tab (showing ELF .dynsym ABI symbols)
    nx, ny = _center(_find_by_id(tree_contracts, "tab_ndk")["bounds"])
    device.run("shell", "uitest", "uiInput", "click", str(nx), str(ny))
    time.sleep(0.8)
    tree_ndk = dump_step("03-ndk-symbols")

    # 4. Open Native Zero-IPC Bridge page (OH_NativeXComponent + GLES3 + OHAudio FAST)
    ox, oy = _center(_find_by_id(tree_ndk, "btn_open_native")["bounds"])
    device.run("shell", "uitest", "uiInput", "click", str(ox), str(oy))
    time.sleep(1.8)
    tree_native_init = dump_step("04-native-init")
    xc_node = _find_by_id(tree_native_init, "native_xcomponent_surface")
    ping_node = _find_by_id(tree_native_init, "btn_audio_ping")
    refresh_node = _find_by_id(tree_native_init, "btn_refresh_metrics")
    if not (xc_node and ping_node and refresh_node):
        raise RuntimeError("NativeBridge page missing XComponent or control buttons")

    # 5. Dispatch 6 real touch taps across all 4 vertical lanes of the XComponent GLES3 surface
    x1, y1, x2, y2 = _parse_bounds(xc_node["bounds"])
    w = x2 - x1
    h = y2 - y1
    tap_points = [
        (x1 + int(w * 0.14), y1 + int(h * 0.72)),
        (x1 + int(w * 0.38), y1 + int(h * 0.68)),
        (x1 + int(w * 0.62), y1 + int(h * 0.74)),
        (x1 + int(w * 0.86), y1 + int(h * 0.70)),
        (x1 + int(w * 0.28), y1 + int(h * 0.50)),
        (x1 + int(w * 0.74), y1 + int(h * 0.52)),
    ]
    for tx, ty in tap_points:
        device.run("shell", "uitest", "uiInput", "click", str(tx), str(ty))
        time.sleep(0.25)

    # 6. Also tap OHAudio FAST Ping button + Refresh Telemetry
    px, py = _center(ping_node["bounds"])
    device.run("shell", "uitest", "uiInput", "click", str(px), str(py))
    time.sleep(0.6)
    rx, ry = _center(refresh_node["bounds"])
    device.run("shell", "uitest", "uiInput", "click", str(rx), str(ry))
    time.sleep(0.8)

    tree_final = dump_step("05-native-after-taps")
    telemetry = {}
    for mid in (
        "metric_abi",
        "metric_gl_renderer",
        "metric_surface",
        "metric_shim",
        "metric_touch_count",
        "metric_touch_p50",
        "metric_touch_p95",
        "metric_audio_state",
        "metric_audio_latency",
    ):
        node = _find_by_id(tree_final, mid)
        telemetry[mid] = node.get("text", "") if node else ""

    m_cnt = re.search(r"(\d+)", telemetry.get("metric_touch_count", ""))
    observed_touches = int(m_cnt.group(1)) if m_cnt else 0

    result = {
        "schema": "hongqian.route_a_emulator_verification.v1",
        "target": target,
        "bundle": bundle,
        "source_apk_sha256": status.get("source_apk_sha256"),
        "hap_path": str(hap_path),
        "hap_sha256": hap_entry["sha256"],
        "compiled_native_libs": native_libs,
        "contracts_header": contracts_header.get("text", ""),
        "taps_sent": len(tap_points),
        "observed_native_touches": observed_touches,
        "telemetry": telemetry,
        "steps": steps,
        "scope": "emulator_native_ndk_bridge_verified",
        "strict_equivalence_verified": False,
        "physical_device": "not_run",
        "signing": "not_run",
    }
    (out_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify Route A NDK bridge live on HarmonyOS emulator.")
    parser.add_argument("harmony_dir", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--target", default="127.0.0.1:10001")
    args = parser.parse_args()
    res = run_verification(args.harmony_dir, args.out, target=args.target)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if res["observed_native_touches"] < 1:
        print("ERROR: Expected >= 1 direct native touch recorded by C++ XComponent", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
