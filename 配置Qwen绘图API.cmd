@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment was not found. Recreate .venv using the project README.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 "scripts\qwen_image_api.py" configure
if errorlevel 1 (
  echo.
  echo Configuration failed. Check the API key and its Bailian region.
  pause
  exit /b 1
)
