@echo off
setlocal
if not exist "%~dp0run.ps1" (
    echo run.ps1 was not found in the project root.
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run.ps1" %*
exit /b %ERRORLEVEL%
