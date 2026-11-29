@echo off
rem The planner model writes lessons from its own results (episode results + its own decisions, nothing privileged).
rem Model only, no Unity. About 5 min per condition.
rem   10_lessons.bat                  newest results\compare\<time>, conditions vlm and vlm_noimg
rem   10_lessons.bat <compare dir>    that run
setlocal enabledelayedexpansion
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set RUN=%~1
if "%RUN%"=="" for /f "delims=" %%d in ('dir /b /ad /o-d "%ROOT%\results\compare"') do if "!RUN!"=="" set RUN=%ROOT%\results\compare\%%d
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
echo run: %RUN%
for %%c in (vlm vlm_noimg) do (
  for /d %%v in ("%RUN%\eval\%%c__*") do (
    echo === %%c
    "%PY%" -u "%ROOT%\python\planner_server\lessons.py" --run "%%v" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%ROOT%\results\lessons\%STAMP%\%%c"
  )
)
echo output: %ROOT%\results\lessons\%STAMP%
pause
