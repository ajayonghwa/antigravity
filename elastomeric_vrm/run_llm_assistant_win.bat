@echo off
REM ============================================================================
REM Offline Windows 11 Launcher for Local-LLM VRM-MSEM Fitter & APDL Generator
REM Default target: PolyStrata / llama.cpp OpenAI-compatible server on port 8080
REM Usage:
REM   run_llm_assistant_win.bat <horizontal.csv> <vertical.csv> "<Korean prompt>"
REM Example:
REM   run_llm_assistant_win.bat shear.csv axial.csv "CM_ISOLATORS 일괄 치환용 커맨드 만들어줘"
REM ============================================================================

setlocal

if "%~2"=="" (
    echo Usage: %~nx0 ^<horizontal.csv^> ^<vertical.csv^> ["prompt"]
    exit /b 1
)

set "H_CSV=%~1"
set "V_CSV=%~2"
set "PROMPT=%~3"
if "%PROMPT%"=="" set "PROMPT=수평/수직 시험데이터를 피팅해서 Workbench Spring과 MAPDL 커맨드를 생성해줘."

REM Switch BACKEND=ollama / BASE_URL=http://127.0.0.1:11434 if using Ollama on Windows
set "BACKEND=openai"
set "BASE_URL=http://127.0.0.1:8080/v1"
set "MODEL=gemma4"
set "OUT_DIR=%~dp0examples\llm_output"

python "%~dp0run_llm_assistant.py" ^
    --horizontal "%H_CSV%" ^
    --vertical "%V_CSV%" ^
    --backend "%BACKEND%" ^
    --base-url "%BASE_URL%" ^
    --model "%MODEL%" ^
    --prompt "%PROMPT%" ^
    --out "%OUT_DIR%"

endlocal
