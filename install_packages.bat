@echo off
REM Installs the Python packages in the exact versions this release was tested with. Called by the other .bat files.
REM The optional features need some other versions, so there is a second list for PCs that have them.
set "LIST=constraints.txt"
for %%M in (browser_use mcp edge_tts kokoro_onnx openwakeword) do if exist "%~dp0.venv\Lib\site-packages\%%M" set "LIST=constraints-extra.txt"
if "%~1"=="extra" (
    python -m pip install --disable-pip-version-check -q -r "%~dp0requirements.txt" -r "%~dp0requirements-extra.txt" -c "%~dp0constraints-extra.txt"
) else (
    python -m pip install --disable-pip-version-check -q -r "%~dp0requirements.txt" -c "%~dp0%LIST%"
)
exit /b %errorlevel%
