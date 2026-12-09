@echo off
REM Offline Windows 11 CLI / Drag-and-Drop Launcher (auto-detects Miniforge md_env)
setlocal
set SCRIPT_DIR=%~dp0
set PROJECT_DIR=%SCRIPT_DIR%..
set PYTHONPATH=%PROJECT_DIR%;%PYTHONPATH%

if "%~1"=="" (
    echo Usage: convert.bat input.md [--to all^|hwpx,docx,pptx] [--style style_profile.json] [--template ref.hwpx] [-o output_dir]
    echo Tip: Drag and drop any .md or .html file onto convert.bat!
    echo Tip: Double-click run_gui.bat for the browser GUI!
    pause
    exit /b 1
)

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

"%PY_EXE%" -m md_doc_converter %*
if errorlevel 1 (
    echo [ERROR] Conversion failed.
    pause
    exit /b 1
)
echo [DONE] Conversion completed successfully.
pause
