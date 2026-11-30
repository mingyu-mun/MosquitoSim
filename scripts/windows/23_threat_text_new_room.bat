@echo off
rem Same as 23_threat_text_val.bat on new_room (6 rooms, 48 episodes). About 35-45 min.
setlocal
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=1 threat_events=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Split new_room -Rooms 6 -Episodes 48 -Conditions "fixed,nearest,rule_oracle,vlm_noimg" -ImageSize 336 -Params "%PARAMS%"
echo done
pause
