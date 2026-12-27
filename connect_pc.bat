@echo off
REM Connects this PC to your account of the hosted service, with a code from your account page.
cd /d "%~dp0"
if not exist .venv (
    python -m venv .venv || (echo Install Python first: https://www.python.org/downloads/ & pause & exit /b)
)
call .venv\Scripts\activate
call install_packages.bat
if not exist .env copy .env.example .env >nul
python -m app.connect %*
if errorlevel 1 (pause & exit /b 1)
echo.
echo Starting the agent. Keep this window open, or use install_autostart.bat.
python -m app.relay
pause
