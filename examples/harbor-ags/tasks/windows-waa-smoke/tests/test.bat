@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\tests\test.ps1"
exit /b %ERRORLEVEL%
