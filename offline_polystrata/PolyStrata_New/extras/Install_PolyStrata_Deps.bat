@echo off
setlocal EnableExtensions
chcp 65001 >nul
title Offline Install - PolyStrata Runtime Deps

set "WHEELS_DIR=%~dp0wheels_polystrata"
echo ============================================================
echo  Offline Install - PolyStrata Runtime Deps
echo  Wheels: %WHEELS_DIR%
echo ============================================================
echo.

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
    pause
    exit /b 1
)

call "%CONDA_BAT%" activate polystrata
if errorlevel 1 (
    echo [ERROR] Failed to activate polystrata conda env.
    pause
    exit /b 1
)

python -m pip install --no-index --find-links="%WHEELS_DIR%" numpy jinja2 regex pyyaml tqdm requests pillow psutil markupsafe certifi truststore charset-normalizer idna urllib3 colorama
echo.
if errorlevel 1 (
    echo [ERROR] Offline pip install failed. Check Python version (expected 3.11 win_amd64).
) else (
    echo [OK] Offline installation completed successfully!
)
pause
