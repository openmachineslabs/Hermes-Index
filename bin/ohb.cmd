@echo off
setlocal
set "OHB_SCRIPT=%~dp0..\scripts\ohb.py"

where py >nul 2>nul
if not errorlevel 1 (
  py -3 "%OHB_SCRIPT%" %*
  exit /b %errorlevel%
)

where python >nul 2>nul
if not errorlevel 1 (
  python "%OHB_SCRIPT%" %*
  exit /b %errorlevel%
)

echo error: Python 3.9+ is required 1>&2
exit /b 127
