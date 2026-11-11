@echo off
cd /d "%~dp0"
".venv\Scripts\python.exe" scripts\workbench.py
if errorlevel 1 pause
