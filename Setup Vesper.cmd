@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" setup_vesper.py
) else (
    python setup_vesper.py
)
pause
