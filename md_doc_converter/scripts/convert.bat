@echo off
REM Offline Windows 11 launcher — drag & drop a .md file onto this .bat or pass arguments
setlocal
set SCRIPT_DIR=%~dp0
set PROJECT_DIR=%SCRIPT_DIR%..
set PYTHONPATH=%PROJECT_DIR%;%PYTHONPATH%

if "%~1"=="" (
    echo Usage: convert.bat input.md [--to all^|hwpx,docx,pptx] [--style style_profile.json] [--template ref.hwpx] [-o output_dir]
    echo Tip: Drag and drop any .md file onto convert.bat to generate HWPX + DOCX + PPTX!
    pause
    exit /b 1
)

python -m md_doc_converter %*
if errorlevel 1 (
    echo [ERROR] Conversion failed.
    pause
    exit /b 1
)
echo [DONE] Conversion completed successfully.
pause
