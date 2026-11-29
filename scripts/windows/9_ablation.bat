@echo off
rem Replay the saved VLM requests under five prompt variants (images / text / "no images" sentence /
rem skin names removed / one lesson line). No simulation; about 5-10 min on the GPU.
rem   9_ablation.bat                 uses the newest results\compare\<time>\eval\vlm__* run
rem   9_ablation.bat <decisions.jsonl>
setlocal enabledelayedexpansion
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set DEC=%~1
if "%DEC%"=="" (
  for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\compare"') do (
    if "!DEC!"=="" for /d %%v in ("%ROOT%\results\compare\%%d\eval\vlm__*") do if exist "%%v\decisions.jsonl" set DEC=%%v\decisions.jsonl
  )
)
if "%DEC%"=="" (echo No VLM decisions.jsonl found under results\compare & pause & exit /b 1)
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set OUT=%ROOT%\results\ablation\%STAMP%
echo decisions: %DEC%
echo output:    %OUT%
"%PY%" -u "%ROOT%\python\planner_server\ablation.py" --decisions "%DEC%" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%"
pause
