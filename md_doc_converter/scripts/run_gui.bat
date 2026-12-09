@echo off
REM Offline Windows 11 Local Browser GUI Launcher (auto-detects Miniforge md_env)
setlocal
set SCRIPT_DIR=%~dp0
set PROJECT_DIR=%SCRIPT_DIR%..
set PYTHONPATH=%PROJECT_DIR%;%PYTHONPATH%

set "PY_EXE="
for %%P in (
    "%USERPROFILE%\miniforge3\envs\md_env\python.exe"
    "C:\miniforge3\envs\md_env\python.exe"
    "%LOCALAPPDATA%\miniforge3\envs\md_env\python.exe"
    "%USERPROFILE%\mambaforge\envs\md_env\python.exe"
    "%USERPROFILE%\miniconda3\envs\md_env\python.exe"
    "%USERPROFILE%\anaconda3\envs\md_env\python.exe"
) do (
    if not defined PY_EXE if exist %%~P set "PY_EXE=%%~P"
)
if not defined PY_EXE set "PY_EXE=python"

echo [INFO] Python: %PY_EXE%
"%PY_EXE%" -m md_doc_converter.web_gui %*
if errorlevel 1 (
    echo [ERROR] GUI launch failed. Check that md_env has required packages installed.
    pause
    exit /b 1
)
