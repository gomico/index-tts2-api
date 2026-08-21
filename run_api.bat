@echo off
setlocal
cd /d "%~dp0"

where uv >nul 2>&1
if errorlevel 1 (
    echo uv was not found on PATH. Run install.bat first.
    exit /b 1
)

uv run --extra api api_server.py --reference-dir prompts --host 0.0.0.0 %*
exit /b %ERRORLEVEL%
