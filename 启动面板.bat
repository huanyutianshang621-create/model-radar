@echo off
rem Recommended launcher: start the local panel server, then open the panel.
rem The refresh button only works when opened this way (file:// cannot call the API).
rem ASCII-only on purpose: cmd.exe parses .bat in the OEM codepage.
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1
start "" /min python scripts\serve.py --open
exit /b 0
