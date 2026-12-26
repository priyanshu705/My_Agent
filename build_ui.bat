@echo off
REM Builds the web UI so the agent can show it at http://localhost:8000 (needs Node.js 20.9+). Does nothing when it is up to date.
cd /d "%~dp0"
python -m app.ui_build
if not errorlevel 1 exit /b 0
where npm >nul 2>nul
if errorlevel 1 (
    echo Node.js nahi mila. UI banane ke liye https://nodejs.org se Node.js 20 ya naya install karo, phir dobara chalao.
    if exist web\out\index.html echo Tab tak purana UI chalega.
    exit /b 0
)
echo UI ban raha hai ^(1-2 minute, sirf pehli baar ya update ke baad^)...
pushd web
call npm ci --no-audit --no-fund && call npm run build:local && (
    popd
    python -m app.ui_build --mark
    exit /b 0
)
popd
echo UI nahi ban paya ^(upar error dekho^). Node.js 20.9 ya naya chahiye.
exit /b 0
