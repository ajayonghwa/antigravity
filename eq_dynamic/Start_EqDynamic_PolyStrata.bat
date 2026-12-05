@echo off
setlocal EnableExtensions
chcp 65001 >nul
title eq_dynamic - Offline Analytical Mechanics Workbench (PolyStrata :8080)

set "PYTHONUTF8=1"
set "SCRIPT_DIR=%~dp0"

rem --- Locate Miniforge / Conda ---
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
    ) do (
        if not defined CONDA_BAT if exist "%%~D\condabin\conda.bat" set "CONDA_BAT=%%~D\condabin\conda.bat"
    )
)

if defined CONDA_BAT (
    rem Try eq_dynamic env first, fallback to polystrata env
    call "%CONDA_BAT%" activate eq_dynamic >nul 2>nul
    if errorlevel 1 (
        echo [INFO] eq_dynamic env not found; activating polystrata env...
        call "%CONDA_BAT%" activate polystrata
    ) else (
        echo [INFO] Activated conda environment: eq_dynamic
    )
)

rem --- Verify sympy / scipy / numpy / matplotlib are installed ---
python -c "import sympy, scipy, numpy, matplotlib" >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Missing Python package: sympy, scipy, numpy, or matplotlib.
    echo         Install them in your Miniforge env before running offline.
    pause
    exit /b 1
)

echo.
echo [INFO] Connecting to PolyStrata server at http://127.0.0.1:8080/v1 ...
echo        (Make sure Gemma 4 / Qwen4 / Inkling PolyStrata window is already running!)
echo.

cd /d "%SCRIPT_DIR%"
python runner.py --backend openai --base-url http://127.0.0.1:8080/v1 --model auto --mode dsl
pause
