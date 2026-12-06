@echo off
REM ============================================================================
REM Offline Windows 11 Build Script for ANSYS USER300 UPF (VRM-MSEM Isolator)
REM Target: ANSYS 2026 R1 (v261) with Visual Studio 2022 + Intel oneAPI (ifx)
REM         (For ANSYS 2024 R2 / v242 with oneAPI 2024, set ANSYS_VER=242
REM          and verify ANSUSERSHARED.bat calls ifort.)
REM
REM Usage:
REM   1. Open "x64 Native Tools Command Prompt for VS 2022" (or standard cmd).
REM   2. Adjust ANSYS_VER / ONEAPI_SETVARS below if installed elsewhere.
REM   3. Run: build_upf_win_v261.bat
REM   4. Set Windows env var ANS_USER_PATH_%ANSYS_VER% = %CD%\build_dll
REM ============================================================================

setlocal

set "ANSYS_VER=261"
set "ANSYS_ROOT=C:\Program Files\ANSYS Inc\v%ANSYS_VER%"
set "UPF_SRC=%ANSYS_ROOT%\ansys\custom\user\winx64"
set "ONEAPI_SETVARS=C:\Program Files (x86)\Intel\oneAPI\setvars.bat"
set "BUILD_DIR=%~dp0build_dll"

echo [1/4] Checking ANSYS UPF directory: %UPF_SRC%
if not exist "%UPF_SRC%\ANSUSERSHARED.bat" (
    echo ERROR: ANSUSERSHARED.bat not found under "%UPF_SRC%".
    echo        Verify ANSYS_VER=%ANSYS_VER% and the ANSYS installation path.
    exit /b 1
)

echo [2/4] Initializing Intel oneAPI + MSVC environment...
if not exist "%ONEAPI_SETVARS%" (
    echo ERROR: Intel oneAPI setvars.bat not found at "%ONEAPI_SETVARS%".
    exit /b 1
)
call "%ONEAPI_SETVARS%" intel64 vs2022
if errorlevel 1 (
    echo ERROR: Failed to initialize Intel oneAPI / VS2022 environment.
    exit /b 1
)

echo [3/4] Staging userelem.F into %BUILD_DIR%...
if not exist "%BUILD_DIR%" mkdir "%BUILD_DIR%"
del /Q "%BUILD_DIR%\*.dll" 2>nul
copy /Y "%~dp0userelem.F" "%BUILD_DIR%\UserElem.F" >nul

pushd "%BUILD_DIR%"
echo [4/4] Building shared UPF DLL via ANSUSERSHARED.bat...
REM NOTE: On oneAPI 2025+ (ifx only), if ANSUSERSHARED.bat still calls ifort,
REM       copy ANSUSERSHARED.bat into %BUILD_DIR% and replace "ifort" with "ifx".
call "%UPF_SRC%\ANSUSERSHARED.bat"
set "RC=%ERRORLEVEL%"
popd

if not "%RC%"=="0" (
    echo ERROR: ANSUSERSHARED.bat exited with code %RC%.
    exit /b %RC%
)

dir /B "%BUILD_DIR%\*.dll" >nul 2>&1
if errorlevel 1 (
    echo ERROR: Build finished but no .dll artifact was produced in "%BUILD_DIR%".
    echo        Inspect compiler/linker logs in "%BUILD_DIR%".
    exit /b 1
)

echo.
echo ============================================================================
echo SUCCESS! Built UPF DLL in: %BUILD_DIR%
dir /B "%BUILD_DIR%\*.dll"
echo Next step (once per Windows PC):
echo   setx ANS_USER_PATH_%ANSYS_VER% "%BUILD_DIR%"
echo Restart ANSYS Workbench / MAPDL and attach the Command Snippet.
echo ============================================================================
endlocal
