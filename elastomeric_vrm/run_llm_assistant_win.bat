@echo off
REM ============================================================================
REM Offline Windows 11 Launcher for Local-LLM VRM-MSEM Fitter & APDL Generator
REM Supports BOTH combined vertical (2 CSVs) AND split tension/comp (3 CSVs)!
REM
REM Usage (Combined vertical CSV):
REM   run_llm_assistant_win.bat <shear.csv> <axial.csv> ["prompt"]
REM Usage (Case-1 split tension + compression CSVs):
REM   run_llm_assistant_win.bat --split <shear.csv> <tension.csv> <compression.csv> ["prompt"]
REM ============================================================================

setlocal

set "BACKEND=openai"
set "BASE_URL=http://127.0.0.1:8080/v1"
set "MODEL=gemma4"
set "OUT_DIR=%~dp0examples\llm_output"

if /I "%~1"=="--split" (
    if "%~4"=="" (
        echo Usage: %~nx0 --split ^<shear.csv^> ^<tension.csv^> ^<compression.csv^> ["prompt"]
        exit /b 1
    )
    set "H_CSV=%~2"
    set "VT_CSV=%~3"
    set "VC_CSV=%~4"
    set "PROMPT=%~5"
    if "%PROMPT%"=="" set "PROMPT=분리된 인장/압축 시험데이터를 나뭇잎형 VRM 안정 사이클로 피팅하고 Workbench Spring과 MAPDL 커맨드를 만들어줘."
    python "%~dp0run_llm_assistant.py" ^
        --horizontal "%H_CSV%" ^
        --vertical-tension "%VT_CSV%" ^
        --vertical-compression "%VC_CSV%" ^
        --backend "%BACKEND%" ^
        --base-url "%BASE_URL%" ^
        --model "%MODEL%" ^
        --prompt "%PROMPT%" ^
        --out "%OUT_DIR%"
    goto :eof
)

if "%~2"=="" (
    echo Usage: %~nx0 ^<shear.csv^> ^<axial.csv^> ["prompt"]
    echo    or: %~nx0 --split ^<shear.csv^> ^<tension.csv^> ^<compression.csv^> ["prompt"]
    exit /b 1
)

set "H_CSV=%~1"
set "V_CSV=%~2"
set "PROMPT=%~3"
if "%PROMPT%"=="" set "PROMPT=수평/수직 시험데이터를 피팅해서 Workbench Spring과 MAPDL 커맨드를 생성해줘."

python "%~dp0run_llm_assistant.py" ^
    --horizontal "%H_CSV%" ^
    --vertical "%V_CSV%" ^
    --backend "%BACKEND%" ^
    --base-url "%BASE_URL%" ^
    --model "%MODEL%" ^
    --prompt "%PROMPT%" ^
    --out "%OUT_DIR%"

endlocal
