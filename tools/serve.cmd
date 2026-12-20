@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0\.."
where py >nul 2>nul
if not errorlevel 1 (
  py -3 -P tools\serve.py --dir dist %*
  exit /b %errorlevel%
)
where python >nul 2>nul
if not errorlevel 1 (
  python -P tools\serve.py --dir dist %*
  exit /b %errorlevel%
)
echo [KTI] ERROR: Python 3 not found. Install Python 3.12 from https://www.python.org/downloads/ and run this script again.
exit /b 1
