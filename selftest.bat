@echo off
REM Checks every feature of My_Agent on this PC and prints PASS / FAIL / SKIP with a hint for each failure.
REM Safe: sends nothing, schedules no shutdown, restores your clipboard and volume.
cd /d "%~dp0"

if not exist .venv (
    echo First run run.bat once: it installs everything. Then run selftest.bat again.
    pause
    exit /b 1
)
call .venv\Scripts\activate
python -m app.selftest %*
echo.
echo The report is saved in data\selftest_report.txt
pause
