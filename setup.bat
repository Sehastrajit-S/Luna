@echo off
setlocal
cd /d "%~dp0"
node --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Install Node.js 18+ from https://nodejs.org and run setup.bat again.
    pause
    exit /b 1
)
node interfaces\cli\luna.mjs setup
if errorlevel 1 (
    echo [ERROR] Setup did not finish. See the message above, then run setup.bat again.
    pause
    exit /b 1
)
pause
