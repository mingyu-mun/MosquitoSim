@echo off
rem Best input from the input probe (11/30, round 2): the [방금 일어난 일] line only for the hand and the alert
rem start (threat_events=1), no images (the planner model as text only, condition vlm_noimg), collision calls
rem only while flying straight (collision_event=1). val, 48 episodes; random skin, nearest skin and the
rem improved rule first (a minute each). About 25-35 min. Unity Editor open, not in Play.
setlocal
set PARAMS=human_strict=1 alert_lethal=0 episode_seconds=90 alert_min=1.5 alert_max=2.5 fixed_layout=1 mark_mosquito=1 collision_event=1 threat_events=1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0compare.ps1" -Conditions "fixed,nearest,rule_oracle,vlm_noimg" -ImageSize 336 -Params "%PARAMS%"
echo done
pause
