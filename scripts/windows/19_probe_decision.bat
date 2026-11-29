@echo off
rem Decision probe (11/30): replay saved planner states (VLM without memory: val 1129_151315 and new_room
rem 1129_233822) and check whether the model picks the action the situation calls for, under five prompts
rem (as run / no images / think first / how the environment works / both) plus one-sentence situations.
rem About 71 states x 5 prompts, 30-40 min on the GPU. No Unity. Not while a comparison or another probe runs.
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set LOCK=%ROOT%\results\compare\running.lock
if exist "%LOCK%" (
  powershell -NoProfile -Command "$p = Get-Content '%LOCK%' -ErrorAction SilentlyContinue | Select-Object -First 1; if ($p -and (Get-Process -Id ([int]$p) -ErrorAction SilentlyContinue)) { exit 1 } else { exit 0 }"
  if errorlevel 1 (
    echo FAILED: a comparison is running; wait for it to finish
    pause
    exit /b 1
  )
)
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set OUT=%ROOT%\results\probe_decision\%STAMP%
set C=%ROOT%\results\compare
echo === decision probe -^> %OUT%
"%PY%" -u "%ROOT%\python\planner_server\probe_decision.py" --run "%C%\1129_151315\eval\vlm__val__p1s1__fixed0" "%C%\1129_233822\eval\vlm__new_room__p1s1__fixed0" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%"
if errorlevel 1 goto fail
echo done: %OUT%\summary.txt
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
