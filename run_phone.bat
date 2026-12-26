@echo off
REM Use the agent from your phone. This starts run_online.bat: its https link also works on the same Wi-Fi.
REM Plain Wi-Fi access is off because anyone on the network could read your PIN, and the phone's microphone needs https.
REM To allow it anyway on a network you trust: put ALLOW_LAN_HTTP=1 and an ACCESS_PIN of 6+ characters in .env.
cd /d "%~dp0"
findstr /b /c:"ALLOW_LAN_HTTP=1" .env >nul 2>&1
if errorlevel 1 (
  call run_online.bat
  exit /b
)
if not exist .venv (
  echo Pehle run.bat ek baar chalao, phir ye.
  pause
  exit /b
)
call .venv\Scripts\activate
findstr /b /r /c:"ACCESS_PIN=.......*" .env >nul 2>&1 || (
  echo .env mein kam se kam 6 characters ka PIN daalo, jaise: ACCESS_PIN=meraPin2026
  notepad .env
  pause
  exit /b
)
echo.
echo Dhyan do: ye connection encrypted nahi hai. Sirf apne ghar ke Wi-Fi par use karo.
echo Phone par kholo: http://PC-ka-IP:8000 ^(PC aur phone same Wi-Fi par hon^)
echo.
call build_ui.bat
start "" http://localhost:8000
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
pause
