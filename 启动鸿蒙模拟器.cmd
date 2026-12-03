@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\wait_emulator_ready.py --start
pause
