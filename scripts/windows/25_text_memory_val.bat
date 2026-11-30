@echo off
rem 11/30: text-only planner + the event line for threats + its own experience memory in calm situations.
rem   threats (hand moving, alert start): the [방금 일어난 일] line, no memory (the line already gets HIDE / EVADE right)
rem   everything else (start, alert end, timeouts, ...): the memory of its own past decisions in other rooms
rem No collision calls. The memory is built from every val run of the planner model (with or without images).
rem val, 48 episodes, about 1 min + 25-35 min. Unity Editor open, not in Play.
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=0 threat_events=1
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set MEM=%ROOT%\results\memory\%STAMP%_all\memory.json
echo === building the memory: %MEM%
"%PY%" -u "%ROOT%\python\planner_server\memory.py" build --out "%MEM%" --root "%ROOT%"
if errorlevel 1 goto fail
echo === text-only planner + threat line + memory in calm situations (48 episodes)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions vlm_noimg -ImageSize 336 -Memory "%MEM%" -MemoryMode count -MemoryCalmOnly -Params "%PARAMS%"
echo done
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
