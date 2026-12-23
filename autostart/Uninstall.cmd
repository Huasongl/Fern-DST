@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul
set PYTHONUTF8=1
if exist "%LOCALAPPDATA%\DST-Xiaobai\venv\Scripts\python.exe" (
  "%LOCALAPPDATA%\DST-Xiaobai\venv\Scripts\python.exe" -X utf8 "%~dp0install.py" --remove
) else (
  py -3.12 -X utf8 "%~dp0install.py" --remove
)
set "rc=%errorlevel%"
if not "%rc%"=="0" echo Check README.md for setup requirements.
pause
exit /b %rc%
