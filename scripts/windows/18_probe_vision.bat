@echo off
rem Vision probe (11/30): ask the planner model what it sees in saved planner images (no Unity, no decisions) and
rem score the answers against the simulator's labels. 48 states (first decision of each new_room episode) x 4
rem variants (answer only / describe first / overviews only / no images). About 20-30 min on the GPU.
rem Do not run while a comparison is running (both need the GPU).
rem   18_probe_vision.bat                 new_room VLM run 1129_233822
rem   18_probe_vision.bat <compare time>  another compare run with a vlm__new_room folder
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set RUN=%~1
if "%RUN%"=="" set RUN=1129_233822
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
set OUT=%ROOT%\results\probe_vision\%STAMP%
echo === vision probe on %RUN% -^> %OUT%
"%PY%" -u "%ROOT%\python\planner_server\probe_vision.py" --run "%ROOT%\results\compare\%RUN%\eval\vlm__new_room__p1s1__fixed0" --model "%ROOT%\models\Qwen3-VL-4B-Instruct" --out "%OUT%"
if errorlevel 1 goto fail
echo done: %OUT%\summary.txt
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
