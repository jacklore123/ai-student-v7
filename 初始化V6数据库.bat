@echo off
chcp 65001 >nul
cd /d "%~dp0"
python V6.py --data init
echo.
pause
