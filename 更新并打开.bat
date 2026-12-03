@echo off
rem Launcher: refresh data, rebuild panel, open it.
rem Keep this file ASCII-only -- cmd.exe parses .bat in the OEM codepage,
rem so UTF-8 Chinese text here breaks parsing (tested).
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

echo [1/2] Fetching latest models ...
python scripts\fetch.py --days 400 --json >nul 2>nul
if errorlevel 1 echo   ! fetch failed, falling back to the last snapshot

echo [2/2] Building panel ...
python scripts\build_panel.py
if errorlevel 1 goto :err

start "" "%~dp0data\radar.html"
exit /b 0

:err
echo.
echo Build failed. See the error above.
pause
exit /b 1
