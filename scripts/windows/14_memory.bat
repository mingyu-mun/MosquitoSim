@echo off
rem Experience memory (11/29): build memory.json from every earlier VLM run (the planner's own decisions and
rem what followed), then measure the VLM with it: at each decision the server shows, for the same situation in
rem other rooms, the actions that most often led to a meal and the one that most often went wrong.
rem The Unity Editor must be open (not in Play). About 1 min + 25-40 min.
rem   14_memory.bat          mode count (actions that most often led to a meal)
rem   14_memory.bat risk     mode risk (meals and mistakes of each action side by side)
setlocal
set MODE=%~1
if "%MODE%"=="" set MODE=count
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set MEM=%ROOT%\results\memory\%STAMP%\memory.json
echo === building the memory: %MEM%
"%PY%" -u "%ROOT%\python\planner_server\memory.py" build --out "%MEM%" --root "%ROOT%"
if errorlevel 1 goto fail
echo === measuring the VLM with the memory (mode %MODE%, 48 episodes)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm -ImageSize 336 -Memory "%MEM%" -MemoryMode %MODE% -Params "human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1"
echo done
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
