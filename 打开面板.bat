@echo off
rem Open the existing panel only. No network, no Python. Instant.
rem ASCII-only on purpose: cmd.exe parses .bat in the OEM codepage,
rem and any UTF-8 Chinese in here corrupts the parse (tested).
cd /d "%~dp0"
if not exist "data\radar.html" (
  echo Panel not built yet. Run the refresh launcher first.
  pause
  exit /b 1
)
start "" "%~dp0data\radar.html"
