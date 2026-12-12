@echo off
rem ==============================================================================
rem   Windows Voice Authentication System - Service Installer (Issue 16)
rem   Installs and configures VoiceAuthService as an automatic LocalSystem daemon.
rem ==============================================================================

setlocal enabledelayedexpansion
set SERVICE_NAME=VoiceAuthService
set DISPLAY_NAME=Windows Voice Authentication Daemon
set BASE_DIR=%~dp0
set INSTALL_DIR=%BASE_DIR:~0,-1%
set SERVICE_EXE=%BASE_DIR%service\VoiceAuthService.exe

rem 1. Check for Administrative Privileges
net session >nul 2>&1
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Administrative privileges required.
    echo Please right-click this script and select "Run as administrator".
    exit /b 1
)

rem 2. Command Line Argument Handling
set ACTION=%1
if "%ACTION%"=="" set ACTION=/install

if /i "%ACTION%"=="/uninstall" goto :UNINSTALL
if /i "%ACTION%"=="/stop" goto :STOP
if /i "%ACTION%"=="/start" goto :START
if /i "%ACTION%"=="/status" goto :STATUS
if /i "%ACTION%"=="/install" goto :INSTALL

echo [ERROR] Unknown option: %ACTION%
echo Usage: install_service.bat [/install ^| /uninstall ^| /start ^| /stop ^| /status]
exit /b 1

:INSTALL
echo ==============================================================================
echo Installing %DISPLAY_NAME% (%SERVICE_NAME%)...
echo ==============================================================================

rem Stop and delete existing service BEFORE compiling so VoiceAuthService.exe is unlocked
sc query "%SERVICE_NAME%" >nul 2>&1
if %ERRORLEVEL% equ 0 (
    echo [INFO] Existing %SERVICE_NAME% found. Stopping and removing...
    sc stop "%SERVICE_NAME%" >nul 2>&1
    timeout /t 2 /nobreak >nul 2>&1
    taskkill /F /IM VoiceAuthService.exe >nul 2>&1
    sc delete "%SERVICE_NAME%" >nul 2>&1
    timeout /t 1 /nobreak >nul 2>&1
)

rem Compile service to ensure latest binary is active
echo [INFO] Compiling VoiceAuthService.exe via service\build.bat...
call "%BASE_DIR%service\build.bat"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] Failed to compile VoiceAuthService.exe.
    exit /b %ERRORLEVEL%
)

rem Persist active Python executable path for LocalSystem Session 0 worker
for /f "delims=" %%P in ('python -c "import sys; print(sys.executable)" 2^>nul') do set PYTHON_EXE=%%P
if not "%PYTHON_EXE%"=="" (
    echo [INFO] Recording Python runtime for LocalSystem service: %PYTHON_EXE%
    >"%BASE_DIR%service\python_path.txt" echo %PYTHON_EXE%
    reg add "HKLM\SOFTWARE\VoiceAuthentication" /v "PythonExe" /t REG_SZ /d "%PYTHON_EXE%" /f >nul 2>&1
)
reg add "HKLM\SOFTWARE\VoiceAuthentication" /v "InstallDir" /t REG_SZ /d "%INSTALL_DIR%" /f >nul 2>&1

rem Register service under LocalSystem with Automatic boot startup (after Windows Audio services)
echo [INFO] Registering service with Windows Service Control Manager...
sc create "%SERVICE_NAME%" binPath= "\"%SERVICE_EXE%\"" start= auto depend= AudioSrv/AudioEndpointBuilder DisplayName= "%DISPLAY_NAME%" obj= "LocalSystem"
if %ERRORLEVEL% neq 0 (
    echo [ERROR] sc create failed with error code %ERRORLEVEL%.
    exit /b %ERRORLEVEL%
)

rem Set service description
sc description "%SERVICE_NAME%" "Provides pre-logon biometric voice authentication and lock screen unlock integration for Windows 11." >nul 2>&1

rem Configure failure recovery (restart service automatically on unexpected crash)
sc failure "%SERVICE_NAME%" reset= 86400 actions= restart/5000/restart/10000/restart/30000 >nul 2>&1

echo [SUCCESS] %SERVICE_NAME% installed successfully.

:START
echo [INFO] Starting %SERVICE_NAME%...
sc start "%SERVICE_NAME%"
if %ERRORLEVEL% equ 0 (
    echo [SUCCESS] %SERVICE_NAME% is now running.
) else (
    echo [NOTICE] Service start reported code %ERRORLEVEL% (may take a moment to transition).
)
goto :END

:STOP
echo [INFO] Stopping %SERVICE_NAME%...
sc stop "%SERVICE_NAME%"
goto :END

:STATUS
sc query "%SERVICE_NAME%"
goto :END

:UNINSTALL
echo ==============================================================================
echo Uninstalling %DISPLAY_NAME% (%SERVICE_NAME%)...
echo ==============================================================================
sc stop "%SERVICE_NAME%" >nul 2>&1
timeout /t 2 /nobreak >nul 2>&1
sc delete "%SERVICE_NAME%"
if %ERRORLEVEL% equ 0 (
    echo [SUCCESS] %SERVICE_NAME% uninstalled successfully.
) else (
    echo [ERROR] Failed to delete %SERVICE_NAME%.
)
goto :END

:END
endlocal
