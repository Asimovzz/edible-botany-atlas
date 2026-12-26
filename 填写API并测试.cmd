@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Please follow the first-time setup in README.md.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 scripts\serve.py --classroom --open --setup %*
if errorlevel 1 pause
