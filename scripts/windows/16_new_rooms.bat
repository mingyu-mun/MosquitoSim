@echo off
rem Final check on rooms never used for the memory (11/29): split new_room (long 6x3 and partitioned 5x5 rooms),
rem same strong human, 90 s, short alerts, fixed layout. Runs, one after another:
rem   1. random skin, nearest skin, improved rule (scripted references, a few minutes each)
rem   2. VLM without memory
rem   3. VLM with the memory of the val runs (mode given as the first argument: count or risk; default count)
rem The memory is built from val runs only, so nothing of these rooms is in it.
rem   16_new_rooms.bat [count|risk] [rooms] [episodes]       default: count 6 48
setlocal
set ROOT=%~dp0..\..
set PY=%ROOT%\.venv-planner\Scripts\python.exe
set PYTHONUTF8=1
set MODE=%~1
if "%MODE%"=="" set MODE=count
set ROOMS=%~2
if "%ROOMS%"=="" set ROOMS=6
set EPIS=%~3
if "%EPIS%"=="" set EPIS=48
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1
for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format MMdd_HHmmss"') do set STAMP=%%t
set MEM=%ROOT%\results\memory\%STAMP%_val_only\memory.json
echo === memory from the val runs only: %MEM%
"%PY%" -u "%ROOT%\python\planner_server\memory.py" build --out "%MEM%" --root "%ROOT%"
if errorlevel 1 goto fail
echo === new_room: scripted references and the VLM without memory (%ROOMS% rooms, %EPIS% episodes)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Split new_room -Rooms %ROOMS% -Episodes %EPIS% -Conditions "fixed,nearest,rule_oracle,vlm" -ImageSize 336 -Params "%PARAMS%"
echo === new_room: the VLM with the memory (mode %MODE%)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Split new_room -Rooms %ROOMS% -Episodes %EPIS% -Conditions vlm -ImageSize 336 -Memory "%MEM%" -MemoryMode %MODE% -MemoryAllRooms -Params "%PARAMS%"
echo done
pause
exit /b 0
:fail
echo FAILED
pause
exit /b 1
