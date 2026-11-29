@echo off
rem New planner input (11/30): the instruction opens with what just happened, pressing against a wall or object
rem calls the planner (collision_event=1), and the VLM gets two images: the mosquito view and a top view of the
rem room (top_view=1). Same strong human, 90 s, short alerts, fixed layout as before.
rem Each split: random skin, nearest skin, improved rule (a minute each, same new call condition), then the VLM.
rem   20_new_input.bat              val, then new_room (about 1-1.5 h)
rem   20_new_input.bat val          val only (about 35 min)
rem   20_new_input.bat new_room     new_room only (about 45 min)
rem The Unity Editor must be open (not in Play). Run one at a time.
setlocal
set WHICH=%~1
if "%WHICH%"=="" set WHICH=both
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=1 top_view=1
if /i "%WHICH%"=="new_room" goto newroom
echo === val, new input
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions "fixed,nearest,rule_oracle,vlm" -ImageSize 336 -Params "%PARAMS%"
if /i "%WHICH%"=="val" goto done
:newroom
echo === new_room, new input
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Split new_room -Rooms 6 -Episodes 48 -Conditions "fixed,nearest,rule_oracle,vlm" -ImageSize 336 -Params "%PARAMS%"
:done
echo done
pause
