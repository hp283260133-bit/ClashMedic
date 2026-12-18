@echo off
setlocal
cd /d "%~dp0"
if exist "dist\v0.2.0\ClashMedic\ClashMedic.exe" (
    start "" "dist\v0.2.0\ClashMedic\ClashMedic.exe"
    exit /b
)
uv run --locked python app.py
if errorlevel 1 pause
