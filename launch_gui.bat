@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "gauge_db_gui.py"
  exit /b 0
)

if exist ".venv\Scripts\python.exe" (
  start "" ".venv\Scripts\python.exe" "gauge_db_gui.py"
  exit /b 0
)

echo Virtual environment .venv was not found.
pause
exit /b 1
