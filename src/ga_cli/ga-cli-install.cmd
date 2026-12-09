@echo off
setlocal DisableDelayedExpansion

rem Update only the current user's PATH; do not request administrator rights.
rem PowerShell preserves unexpanded variables and the existing registry value type.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ga-cli-install.ps1" -TargetDirectory "%~dp0." %*
set "INSTALL_EXIT_CODE=%ERRORLEVEL%"

echo.
pause
exit /b %INSTALL_EXIT_CODE%
