@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "Typlore_V6.exe" (
    start "" "Typlore_V6.exe" %*
) else (
    python V6.py %*
    if errorlevel 1 pause
)
