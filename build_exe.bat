@echo off
setlocal
cd /d "%~dp0"

echo =============================================
echo  TPD/QMS Analyzer - Windows EXE Builder
echo =============================================
echo.

echo [0/4] Detecting Python...
set "PYTHON_CMD="

py -3 --version >nul 2>nul
if not errorlevel 1 set "PYTHON_CMD=py -3"

if "%PYTHON_CMD%"=="" (
    python --version >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=python"
)

if "%PYTHON_CMD%"=="" (
    echo [ERROR] A real Python 3 installation was not found.
    echo.
    echo Fix options:
    echo   1. Install Python 3.10 or newer from https://www.python.org/downloads/windows/
    echo   2. During installation, tick "Add python.exe to PATH".
    echo   3. If Windows opens Microsoft Store instead of Python, turn off:
    echo      Settings ^> Apps ^> Advanced app settings ^> App execution aliases ^> python.exe / python3.exe
    echo.
    pause
    exit /b 1
)

%PYTHON_CMD% -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
    echo [ERROR] Python 3.10 or newer is required.
    echo Your detected Python is:
    %PYTHON_CMD% --version
    pause
    exit /b 1
)

for /f "tokens=*" %%i in ('%PYTHON_CMD% --version 2^>^&1') do echo Using %%i

echo.
echo [1/4] Creating virtual environment...
%PYTHON_CMD% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Failed to create virtual environment.
    echo Try reinstalling Python and make sure the "venv" module is included.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Virtual environment was created incorrectly.
    pause
    exit /b 1
)

set "VENV_PY=.venv\Scripts\python.exe"

echo [2/4] Installing dependencies...
"%VENV_PY%" -m pip install --upgrade pip setuptools wheel
"%VENV_PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [ERROR] Failed to install project dependencies.
    pause
    exit /b 1
)

"%VENV_PY%" -m pip install pyinstaller
if errorlevel 1 (
    echo [ERROR] Failed to install PyInstaller.
    pause
    exit /b 1
)

echo [3/4] Building EXE with PyInstaller...
"%VENV_PY%" -m PyInstaller --clean --noconfirm TPD_QMS_Analyzer.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    pause
    exit /b 1
)

echo [4/4] Done.
echo.
echo Your executable is here:
echo   dist\TPD_QMS_Analyzer.exe
echo.
echo Double-click it to start the app. A browser page should open automatically.
pause
