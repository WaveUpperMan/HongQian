@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "EMU_EXE=D:\HarmonyTools\DevEco Studio\tools\emulator\Emulator.exe"
set "EMU_INST=D:\HarmonyTools\Emulator\instances"
set "EMU_IMG=D:\HarmonyTools\Emulator\images"
if not exist "%EMU_EXE%" (
  echo 未找到 HarmonyOS 模拟器：%EMU_EXE%
  pause
  exit /b 1
)
start "" "%EMU_EXE%" -start HongQian_API26 -instancePath "%EMU_INST%" -imageRoot "%EMU_IMG%" -hdcPort 10001
echo 正在启动本地鸿蒙模拟器 HongQian_API26（HDC 端口 10001）...
echo 等待模拟器桌面出现后，回到鸿迁操作台点击「在模拟器启动」即可（会自动执行 hdc tconn）。
timeout /t 5 >nul
