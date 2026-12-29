@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
set PY=
for %%P in (py python python3) do if not defined PY %%P -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && set PY=%%P
if not defined PY echo Python 3.9 or later is required: https://www.python.org/downloads/ & pause & exit /b 1
%PY% scripts\serve.py --board
if errorlevel 1 pause
