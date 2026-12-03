"""Wait for local HarmonyOS emulator on 127.0.0.1:10001 and auto-connect HDC."""
from __future__ import annotations

import argparse
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hongqian.toolchain import detect_ide  # noqa: E402


def wait_for_emulator(target: str = "127.0.0.1:10001", timeout: int = 180) -> int:
    host, _, port_str = target.partition(":")
    port = int(port_str or "10001")
    hdc = str(detect_ide() / "sdk/default/openharmony/toolchains/hdc.exe")
    deadline = time.monotonic() + timeout

    print(f"正在等待本地鸿蒙模拟器监听 {host}:{port}...", flush=True)
    port_open = False
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1.5):
                port_open = True
                break
        except OSError:
            time.sleep(1.5)

    if not port_open:
        print(f"[超时] 未检测到 {host}:{port} 端口，请确认模拟器窗口已正常启动。", flush=True)
        return 1

    print(f"端口 {port} 已就绪，正在等待 HarmonyOS 桌面初始化并自动连接 HDC...", flush=True)
    time.sleep(2.0)
    while time.monotonic() < deadline:
        subprocess.run([hdc, "tconn", target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cp = subprocess.run(
            [hdc, "-t", target, "shell", "param", "get", "bootevent.boot.completed"],
            capture_output=True,
            text=True,
        )
        if cp.stdout.strip() == "true":
            print("========================================================", flush=True)
            print(f"  鸿蒙模拟器已就绪并连接 HDC：{target}", flush=True)
            print("  现在回到浏览器点击「在模拟器启动」即可在屏幕上看到界面！", flush=True)
            print("========================================================", flush=True)
            return 0
        time.sleep(2.0)

    print("[超时] 系统尚未完成启动，可等模拟器完全进入桌面后再点击「在模拟器启动」。", flush=True)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Wait for HarmonyOS emulator boot and connect HDC.")
    parser.add_argument("--target", default="127.0.0.1:10001")
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args()
    return wait_for_emulator(target=args.target, timeout=args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
