@echo off
title ShelfAware Installer
setlocal enabledelayedexpansion

:: Ensure script runs from its own directory
cd /d "%~dp0"
set "SCRIPT_DIR=%~dp0"

:: ==============================================
:: ShelfAware Windows Installation Script
:: ==============================================

:: Check for Administrator privileges
net session >nul 2>&1
if %errorlevel% neq 0 (
    echo Requesting administrator privileges...
    powershell -Command "Start-Process '%~f0' -Verb RunAs"
    exit /b
)

:: Configuration
set "INSTALL_DIR=C:\ShelfAware"
set "PYTHON_VERSION=3.12.3"
set "PYTHON_URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/python-%PYTHON_VERSION%-amd64.exe"
set "PYTHON_INSTALLER_EXE=python-installer.exe"
set "PYTHON_TARGET=C:\Python%PYTHON_VERSION:.=%"
set "DESKTOP=%USERPROFILE%\Desktop"
set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "PORT=5000"

echo ==============================================
echo ShelfAware Installer
echo ==============================================
echo.

:: ==============================================
:: Create installation directory
:: ==============================================

echo Creating installation directory...
if not exist "%INSTALL_DIR%" mkdir "%INSTALL_DIR%"

:: ==============================================
:: Detect Python
:: ==============================================

echo Checking for Python...
set "PYTHON_EXE="

for %%p in (python python3) do (
    where %%p >nul 2>&1
    if !errorlevel! equ 0 (
        for /f "tokens=*" %%i in ('where %%p') do (
            set "PYTHON_EXE=%%i"
            goto :python_found
        )
    )
)

:: Check common install locations
for /d %%i in (C:\Python*) do (
    if exist "%%i\python.exe" (
        set "PYTHON_EXE=%%i\python.exe"
        goto :python_found
    )
)

:: ==============================================
:: Install Python if missing
:: ==============================================

if exist "%SCRIPT_DIR%%PYTHON_INSTALLER_EXE%" (

    echo Local Python installer found.
    echo Installing Python...

    start /wait "" "%SCRIPT_DIR%%PYTHON_INSTALLER_EXE%" /quiet InstallAllUsers=1 PrependPath=1 TargetDir=%PYTHON_TARGET%

    if %errorlevel% neq 0 (
        echo Python installation failed.
        pause
        exit /b
    )

    set "PYTHON_EXE=%PYTHON_TARGET%\python.exe"

) else (

    echo Downloading Python %PYTHON_VERSION%...

    powershell -Command "Invoke-WebRequest -Uri '%PYTHON_URL%' -OutFile '%TEMP%\python-installer.exe'"

    if %errorlevel% neq 0 (
        echo Failed to download Python installer.
        pause
        exit /b
    )

    echo Installing Python...

    start /wait "" "%TEMP%\python-installer.exe" /quiet InstallAllUsers=1 PrependPath=1 TargetDir=%PYTHON_TARGET%

    if %errorlevel% neq 0 (
        echo Python installation failed.
        pause
        exit /b
    )

    del "%TEMP%\python-installer.exe"

    set "PYTHON_EXE=%PYTHON_TARGET%\python.exe"
)

:python_found
echo Using Python:
%PYTHON_EXE% --version

:: ==============================================
:: Create Virtual Environment
:: ==============================================

echo Creating virtual environment...

"%PYTHON_EXE%" -m venv "%INSTALL_DIR%\venv"

if %errorlevel% neq 0 (
    echo Failed to create virtual environment.
    pause
    exit /b
)

:: ==============================================
:: Create requirements.txt
:: ==============================================

echo Creating requirements.txt...

(
echo fastapi
echo uvicorn[standard]
echo jinja2
echo python-multipart
echo passlib
echo bcrypt==3.2.0
echo aiosqlite
echo itsdangerous
) > "%INSTALL_DIR%\requirements.txt"

:: ==============================================
:: Install Dependencies
:: ==============================================

echo Installing dependencies...

call "%INSTALL_DIR%\venv\Scripts\activate.bat"

python -m pip install --upgrade pip
pip install -r "%INSTALL_DIR%\requirements.txt"

if %errorlevel% neq 0 (
    echo Failed installing dependencies.
    pause
    exit /b
)

:: ==============================================
:: Copy Project Files
:: ==============================================

echo Copying project files...

echo Copying Python files...
xcopy "%SCRIPT_DIR%*.py" "%INSTALL_DIR%\" /Y >nul

if exist "%SCRIPT_DIR%templates" (
    echo Copying templates folder...
    xcopy "%SCRIPT_DIR%templates" "%INSTALL_DIR%\templates" /E /I /Y >nul
) else (
    echo ERROR: templates folder missing.
    pause
    exit /b
)

if exist "%SCRIPT_DIR%style.css" (
    if not exist "%INSTALL_DIR%\static" mkdir "%INSTALL_DIR%\static"
    echo Copying style.css...
    copy "%SCRIPT_DIR%style.css" "%INSTALL_DIR%\static\" >nul
    copy "%SCRIPT_DIR%favicon.ico" "%INSTALL_DIR%\static\" >nul
)

:: ==============================================
:: Create Desktop Start Script
:: ==============================================

echo Creating desktop start script...

set "START_SCRIPT=%DESKTOP%\Start ShelfAware.bat"

(
echo @echo off
echo cd /d "%INSTALL_DIR%"
echo call venv\Scripts\activate
echo echo Starting ShelfAware server...
echo python main.py
echo pause
) > "%START_SCRIPT%"

:: ==============================================
:: Startup Option
:: ==============================================

echo.
set /p ADD_STARTUP="Start automatically with Windows? (y/n): "

if /i "%ADD_STARTUP%"=="y" (
    echo Adding ShelfAware to Windows startup...
    copy "%START_SCRIPT%" "%STARTUP_DIR%\Start ShelfAware.bat" >nul
)

:: ==============================================
:: Firewall Option
:: ==============================================

echo.
set /p ADD_FIREWALL="Allow incoming connections on port %PORT%? (y/n): "

if /i "%ADD_FIREWALL%"=="y" (

echo Adding firewall rules...

:: Allow port
netsh advfirewall firewall add rule ^
name="ShelfAware Port %PORT%" ^
dir=in action=allow protocol=TCP localport=%PORT%

:: Allow Python executable
netsh advfirewall firewall add rule ^
name="ShelfAware Python Server" ^
dir=in action=allow ^
program="%INSTALL_DIR%\venv\Scripts\python.exe" enable=yes

)

:: ==============================================
:: Launch Server
:: ==============================================

echo.
echo Launching ShelfAware...
start "" "%START_SCRIPT%"

:: ==============================================
:: Finish
:: ==============================================

echo.
echo ==============================================
echo Installation Complete
echo ==============================================
echo.
echo Installed to: %INSTALL_DIR%
echo Desktop launcher created.
echo.

pause