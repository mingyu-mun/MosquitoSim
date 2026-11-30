@echo off
rem Input probe, round 2 (11/30): which combination brings back APPROACH at a calm start while keeping
rem HIDE at alert start and EVADE for the hand. Variants: plain text as before (no event line, no images),
rem no event line + both images without the legend line, no event line + mosquito view only,
rem event line only for threats (+ images / text only). About 72 states x 5, 6-8 min on the GPU. No Unity.
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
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
set OUT=%ROOT%\results\probe_input\%STAMP%_round2
echo === input probe round 2 -^> %OUT%
"%PY%" -u "%ROOT%\python\planner_server\probe_input.py" --run "%ROOT%\results\compare\1130_095339\eval\vlm__val__p1s1__fixed0" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%" --variants plain_txt,ne_nolegend,ne_mosq,threat_event,threat_event_txt --per start=24,collision=20,alert_end=12,alert_start=8,hand=8
if errorlevel 1 goto fail
echo done: %OUT%\summary.txt
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
