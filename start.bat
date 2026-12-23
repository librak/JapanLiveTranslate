@echo off
cd /d "%~dp0"
where uv >nul 2>nul && where llama-server >nul 2>nul && goto ready
powershell -NoProfile -ExecutionPolicy Bypass -File setup.ps1
if errorlevel 1 exit /b 1
rem Pick up the PATH of what was just installed.
for /f "usebackq delims=" %%p in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%PATH%;%%p"
:ready
uv sync --frozen --no-compile-bytecode
if errorlevel 1 (
  pause
  exit /b 1
)
rem The venv's own pythonw.exe opens a console window, so run the base one as this venv.
for /f "tokens=1,* delims== " %%a in (.venv\pyvenv.cfg) do if "%%a"=="home" set "BASE=%%b"
set "__PYVENV_LAUNCHER__=%~dp0.venv\Scripts\python.exe"
start "" "%BASE%\pythonw.exe" launcher.py
