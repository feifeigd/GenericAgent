@echo off
setlocal DisableDelayedExpansion

rem Resolve paths from this launcher, not from the caller's working directory.
set "GA_PROJECT_DIR=%~dp0..\.."
set "GA_PYTHON=%GA_PROJECT_DIR%\.venv\Scripts\python.exe"
if not exist "%GA_PYTHON%" (
    >&2 echo [ERROR] Project Python not found: "%GA_PYTHON%"
    >&2 echo Run uv sync in the project directory before using ga.
    exit /b 1
)

"%GA_PYTHON%" -m ga_cli %*
exit /b %ERRORLEVEL%
