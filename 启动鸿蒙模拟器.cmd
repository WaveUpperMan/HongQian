@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "EMU_DIR=D:\HarmonyTools\DevEco Studio\tools\emulator"
set "EMU_EXE=%EMU_DIR%\Emulator.exe"
set "EMU_INST=D:\HarmonyTools\Emulator\instances"
set "EMU_IMG=D:\HarmonyTools\Emulator\images"

if not exist "%EMU_EXE%" (
  echo [错误] 未找到 HarmonyOS 模拟器：%EMU_EXE%
  pause
  exit /b 1
)

echo ========================================================
echo  正在打开本地鸿蒙模拟器窗口：HongQian_API26 (HDC 10001)
echo ========================================================
start "" /D "%EMU_DIR%" "%EMU_EXE%" -start HongQian_API26 -instancePath "%EMU_INST%" -imageRoot "%EMU_IMG%" -hdcPort 10001

".venv\Scripts\python.exe" scripts\wait_emulator_ready.py --target 127.0.0.1:10001
pause
