@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\solution\solve.ps1"
exit /b %ERRORLEVEL%
