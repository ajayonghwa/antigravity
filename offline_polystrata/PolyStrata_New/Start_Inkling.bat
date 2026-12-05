@echo off
setlocal EnableExtensions
chcp 65001 >nul
title PolyStrata - Inkling 2 Mini (Port 8080)

set "PYTHONUTF8=1"
set "STRATA_OFFLINE=1"
set "HF_HUB_OFFLINE=1"
set "TRANSFORMERS_OFFLINE=1"

set "ROOT_DIR=C:\PolyStrata_New"
set "SERVER_PY=%ROOT_DIR%\app\terminal\serve\server.py"
set "CONFIG_JSON=%ROOT_DIR%\app\terminal\strata-inkling.json"

echo ============================================================
echo  PolyStrata Offline Server - Inkling 2 Mini (UD-Q4_K_XL)
echo  Endpoint : http://127.0.0.1:8080/v1
echo  Config   : %CONFIG_JSON%
echo ============================================================
echo.

if not exist "%SERVER_PY%" (
    echo [ERROR] server.py not found: %SERVER_PY%
    echo Make sure this folder is copied to C:\PolyStrata_New
    pause
    exit /b 1
)

if not exist "%CONFIG_JSON%" (
    echo [ERROR] Config JSON not found: %CONFIG_JSON%
    pause
    exit /b 1
)

rem --- Check if port 8080 is already in use (e.g. Gemma 4 still running) ---
netstat -ano | findstr /R /C:":8080 .*LISTENING" >nul 2>nul
if not errorlevel 1 (
    echo [WARNING] Port 8080 is already in use!
    echo           Close the existing PolyStrata / Gemma 4 window first, then try again.
    echo.
    pause
    exit /b 1
)

rem --- Locate Miniforge / Conda and activate polystrata env ---
set "CONDA_BAT="
if defined CONDA_EXE (
    for %%I in ("%CONDA_EXE%\..\..\condabin\conda.bat") do if exist "%%~fI" set "CONDA_BAT=%%~fI"
)
if not defined CONDA_BAT (
    for %%D in (
        "%USERPROFILE%\miniforge3"
        "%LOCALAPPDATA%\miniforge3"
        "C:\miniforge3"
        "C:\ProgramData\miniforge3"
        "%USERPROFILE%\mambaforge"
        "%USERPROFILE%\miniconda3"
    ) do (
        if not defined CONDA_BAT if exist "%%~D\condabin\conda.bat" set "CONDA_BAT=%%~D\condabin\conda.bat"
    )
)
if not defined CONDA_BAT (
    for /f "delims=" %%I in ('where conda.bat 2^>nul') do if not defined CONDA_BAT set "CONDA_BAT=%%I"
)

if not defined CONDA_BAT (
    echo [ERROR] Could not find Miniforge/Conda (conda.bat).
    echo         If Miniforge is installed in a custom path, set CONDA_EXE or edit this .bat file.
    pause
    exit /b 1
)

echo [INFO] Activating conda environment: polystrata
call "%CONDA_BAT%" activate polystrata
if errorlevel 1 (
    echo [ERROR] Failed to activate conda environment "polystrata".
    pause
    exit /b 1
)

rem --- Add CUDA 13 DLL folders (cublas64_13.dll / cudart64_13.dll) to PATH ---
if defined CONDA_PREFIX (
    if exist "%CONDA_PREFIX%\Lib\site-packages\nvidia\cu13\bin\x86_64" (
        set "PATH=%CONDA_PREFIX%\Lib\site-packages\nvidia\cu13\bin\x86_64;%PATH%"
    )
    if exist "%CONDA_PREFIX%\Lib\site-packages\nvidia\cublas\bin" (
        set "PATH=%CONDA_PREFIX%\Lib\site-packages\nvidia\cublas\bin;%PATH%"
    )
    if exist "%CONDA_PREFIX%\Lib\site-packages\nvidia\cuda_runtime\bin" (
        set "PATH=%CONDA_PREFIX%\Lib\site-packages\nvidia\cuda_runtime\bin;%PATH%"
    )
)
if exist "C:\PolyStrata\terminal\.venv\Lib\site-packages\nvidia\cu13\bin\x86_64" (
    set "PATH=%PATH%;C:\PolyStrata\terminal\.venv\Lib\site-packages\nvidia\cu13\bin\x86_64"
)
if exist "C:\PolyStrata\.venv\Lib\site-packages\nvidia\cu13\bin\x86_64" (
    set "PATH=%PATH%;C:\PolyStrata\.venv\Lib\site-packages\nvidia\cu13\bin\x86_64"
)

rem --- Quick dependency check before launching engine ---
python -c "import jinja2, regex, yaml, psutil, requests" >nul 2>nul
if errorlevel 1 (
    echo [WARNING] Missing Python dependency in polystrata env.
    echo           Run C:\PolyStrata_New\extras\Install_PolyStrata_Deps.bat once, then retry.
    pause
    exit /b 1
)

echo [INFO] Starting PolyStrata server on http://127.0.0.1:8080/v1 ...
echo        (First load may take 30-90 seconds while experts map into RAM/VRAM)
echo.

cd /d "%ROOT_DIR%\app\terminal"
python "%SERVER_PY%" --engine strata --config "%CONFIG_JSON%" --port 8080 --offline
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if not "%EXIT_CODE%"=="0" (
    echo [ERROR] Server exited with code %EXIT_CODE%.
    echo         Check log: %ROOT_DIR%\app\terminal\strata-inkling.log
    echo         If cublas64_13.dll is missing, run extras\Install_CUDA13_Wheels.bat once.
)
pause
exit /b %EXIT_CODE%
