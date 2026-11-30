@echo off
rem Input probe (11/30): replay states of the new-input VLM run (val 1130_095339) under variants of the input
rem (as run / no event line / mosquito view only / top view only / no images / + "the human has not noticed the
rem mosquito yet") and count the action each situation calls for. About 76 states x 6, 8-12 min on the GPU.
rem No Unity. Not while a comparison runs (both need the GPU).
rem   21_probe_input.bat [compare time]     default 1130_095339
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set RUN=%~1
if "%RUN%"=="" set RUN=1130_095339
set LOCK=%ROOT%\results\compare\running.lock
if exist "%LOCK%" (
  powershell -NoProfile -Command "$p = Get-Content '%LOCK%' -ErrorAction SilentlyContinue | Select-Object -First 1; if ($p -and (Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue)) { exit 1 } else { exit 0 }"
  if errorlevel 1 (
    echo FAILED: a comparison is running; wait for it to finish or close it
    pause
    exit /b 1
  )
)
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set OUT=%ROOT%\results\probe_input\%STAMP%
echo === input probe on %RUN% -^> %OUT%
"%PY%" -u "%ROOT%\python\planner_server\probe_input.py" --run "%ROOT%\results\compare\%RUN%\eval\vlm__val__p1s1__fixed0" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%"
if errorlevel 1 goto fail
echo done: %OUT%\summary.txt
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
