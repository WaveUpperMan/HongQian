"""Launch (optional) and wait for local HarmonyOS emulator on 127.0.0.1:10001 and auto-connect HDC."""
from __future__ import annotations

import argparse
import ctypes
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from hongqian.toolchain import detect_ide  # noqa: E402

DEFAULT_INSTANCE = "HongQian_API26"
DEFAULT_INSTANCE_PATH = Path(r"D:\HarmonyTools\Emulator\instances")
DEFAULT_IMAGE_ROOT = Path(r"D:\HarmonyTools\Emulator\images")


def is_port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def launch_emulator_gui(
    instance: str = DEFAULT_INSTANCE,
    instance_path: Path = DEFAULT_INSTANCE_PATH,
    image_root: Path = DEFAULT_IMAGE_ROOT,
    port: int = 10001,
    dry_run: bool = False,
) -> int:
    ide = detect_ide()
    emu_dir = ide / "tools" / "emulator"
    emu_exe = emu_dir / "Emulator.exe"
    if not emu_exe.is_file():
        print(f"[错误] 未找到 HarmonyOS 模拟器：{emu_exe}", flush=True)
        return 1
    params = (
        f'-start {instance} '
        f'-instancePath "{instance_path}" '
        f'-imageRoot "{image_root}" '
        f'-hdcPort {port}'
    )
    print("========================================================", flush=True)
    print(f"  正在打开本地鸿蒙模拟器窗口：{instance} (HDC {port})", flush=True)
    print("========================================================", flush=True)
    if dry_run:
        print(f"[DRY-RUN] {emu_exe} {params}", flush=True)
        return 0
    if is_port_open("127.0.0.1", port):
        print(f"检测到 127.0.0.1:{port} 已在监听，跳过重复启动。", flush=True)
        return 0
    # ShellExecuteW with SW_SHOWNORMAL (1) launches Emulator.exe as an independent desktop GUI window.
    rc = ctypes.windll.shell32.ShellExecuteW(None, "open", str(emu_exe), params, str(emu_dir), 1)
    if rc <= 32:
        print(f"[错误] 启动 Emulator.exe 失败（ShellExecuteW 返回 {rc}）。", flush=True)
        return 1
    return 0


def wait_for_emulator(target: str = "127.0.0.1:10001", timeout: int = 180) -> int:
    host, _, port_str = target.partition(":")
    port = int(port_str or "10001")
    hdc = str(detect_ide() / "sdk/default/openharmony/toolchains/hdc.exe")
    deadline = time.monotonic() + timeout

    print(f"正在等待本地鸿蒙模拟器监听 {host}:{port}...", flush=True)
    port_open = False
    while time.monotonic() < deadline:
        if is_port_open(host, port, timeout=1.5):
            port_open = True
            break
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
    parser = argparse.ArgumentParser(description="Launch and wait for HarmonyOS emulator and connect HDC.")
    parser.add_argument("--start", action="store_true", help="Launch Emulator.exe GUI before waiting.")
    parser.add_argument("--instance", default=DEFAULT_INSTANCE)
    parser.add_argument("--target", default="127.0.0.1:10001")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    _, _, port_str = args.target.partition(":")
    port = int(port_str or "10001")
    if args.start:
        rc = launch_emulator_gui(instance=args.instance, port=port, dry_run=args.dry_run)
        if rc != 0 or args.dry_run:
            return rc
    return wait_for_emulator(target=args.target, timeout=args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
