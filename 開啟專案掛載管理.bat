@echo off
cd /d "%~dp0"
where py >nul 2>nul && (py scripts\project-hub.py) || (python scripts\project-hub.py)
