@echo off
rem Windows: double-click to start the tournament app.
cd /d "%~dp0"

where uv >nul 2>nul
if %errorlevel%==0 (
    uv run --no-project --with-requirements requirements.txt python run.py
    goto end
)

if not exist .venv\Scripts\python.exe py -3 -m venv .venv || python -m venv .venv
.venv\Scripts\python.exe -m pip install -q -r requirements.txt || echo Could not update the packages; starting with what is installed.
.venv\Scripts\python.exe run.py

:end
pause
