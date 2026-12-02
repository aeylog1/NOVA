@echo off
setlocal
title NOVA Dashboard Launcher (Subpath Mode: /nova)

cd /d "%~dp0"

if not defined NOVA_BASE_URL_PATH (
    set "NOVA_BASE_URL_PATH=nova"
)
if not defined NOVA_TRUSTED_PROXIES (
    rem Specify only the exact Reverse Proxy IP(s), never broad employee LAN subnets like 10.0.0.0/8
    set "NOVA_TRUSTED_PROXIES=127.0.0.1,::1,172.17.0.1"
)
rem Optional production hardening for NSSM Windows Service restarts & multi-worker setups:
rem   - NOVA_COOKIE_SECRET: set a fixed high-entropy secret in Windows System Environment Variables so
rem     logged-in users are not logged out when the NSSM service restarts.
rem   - NOVA_PAYLOAD_SECRET: defaults automatically to a deterministic dataset-fingerprinted token so
rem     map cache URLs survive restarts without 404; set a custom shared secret only if required by IT policy.

echo ======================================================================
echo   NOVA NPA Intelligence Dashboard - Subpath Deployment Mode
echo   Target URL Path : /%NOVA_BASE_URL_PATH% (e.g. https://sam.or.th/%NOVA_BASE_URL_PATH%)
echo   Trusted Proxies : %NOVA_TRUSTED_PROXIES%
echo ======================================================================
echo.

set "PYTHON_EXE="

rem 1. Check local virtual environment (.venv) and verify it works on this machine
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -c "import sys" >nul 2>nul
    if not errorlevel 1 set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
)
if not defined PYTHON_EXE (
    if exist ".venv\Scripts\python.exe" (
        ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
        if not errorlevel 1 set "PYTHON_EXE=.venv\Scripts\python.exe"
    )
)

rem 2. Check Python Launcher (py)
if not defined PYTHON_EXE (
    py -c "import sys" >nul 2>nul
    if %errorlevel% equ 0 (
        set "PYTHON_EXE=py"
    )
)

rem 3. Check python command
if not defined PYTHON_EXE (
    python -c "import sys" >nul 2>nul
    if %errorlevel% equ 0 (
        set "PYTHON_EXE=python"
    )
)

rem 4. Search user and system Python installation folders directly
if not defined PYTHON_EXE (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python*") do (
        if exist "%%D\python.exe" (
            "%%D\python.exe" -c "import sys" >nul 2>nul
            if not errorlevel 1 set "PYTHON_EXE=%%D\python.exe"
        )
    )
)
if not defined PYTHON_EXE (
    for /d %%D in ("%ProgramFiles%\Python*") do (
        if exist "%%D\python.exe" (
            "%%D\python.exe" -c "import sys" >nul 2>nul
            if not errorlevel 1 set "PYTHON_EXE=%%D\python.exe"
        )
    )
)
if not defined PYTHON_EXE (
    for /d %%D in ("C:\Python*") do (
        if exist "%%D\python.exe" (
            "%%D\python.exe" -c "import sys" >nul 2>nul
            if not errorlevel 1 set "PYTHON_EXE=%%D\python.exe"
        )
    )
)

if not defined PYTHON_EXE (
    echo [ERROR] Python not found or not working on this server.
    echo Please install Python 3.10+ and ensure "Add Python to PATH" is selected.
    pause
    exit /b 1
)

echo [Launch] Checking dependencies...
"%PYTHON_EXE%" -c "import streamlit" >nul 2>nul
if %errorlevel% neq 0 (
    echo [Info] Installing dependencies from requirements.txt...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to install dependencies.
        pause
        exit /b 1
    )
)

echo [Launch] Starting Streamlit in Subpath Mode (/%NOVA_BASE_URL_PATH%)...
echo [Local]  http://localhost:8501/%NOVA_BASE_URL_PATH%
for /f "tokens=2 delims=:" %%A in ('ipconfig ^| findstr /R /C:"IPv4"') do (
    for /f "tokens=* delims= " %%B in ("%%A") do echo [Backend] http://%%B:8501/%NOVA_BASE_URL_PATH%
)
echo.

"%PYTHON_EXE%" -m streamlit run app.py ^
    --server.baseUrlPath=%NOVA_BASE_URL_PATH% ^
    --server.port=8501 ^
    --server.address=0.0.0.0 ^
    --server.headless=true ^
    --server.enableCORS=false ^
    --server.enableXsrfProtection=true ^
    --server.maxUploadSize=200 ^
    --browser.gatherUsageStats=false

echo.
pause
